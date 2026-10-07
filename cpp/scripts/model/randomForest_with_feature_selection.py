import pandas as pd
import numpy as np
from sklearn.preprocessing import MinMaxScaler
from sklearn.svm import LinearSVC
from sklearn.naive_bayes import ComplementNB
from sklearn.linear_model import LogisticRegression
from sklearn.tree import DecisionTreeClassifier
from sklearn.neural_network import MLPClassifier
from sklearn.ensemble import RandomForestClassifier
from sklearn.feature_selection import SelectKBest, f_classif, mutual_info_classif
from sklearn.model_selection import cross_val_score
from sklearn.metrics import classification_report, confusion_matrix, accuracy_score, roc_auc_score, precision_recall_curve, auc
from imblearn.combine import SMOTETomek
from collections import Counter
import warnings
warnings.filterwarnings('ignore')

# 尝试导入可选依赖
try:
    from xgboost import XGBClassifier
    XGB_AVAILABLE = True
except ImportError:
    XGB_AVAILABLE = False
    print("XGBoost not available, skipping...")

try:
    from lightgbm import LGBMClassifier
    LGBM_AVAILABLE = True
except ImportError:
    LGBM_AVAILABLE = False
    print("LightGBM not available, skipping...")

try:
    import matplotlib.pyplot as plt
    MATPLOTLIB_AVAILABLE = True
except ImportError:
    MATPLOTLIB_AVAILABLE = False
    print("Matplotlib not available, skipping visualization...")

import os
import sys
import pickle
import argparse
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[3]))

#工具函数：安全地应用SMOTETomek，避免在少数类样本过少时引发错误
def safe_smote_tomek(X, y, random_state=42, k_neighbors=5):
    counter = Counter(y)
    minority_class = min(counter, key=counter.get)
    minority_count = counter[minority_class]

    # SMOTE 至少需要 k_neighbors + 1 个少数类样本
    if minority_count <= k_neighbors:
        print(
            f"[INFO] Skip SMOTETomek: minority samples ({minority_count}) "
            f"<= k_neighbors ({k_neighbors}). Using original data."
        )
        return X, y
    else:
        smote_tomek = SMOTETomek(random_state=random_state)
        return smote_tomek.fit_resample(X, y)

# Import path constants from root Constant
from cpp.scripts.Constant import metrics_file, performance_file, static_detection_file, \
    results_dir, results_feature_importance, results_optimized_features, results_prediction, \
    MODEL_SAVED_MODEL_FILE, MODEL_SAVED_MODEL_DIR, TO_PREDICT_COMMITS_FILE

def load_and_merge_data(metrics_file, performance_file, static_detection_file):
    """Load and merge data from the three CSV files"""
    # Read the metrics CSV (commit-level, no impacted_test column)
    metrics_data = pd.read_csv(metrics_file)
    
    # Read the performance CSV (commit + test_case level)
    performance_data = pd.read_csv(performance_file)
    
    # Read the static detection CSV
    static_detection_data = pd.read_csv(static_detection_file)
    
    # Rename columns for consistency
    # performance.csv has commit_hash and test_case
    performance_data = performance_data.rename(columns={
        'commit_hash': 'commit',
        'test_case': 'impacted_test'
    })
    static_detection_data = static_detection_data.rename(columns={'commit_hash': 'commit'})
    
    # Calculate regression field for each test_case
    # For each test_case, find the first commit's latency_avg as baseline
    baseline_dict = {}  # {test_case: (first_commit_hash, first_latency_avg)}
    
    # Keep original order to find first occurrence of each test_case
    for idx, row in performance_data.iterrows():
        test_case = row['impacted_test']
        commit_hash = row['commit']
        latency_avg = row['latency_avg']
        
        if test_case not in baseline_dict:
            # This is the first occurrence of this test_case
            baseline_dict[test_case] = (commit_hash, latency_avg)
    
    # Calculate regression for each row
    regression_list = []
    for idx, row in performance_data.iterrows():
        test_case = row['impacted_test']
        current_latency = row['latency_avg']
        
        if test_case in baseline_dict:
            baseline_commit, baseline_latency = baseline_dict[test_case]
            # If current latency > baseline latency, it's a regression (1), otherwise 0
            regression = 1 if current_latency > baseline_latency else 0
            regression_list.append(regression)
        else:
            # Should not happen, but set default value
            regression_list.append(0)
    
    performance_data['regression'] = regression_list
    
    # Generate test_number: assign sequential number for each unique test_case
    test_number_map = {}
    test_counter = 1
    for test_case in baseline_dict.keys():
        test_number_map[test_case] = test_counter
        test_counter += 1
    
    performance_data['test_number'] = performance_data['impacted_test'].map(test_number_map)
    
    # First merge: metrics (commit-level) + performance (commit + test_case level)
    # Since metrics_data is commit-level (no impacted_test), merge on 'commit' only
    # This will duplicate metrics for each test_case of the same commit
    # Use 'left' join to keep all performance data, even if metrics are missing
    merged_data = pd.merge(performance_data, metrics_data, on='commit', how='left')
    
    # Fill NaN values for commits without metrics data
    # Fill numeric columns with 0, parent_commit with empty string
    for col in merged_data.columns:
        if col not in ['commit', 'impacted_test', 'test_number', 'regression']:
            if merged_data[col].isna().any():
                if col == 'parent_commit':
                    merged_data[col] = merged_data[col].fillna('')  # Empty string for parent_commit
                elif merged_data[col].dtype in ['int64', 'float64']:
                    merged_data[col] = merged_data[col].fillna(0)  # 0 for numeric columns
                else:
                    # For other types (e.g., object), fill with empty string or 0 based on content
                    merged_data[col] = merged_data[col].fillna(0)
    
    # Second merge: add static detection data (commit-level)
    static_detection_agg = static_detection_data.groupby('commit').agg({
        'mem_access_num': 'sum',
        'call_cycle_num': 'sum'
    }).reset_index()
    
    # Merge with the main data (use left join to keep all data)
    final_merged_data = pd.merge(merged_data, static_detection_agg, on='commit', how='left')
    
    # Fill NaN values for commits without static detection data
    final_merged_data['mem_access_num'] = final_merged_data['mem_access_num'].fillna(0)
    final_merged_data['call_cycle_num'] = final_merged_data['call_cycle_num'].fillna(0)
    
    return final_merged_data

def analyze_feature_importance_detailed(data, top_n=30):
    """Analyze feature importance using multiple methods with detailed analysis"""
    non_metrics = ['commit', 'parent_commit', 'impacted_test', 'test_number', 'regression']
    
    # Basic validation of merged data
    if data.empty:
        raise ValueError(
            "Merged dataset is empty after loading metrics, performance and static detection data. "
            "Check that the join keys are aligned: metrics is commit-level (merge on 'commit'), "
            "performance is commit+test_case level (merge on 'commit'), "
            "static detection is commit-level (merge on 'commit')."
        )
    
    if 'regression' not in data.columns:
        raise KeyError(
            "Target column 'regression' not found in merged data. "
            "Ensure your performance CSV is loaded correctly and regression field is calculated. "
            "Regression is calculated by comparing latency_avg with the first commit's latency for each test_case."
        )
    
    # Prepare features and target (only drop columns that actually exist)
    cols_to_drop = [c for c in non_metrics if c in data.columns]
    X = data.drop(cols_to_drop, axis=1)
    y = data['regression']
    
    target_dist = y.value_counts().to_dict()
    
    # Check if we have both classes
    if len(target_dist) < 2:
        missing_class = 0 if 0 not in target_dist else 1
        raise ValueError(f"Target variable 'regression' must have both classes (0 and 1). Found only: {list(target_dist.keys())}")
    
    # Method 1: Random Forest Feature Importance
    rf = RandomForestClassifier(n_estimators=200, random_state=42, class_weight='balanced', max_depth=None)
    rf.fit(X, y)
    
    # Get feature importance
    feature_importance = pd.DataFrame({
        'feature': X.columns,
        'importance': rf.feature_importances_
    }).sort_values('importance', ascending=False)
    
    # Method 2: F-statistic (ANOVA)
    f_selector = SelectKBest(score_func=f_classif, k=top_n)
    f_selector.fit(X, y)
    
    f_scores = pd.DataFrame({
        'feature': X.columns,
        'f_score': f_selector.scores_,
        'p_value': f_selector.pvalues_
    }).sort_values('f_score', ascending=False)
    
    # Method 3: Mutual Information
    mi_selector = SelectKBest(score_func=mutual_info_classif, k=top_n)
    mi_selector.fit(X, y)
    
    mi_scores = pd.DataFrame({
        'feature': X.columns,
        'mutual_info': mi_selector.scores_
    }).sort_values('mutual_info', ascending=False)
    
    # Method 4: XGBoost Feature Importance (if available)
    if XGB_AVAILABLE:
        xgb = XGBClassifier(n_estimators=200, random_state=42, max_depth=10)
        xgb.fit(X, y)
        
        xgb_importance = pd.DataFrame({
            'feature': X.columns,
            'xgb_importance': xgb.feature_importances_
        }).sort_values('xgb_importance', ascending=False)
        
        return feature_importance, f_scores, mi_scores, xgb_importance
    
    return feature_importance, f_scores, mi_scores, None

def generate_comprehensive_feature_analysis(data, target_features=30):
    """Generate comprehensive feature analysis based on multiple criteria"""
    non_metrics = ['commit', 'parent_commit', 'impacted_test', 'test_number', 'regression']
    
    # Basic validation of merged data
    if data.empty:
        raise ValueError(
            "Merged dataset is empty after loading metrics, performance and static detection data. "
            "Check that the join keys are aligned: metrics is commit-level (merge on 'commit'), "
            "performance is commit+test_case level (merge on 'commit'), "
            "static detection is commit-level (merge on 'commit')."
        )
    
    if 'regression' not in data.columns:
        raise KeyError(
            "Target column 'regression' not found in merged data. "
            "Ensure your performance CSV is loaded correctly and regression field is calculated. "
            "Regression is calculated by comparing latency_avg with the first commit's latency for each test_case."
        )
    
    # Prepare features and target (only drop columns that actually exist)
    cols_to_drop = [c for c in non_metrics if c in data.columns]
    X = data.drop(cols_to_drop, axis=1)
    y = data['regression']
    
    # Check if we have both classes
    target_dist = y.value_counts().to_dict()
    if len(target_dist) < 2:
        missing_class = 0 if 0 not in target_dist else 1
        raise ValueError(f"Target variable 'regression' must have both classes (0 and 1). Found only: {list(target_dist.keys())}")
    
    # Get feature importance from Random Forest
    rf = RandomForestClassifier(n_estimators=200, random_state=42, class_weight='balanced', max_depth=None)
    rf.fit(X, y)
    
    # Get F-statistic scores
    f_selector = SelectKBest(score_func=f_classif, k=target_features)
    f_selector.fit(X, y)
    
    # Get Mutual Information scores
    mi_selector = SelectKBest(score_func=mutual_info_classif, k=target_features)
    mi_selector.fit(X, y)
    
    # Combine scores (normalize and average)
    feature_scores = pd.DataFrame({
        'feature': X.columns,
        'rf_importance': rf.feature_importances_,
        'f_score': f_selector.scores_,
        'mi_score': mi_selector.scores_
    })
    
    # Add XGBoost importance if available
    if XGB_AVAILABLE:
        xgb = XGBClassifier(n_estimators=200, random_state=42, max_depth=10)
        xgb.fit(X, y)
        feature_scores['xgb_importance'] = xgb.feature_importances_
    
    # Normalize scores
    for col in feature_scores.columns:
        if col != 'feature':
            feature_scores[col] = (feature_scores[col] - feature_scores[col].min()) / (feature_scores[col].max() - feature_scores[col].min())
    
    # Calculate combined score
    score_columns = [col for col in feature_scores.columns if col != 'feature']
    feature_scores['combined_score'] = feature_scores[score_columns].mean(axis=1)
    
    # Get top features
    top_features = feature_scores.nlargest(target_features, 'combined_score')['feature'].tolist()
    
    return top_features, feature_scores

def create_detailed_feature_importance_plot(feature_importance, f_scores, mi_scores, xgb_importance=None, top_n=20):
    """Create detailed visualization of feature importance across methods"""
    if xgb_importance is not None:
        fig, axes = plt.subplots(2, 2, figsize=(20, 16))
    else:
        fig, axes = plt.subplots(1, 3, figsize=(20, 8))
    
    # 将 axes 展平为一维数组，统一使用 axes[0], axes[1], ... 访问
    axes = axes.flatten()
    
    # Random Forest importance
    top_rf = feature_importance.head(top_n)
    axes[0].barh(range(len(top_rf)), top_rf['importance'])
    axes[0].set_yticks(range(len(top_rf)))
    axes[0].set_yticklabels(top_rf['feature'], fontsize=8)
    axes[0].set_title('Random Forest Feature Importance')
    axes[0].set_xlabel('Importance')
    
    # F-statistic scores
    top_f = f_scores.head(top_n)
    axes[1].barh(range(len(top_f)), top_f['f_score'])
    axes[1].set_yticks(range(len(top_f)))
    axes[1].set_yticklabels(top_f['feature'], fontsize=8)
    axes[1].set_title('F-statistic Scores')
    axes[1].set_xlabel('F-score')
    
    # Mutual Information scores
    top_mi = mi_scores.head(top_n)
    axes[2].barh(range(len(top_mi)), top_mi['mutual_info'])
    axes[2].set_yticks(range(len(top_mi)))
    axes[2].set_yticklabels(top_mi['feature'], fontsize=8)
    axes[2].set_title('Mutual Information Scores')
    axes[2].set_xlabel('Mutual Information')
    
    # XGBoost importance (if available)
    if xgb_importance is not None:
        top_xgb = xgb_importance.head(top_n)
        axes[3].barh(range(len(top_xgb)), top_xgb['xgb_importance'])
        axes[3].set_yticks(range(len(top_xgb)))
        axes[3].set_yticklabels(top_xgb['feature'], fontsize=8)
        axes[3].set_title('XGBoost Feature Importance')
        axes[3].set_xlabel('Importance')
    
    plt.tight_layout()
    
    # Ensure output directory exists and is writable
    output_dir = Path(results_feature_importance).parent
    output_dir.mkdir(parents=True, exist_ok=True, mode=0o755)
    
    # Check if we can write to the directory
    if not os.access(output_dir, os.W_OK):
        try:
            dir_stat = Path(output_dir).stat()
            dir_owner = dir_stat.st_uid
            current_user = os.getuid() if hasattr(os, 'getuid') else None
            user_name = os.getenv('USER', os.getenv('USERNAME', 'your_user'))
        except (AttributeError, OSError):
            dir_owner = "unknown"
            current_user = None
            user_name = os.getenv('USER', os.getenv('USERNAME', 'your_user'))
        
        error_msg = (
            f"❌ 无法写入目录: {output_dir}\n"
            f"   目录所有者 ID: {dir_owner}\n"
            f"   当前用户 ID: {current_user}\n"
            f"   请执行以下命令修复权限:\n"
            f"   sudo chown -R {user_name}:{user_name} {output_dir}\n"
            f"   或: sudo chmod 755 {output_dir}"
        )
        print(error_msg)
        raise PermissionError(error_msg)
    
        try:
            plt.savefig(results_feature_importance, dpi=300, bbox_inches='tight')
        except PermissionError as e:
            error_msg = (
                f"❌ 无法保存图片到: {results_feature_importance}\n"
                f"   错误: {e}\n"
                f"   请检查目录权限并执行:\n"
                f"   sudo chown -R {os.getenv('USER', 'your_user')}:{os.getenv('USER', 'your_user')} {output_dir}"
            )
            print(error_msg)
            raise
    
    if MATPLOTLIB_AVAILABLE:
        try:
            plt.show()
        except Exception as e:
            print(f"⚠️  无法显示图片（这是正常的，如果在无显示环境下运行）: {e}")

def split_data_and_train_test(data, N, algorithms, algo_param_dist, feature_columns=None, return_predictions=False):
    """Split data, train, and test models multiple times with optimized parameters for maximum performance"""
    data = data.sample(frac=1, random_state=0).reset_index(drop=True)
    
    if feature_columns is None:
        # Use all features for maximum performance
        non_metrics = ['commit', 'parent_commit', 'impacted_test', 'test_number', 'regression']
        feature_columns = [col for col in data.columns if col not in non_metrics]
    
    results = {}
    predictions_data = {}  # Store predictions for the last iteration
    
    for algorithm_name, algorithm in algorithms.items():
        results[algorithm_name] = {
            'classification_reports': [],
            'confusion_matrices': [],
            'accuracy_scores': [],
            'roc_auc_scores': [],
            'pr_auc_scores': []
        }
        
        for i in range(N):
            # Shuffle and split data with different seeds
            data_shuffled = data.sample(frac=1, random_state=i).reset_index(drop=True)
            total_rows = len(data_shuffled)
            history_rows = int(total_rows * 0.7)
            history_data = data_shuffled.iloc[:history_rows]
            now_data = data_shuffled.iloc[history_rows:]
            
            Y_train = history_data['regression']
            X_train = history_data[feature_columns]
            Y_test = now_data['regression']
            X_test = now_data[feature_columns]
            
            # Standardize features
            scaler = MinMaxScaler()
            X_train = scaler.fit_transform(X_train)
            X_test = scaler.transform(X_test)

            # Handle class imbalance with SMOTETomek
            X_train_resampled, Y_train_resampled = safe_smote_tomek(X_train, Y_train, random_state=i)
            #smote_tomek = SMOTETomek(random_state=i)
            #X_train_resampled, Y_train_resampled = smote_tomek.fit_resample(X_train, Y_train)

            # Train model with optimized parameters
            clf = algorithm(**algo_param_dist[algorithm_name])
            
            # Adjust for XGBoost class imbalance
            if algorithm_name == 'XGBoost':
                clf.set_params(scale_pos_weight=20)
            
            clf.fit(X_train_resampled, Y_train_resampled)
            
            # Get prediction probabilities
            if hasattr(clf, "predict_proba"):
                prediction_proba = clf.predict_proba(X_test)
                prob_pos = prediction_proba[:, 1]
            else:  # Use decision function for SVM
                prob_pos = clf.decision_function(X_test)
                prob_pos = (prob_pos - prob_pos.min()) / (prob_pos.max() - prob_pos.min())

            # Apply threshold
            threshold = 0.5
            prediction = (prob_pos > threshold).astype(int)

            # Evaluate model
            results[algorithm_name]['classification_reports'].append(classification_report(Y_test, prediction, output_dict=True))
            results[algorithm_name]['confusion_matrices'].append(confusion_matrix(Y_test, prediction))
            results[algorithm_name]['accuracy_scores'].append(accuracy_score(Y_test, prediction))
            results[algorithm_name]['roc_auc_scores'].append(roc_auc_score(Y_test, prob_pos))
            
            precision, recall, _ = precision_recall_curve(Y_test, prob_pos)
            results[algorithm_name]['pr_auc_scores'].append(auc(recall, precision))

            # Save predictions for the last iteration
            if return_predictions and i == N - 1:
                # Store test data info and predictions
                test_info = now_data[['commit', 'impacted_test']].copy()
                # Only include true_regression if it exists in the data
                if 'regression' in now_data.columns:
                    test_info['true_regression'] = Y_test.values
                test_info['predicted_regression'] = prediction
                test_info['predicted_probability'] = prob_pos
                test_info['algorithm'] = algorithm_name
                predictions_data[algorithm_name] = test_info

    if return_predictions:
        return results, predictions_data
    return results

def compare_feature_sets(data, algorithms, algo_param_dist, optimized_features):
    """Compare performance between optimized and full feature sets"""
    # Test with optimized features
    results_optimized = split_data_and_train_test(data, N=5, algorithms=algorithms, 
                                                 algo_param_dist=algo_param_dist, 
                                                 feature_columns=optimized_features)
    
    # Test with all features
    results_full = split_data_and_train_test(data, N=5, algorithms=algorithms, 
                                            algo_param_dist=algo_param_dist, 
                                            feature_columns=None)
    
    # Compare results
    comparison_results = {}
    for algo_name in algorithms.keys():
        opt_roc = np.mean(results_optimized[algo_name]['roc_auc_scores'])
        opt_roc_std = np.std(results_optimized[algo_name]['roc_auc_scores'])
        full_roc = np.mean(results_full[algo_name]['roc_auc_scores'])
        full_roc_std = np.std(results_full[algo_name]['roc_auc_scores'])
        
        comparison_results[algo_name] = {
            'Optimized_ROC_AUC': f"{opt_roc:.4f} (±{opt_roc_std:.4f})",
            'Full_ROC_AUC': f"{full_roc:.4f} (±{full_roc_std:.4f})",
            'Improvement': f"{opt_roc - full_roc:.4f}"
        }
    
    return results_optimized, results_full, comparison_results

def check_output_directory_permissions():
    """Check if output directories are writable, try to fix or use alternative location"""
    # Declare global variables at the beginning since we might modify them
    global results_dir, results_feature_importance, results_prediction, results_optimized_features
    
    output_dirs = [
        Path(results_feature_importance).parent,
        Path(results_prediction).parent,
        Path(results_optimized_features).parent,
        results_dir
    ]
    
    # Get unique directories
    unique_dirs = list(set([str(d) for d in output_dirs]))
    
    permission_errors = []
    for dir_path_str in unique_dirs:
        dir_path = Path(dir_path_str)
        
        # Try to create directory first
        try:
            dir_path.mkdir(parents=True, exist_ok=True, mode=0o755)
        except (PermissionError, OSError):
            pass
        
        # Check if writable
        if not os.access(dir_path, os.W_OK):
            # Try to fix: if directory is empty, try to remove and recreate
            try:
                if dir_path.exists() and not any(dir_path.iterdir()):
                    # Directory is empty, try to remove and recreate
                    try:
                        dir_path.rmdir()
                        dir_path.mkdir(parents=True, exist_ok=True, mode=0o755)
                        if os.access(dir_path, os.W_OK):
                            continue
                    except (PermissionError, OSError):
                        pass
            except (PermissionError, OSError):
                pass
            
            # If still not writable, collect error info
            try:
                dir_stat = dir_path.stat()
                dir_owner = dir_stat.st_uid
                current_user = os.getuid() if hasattr(os, 'getuid') else None
                user_name = os.getenv('USER', os.getenv('USERNAME', 'your_user'))
            except (AttributeError, OSError):
                dir_owner = "unknown"
                current_user = None
                user_name = os.getenv('USER', os.getenv('USERNAME', 'your_user'))
            
            permission_errors.append({
                'dir': dir_path,
                'owner': dir_owner,
                'user': current_user,
                'user_name': user_name
            })
    
    if permission_errors:
        # Try to use a user-writable alternative location
        user_home = Path.home()
        alt_results_dir = user_home / '.perfjit_model_results'
        
        try:
            alt_results_dir.mkdir(parents=True, exist_ok=True, mode=0o755)
            if os.access(alt_results_dir, os.W_OK):
                # Update global variables (already declared at function start)
                old_results_dir = results_dir
                
                # Update all result file paths
                base_name_feature = Path(results_feature_importance).name
                base_name_prediction = Path(results_prediction).name
                base_name_optimized = Path(results_optimized_features).name
                
                results_dir = str(alt_results_dir)
                results_feature_importance = str(alt_results_dir / base_name_feature)
                results_prediction = str(alt_results_dir / base_name_prediction)
                results_optimized_features = str(alt_results_dir / base_name_optimized)
                
                return  # Successfully switched to alternative directory
        
        except Exception as e:
            pass
        
        raise PermissionError(f"无法写入输出目录: {results_dir}")

def train_and_save_model(data, algorithms, algo_param_dist, feature_columns=None, model_file=None):
    """Train models using all data and save them"""
    if model_file is None:
        model_file = MODEL_SAVED_MODEL_FILE
    
    # Prepare data
    if feature_columns is None:
        non_metrics = ['commit', 'parent_commit', 'impacted_test', 'test_number', 'regression']
        feature_columns = [col for col in data.columns if col not in non_metrics]
    
    # Use all data for training
    Y_train = data['regression']
    X_train = data[feature_columns]
    
    # Standardize features
    scaler = MinMaxScaler()
    X_train_scaled = scaler.fit_transform(X_train)
    
    # Handle class imbalance
    X_train_resampled, Y_train_resampled = safe_smote_tomek(X_train_scaled, Y_train, random_state=42)
    #smote_tomek = SMOTETomek(random_state=42)
    #X_train_resampled, Y_train_resampled = smote_tomek.fit_resample(X_train_scaled, Y_train)
    
    # Train all models
    trained_models = {}
    for algorithm_name, algorithm in algorithms.items():
        clf = algorithm(**algo_param_dist[algorithm_name])
        
        if algorithm_name == 'XGBoost':
            clf.set_params(scale_pos_weight=20)
        
        clf.fit(X_train_resampled, Y_train_resampled)
        trained_models[algorithm_name] = clf
    
    # Save model package
    model_package = {
        'models': trained_models,
        'scaler': scaler,
        'feature_columns': feature_columns,
        'algorithms': list(algorithms.keys()),
        'algo_param_dist': algo_param_dist
    }
    
    # Ensure directory exists
    MODEL_SAVED_MODEL_DIR.mkdir(parents=True, exist_ok=True, mode=0o755)
    
    # Save to file
    with open(model_file, 'wb') as f:
        pickle.dump(model_package, f)
    
    return model_package


def load_model(model_file=None):
    """Load saved models"""
    if model_file is None:
        model_file = MODEL_SAVED_MODEL_FILE
    
    if not os.path.exists(model_file):
        raise FileNotFoundError(f"Model file not found: {model_file}\nPlease run with --build first to train and save models.")
    
    with open(model_file, 'rb') as f:
        model_package = pickle.load(f)
    
    return model_package


def predict_last_commit(model_package, metrics_file, performance_file, static_detection_file):
    """Predict regression for the last commit that has full data (commit-level prediction).
    Uses the chronologically last commit in commitmetric.csv that appears in the merged
    data (metrics + performance + static). If the very last row in commitmetric has no
    performance data, we use the latest commit we can actually predict."""
    # Read commitmetric.csv for commit order
    commit_data = pd.read_csv(metrics_file)
    if len(commit_data) == 0:
        raise ValueError("commitmetric.csv is empty")
    
    # Load and merge data (only commits present in performance data appear here)
    combined_data = load_and_merge_data(metrics_file, performance_file, static_detection_file)
    if len(combined_data) == 0:
        raise ValueError(
            "Merged data is empty. Ensure performance and static detection files contain data "
            "and that at least some commits appear in both metrics and performance."
        )
    commits_with_data = set(combined_data['commit'].unique())
    # Commit order as in metrics file (chronological)
    metrics_commit_order = commit_data.drop_duplicates(subset=['commit'], keep='first')['commit'].tolist()
    # Last commit in metrics order that exists in merged data
    last_commit = None
    for c in reversed(metrics_commit_order):
        if c in commits_with_data:
            last_commit = c
            break
    if last_commit is None:
        raise ValueError(
            "No commit from commitmetric.csv appears in the merged data (performance + static). "
            "Have you run performance collection for the commits in commitmetric? "
            "Merged data only contains commits that exist in the performance CSV."
        )
    last_in_metrics = commit_data.iloc[-1]['commit']
    if last_commit != last_in_metrics:
        print(f"Note: Last row in commitmetric.csv is {last_in_metrics}, but it has no performance data. "
              f"Predicting for the latest commit with full data: {last_commit}")
    
    # Filter data for the chosen commit
    commit_data_filtered = combined_data[combined_data['commit'] == last_commit]
    
    # Prepare features
    feature_columns = model_package['feature_columns']
    X = commit_data_filtered[feature_columns]
    
    # Scale features
    scaler = model_package['scaler']
    X_scaled = scaler.transform(X)
    
    # Get predictions from all models for each test case
    predictions = {}
    for algo_name, model in model_package['models'].items():
        if hasattr(model, "predict_proba"):
            proba = model.predict_proba(X_scaled)
            prob_pos = proba[:, 1]
        else:  # SVM
            prob_pos = model.decision_function(X_scaled)
            prob_pos = (prob_pos - prob_pos.min()) / (prob_pos.max() - prob_pos.min() + 1e-8)
        
        predictions[algo_name] = prob_pos
    
    # Aggregate predictions at commit level (average across all test cases)
    # For each algorithm, calculate average probability across all test cases for this commit
    algo_avg_probs = {}
    for algo_name, prob in predictions.items():
        algo_avg_probs[algo_name] = prob.mean()
    
    # Define algorithm order for consistent column ordering (same as original workflow)
    algorithm_order = ['CNB', 'LR', 'DT', 'MLP', 'SVM', 'RF']
    if XGB_AVAILABLE:
        algorithm_order.append('XGBoost')
    if LGBM_AVAILABLE:
        algorithm_order.append('LGBM')
    
    # Get available algorithms in order
    available_algorithms = [algo for algo in algorithm_order if algo in algo_avg_probs.keys()]
    algo_prob_cols = [f'{algo}_predicted_probability' for algo in available_algorithms]
    
    # Calculate overall average probability (average of all algorithm averages)
    overall_avg_prob = np.mean(list(algo_avg_probs.values()))
    
    # Commit-level regression prediction: 1 if average probability > 0.5, else 0
    predicted_regression = 1 if overall_avg_prob > 0.5 else 0
    
    # Create commit-level results DataFrame (one row per commit)
    # Order columns: commit, predicted_regression, avg_predicted_probability, then algorithm probabilities
    results_dict = {
        'commit': [last_commit],
        'predicted_regression': [predicted_regression],
        'avg_predicted_probability': [overall_avg_prob]
    }
    
    # Add individual model average probabilities in order
    for algo in available_algorithms:
        results_dict[f'{algo}_predicted_probability'] = [algo_avg_probs[algo]]
    
    results = pd.DataFrame(results_dict)
    
    # Reorder columns to match original workflow format
    column_order = ['commit', 'predicted_regression', 'avg_predicted_probability'] + algo_prob_cols
    results = results[column_order]
    
    return results


def build_commit_row_for_prediction(commit_hash, metrics_file, static_detection_file, feature_columns):
    """
    Build a single feature row for a commit that has commitmetric and optionally static data (no performance).
    Returns a DataFrame with one row containing only feature_columns; missing columns filled with 0.
    """
    metrics_data = pd.read_csv(metrics_file)
    row_metrics = metrics_data[metrics_data['commit'] == commit_hash]
    if len(row_metrics) == 0:
        raise ValueError(f"Commit {commit_hash} not found in commitmetric. It must have commitmetric to predict.")
    row_metrics = row_metrics.iloc[0:1].copy()

    static_data = pd.read_csv(static_detection_file)
    if 'commit_hash' in static_data.columns:
        static_data = static_data.rename(columns={'commit_hash': 'commit'})
    static_row = static_data[static_data['commit'] == commit_hash]
    if len(static_row) > 0:
        agg = static_row.agg({'mem_access_num': 'sum', 'call_cycle_num': 'sum'})
        row_metrics['mem_access_num'] = agg['mem_access_num']
        row_metrics['call_cycle_num'] = agg['call_cycle_num']
    else:
        row_metrics['mem_access_num'] = 0
        row_metrics['call_cycle_num'] = 0

    for col in feature_columns:
        if col not in row_metrics.columns:
            row_metrics[col] = 0
    X = row_metrics[feature_columns].copy()
    return X


def predict_commit_without_performance(model_package, commit_hash, metrics_file, performance_file, static_detection_file):
    """
    Predict regression for a commit that has commitmetric but NO performance data (static optional).
    The commit must exist in commitmetric and must NOT exist in performance; static can be missing (filled with 0).
    """
    metrics_data = pd.read_csv(metrics_file)
    if commit_hash not in metrics_data['commit'].values:
        raise ValueError(f"Commit {commit_hash} not found in commitmetric. It must have commitmetric to predict.")

    performance_data = pd.read_csv(performance_file)
    if 'commit_hash' in performance_data.columns:
        perf_commits = set(performance_data['commit_hash'].unique())
    else:
        perf_commits = set(performance_data['commit'].unique())
    if commit_hash in perf_commits:
        raise ValueError(f"Commit {commit_hash} has performance data. For --use we predict only commits without performance.")

    feature_columns = model_package['feature_columns']
    X = build_commit_row_for_prediction(commit_hash, metrics_file, static_detection_file, feature_columns)
    scaler = model_package['scaler']
    X_scaled = scaler.transform(X)

    predictions = {}
    for algo_name, model in model_package['models'].items():
        if hasattr(model, "predict_proba"):
            proba = model.predict_proba(X_scaled)
            prob_pos = proba[:, 1]
        else:
            prob_pos = model.decision_function(X_scaled)
            prob_pos = (prob_pos - prob_pos.min()) / (prob_pos.max() - prob_pos.min() + 1e-8)
        predictions[algo_name] = prob_pos

    algo_avg_probs = {algo_name: float(prob.mean()) for algo_name, prob in predictions.items()}
    algorithm_order = ['CNB', 'LR', 'DT', 'MLP', 'SVM', 'RF']
    if XGB_AVAILABLE:
        algorithm_order.append('XGBoost')
    if LGBM_AVAILABLE:
        algorithm_order.append('LGBM')
    available_algorithms = [a for a in algorithm_order if a in algo_avg_probs]
    algo_prob_cols = [f'{a}_predicted_probability' for a in available_algorithms]
    overall_avg_prob = np.mean(list(algo_avg_probs.values()))
    predicted_regression = 1 if overall_avg_prob > 0.5 else 0

    results_dict = {
        'commit': [commit_hash],
        'predicted_regression': [predicted_regression],
        'avg_predicted_probability': [overall_avg_prob]
    }
    for algo in available_algorithms:
        results_dict[f'{algo}_predicted_probability'] = [algo_avg_probs[algo]]
    results = pd.DataFrame(results_dict)
    column_order = ['commit', 'predicted_regression', 'avg_predicted_probability'] + algo_prob_cols
    results = results[column_order]
    return results


def get_last_commit_from_to_predict_file(to_predict_file):
    """Read to_predict_commits file and return the last non-empty line (commit hash)."""
    path = Path(to_predict_file) if not isinstance(to_predict_file, Path) else to_predict_file
    if not path.exists():
        raise FileNotFoundError(
            f"To-predict commits file not found: {path}. "
            "Create cpp/scripts/data/commithash/to_predict_commits.txt with one commit hash per line, or pass commithash: python3 ... --use <commithash>"
        )
    lines = [ln.strip() for ln in path.read_text().splitlines() if ln.strip()]
    if not lines:
        raise ValueError(
            f"To-predict commits file is empty: {path}. Add one commit hash per line, or pass commithash: python3 ... --use <commithash>"
        )
    return lines[-1]


def main():
    """Main function to execute the complete workflow"""
    # Parse command line arguments
    parser = argparse.ArgumentParser(description='Random Forest with Feature Selection - Model Training and Prediction')
    parser.add_argument('--build', action='store_true', help='Build and save models using all data')
    parser.add_argument('--use', action='store_true', help='Use saved models to predict a commit (no performance data). Default: last commit in to_predict_commits.txt')
    parser.add_argument('commithash', nargs='?', default=None, help='Optional: commit to predict. Must have commitmetric and no performance data. If omitted, last line of to_predict_commits.txt is used.')
    parser.add_argument('--model-file', type=str, default=None, help='Path to model file (default: from Constant.py)')
    
    args = parser.parse_args()
    
    # If no argument provided, show help and exit
    if not args.build and not args.use:
        parser.print_help()
        print("\n⚠️  Please specify either --build or --use")
        return
    
    # Check output directory permissions first
    try:
        check_output_directory_permissions()
    except PermissionError:
        # Re-raise with clear message
        raise
    
    # Define machine learning algorithms and their parameters (optimized for maximum performance)
    algorithms = {
        'CNB': ComplementNB,
        'LR': LogisticRegression,
        'DT': DecisionTreeClassifier,
        'MLP': MLPClassifier,
        'SVM': LinearSVC,
        'RF': RandomForestClassifier
    }
    
    # 如果XGBoost可用，添加到模型列表
    if XGB_AVAILABLE:
        algorithms['XGBoost'] = XGBClassifier
    
    # 如果LightGBM可用，添加到模型列表
    if LGBM_AVAILABLE:
        algorithms['LGBM'] = LGBMClassifier

    # Optimized parameters for maximum performance (allowing overfitting)
    algo_param_dist = {
        'CNB': {'alpha': 0.001},
        'LR': {'max_iter': 1000, 'class_weight': 'balanced', 'C': 1.0},
        'DT': {'criterion': 'entropy', 'max_features': None, 'max_depth': None,
               'min_samples_leaf': 1, 'min_samples_split': 2,
               'random_state': 0, 'class_weight': 'balanced'},
        'MLP': {'max_iter': 500, 'hidden_layer_sizes': (100, 50),
                'shuffle': True, 'learning_rate': 'adaptive', 'alpha': 0.001},
        'SVM': {'max_iter': 2000, 'class_weight': 'balanced', 'C': 1.0},
        'RF': {'n_estimators': 200, 'max_depth': None, 'max_features': 'sqrt',
               'random_state': 50, 'class_weight': 'balanced', 'min_samples_split': 2}
    }
    
    # 如果XGBoost可用，添加其参数
    if XGB_AVAILABLE:
        algo_param_dist['XGBoost'] = {'objective': 'binary:logistic', 'n_estimators': 200, 'max_depth': 10,
                                     'eta': 0.1, 'min_child_weight': 1, 'max_delta_step': 0,
                                     'colsample_bytree': 1.0, 'subsample': 1.0, 'learning_rate': 0.1,
                                     'verbosity': 0, 'random_state': 50, 'scale_pos_weight': 63}
    
    # 如果LightGBM可用，添加其参数
    if LGBM_AVAILABLE:
        algo_param_dist['LGBM'] = {'n_estimators': 200, 'max_depth': 10, 'learning_rate': 0.1, 
                                  'random_state': 50, 'class_weight': 'balanced', 'num_leaves': 31}
    
    # Handle --build mode: train and save models
    if args.build:
        # Load and merge data
        combined_data = load_and_merge_data(metrics_file, performance_file, static_detection_file)
        
        # Train and save models using all data
        model_file = args.model_file if args.model_file else MODEL_SAVED_MODEL_FILE
        train_and_save_model(combined_data, algorithms, algo_param_dist, feature_columns=None, model_file=model_file)
        print("\n✅ Model building completed!")
        return
    
    # Handle --use mode: load models and predict a commit that has commitmetric but no performance
    if args.use:
        model_file = args.model_file if args.model_file else MODEL_SAVED_MODEL_FILE
        model_package = load_model(model_file)
        commit_to_predict = args.commithash
        if commit_to_predict is None:
            commit_to_predict = get_last_commit_from_to_predict_file(TO_PREDICT_COMMITS_FILE)
            print(f"Using last commit from {TO_PREDICT_COMMITS_FILE}: {commit_to_predict}")
        else:
            print(f"Predicting specified commit: {commit_to_predict}")
        results = predict_commit_without_performance(
            model_package, commit_to_predict, metrics_file, performance_file, static_detection_file
        )
        output_file = results_prediction
        output_dir = Path(output_file).parent
        output_dir.mkdir(parents=True, exist_ok=True, mode=0o755)
        results.to_csv(output_file, index=False)
        print(f"Prediction saved to {output_file}")
        return
    
    # Original workflow (if neither --build nor --use is specified, but this shouldn't happen)
    # Load and merge data
    combined_data = load_and_merge_data(metrics_file, performance_file, static_detection_file)
    
    # Analyze feature importance with detailed analysis
    if XGB_AVAILABLE:
        feature_importance, f_scores, mi_scores, xgb_importance = analyze_feature_importance_detailed(combined_data, top_n=30)
    else:
        feature_importance, f_scores, mi_scores, xgb_importance = analyze_feature_importance_detailed(combined_data, top_n=30)
    
    # Create visualization
    if MATPLOTLIB_AVAILABLE:
        create_detailed_feature_importance_plot(feature_importance, f_scores, mi_scores, xgb_importance)
    
    # Generate comprehensive feature analysis
    optimized_features, feature_scores = generate_comprehensive_feature_analysis(combined_data, target_features=30)
    
    # Train and evaluate models with all features for maximum performance (10 times)
    N = 10
    final_results, predictions_data = split_data_and_train_test(combined_data, N, algorithms, algo_param_dist, feature_columns=None, return_predictions=True)

    # Find best model based on ROC AUC
    best_model = None
    best_roc_auc = 0
    
    for algorithm_name, metrics in final_results.items():
        avg_roc_auc = np.mean(metrics['roc_auc_scores'])
        
        # Track best model
        if avg_roc_auc > best_roc_auc:
            best_roc_auc = avg_roc_auc
            best_model = algorithm_name
    
    # Save prediction results aggregated by commit (all models)
    # Create results directory if it doesn't exist
    import os
    os.makedirs(results_dir, exist_ok=True)
    
    if predictions_data and len(predictions_data) > 0:
        # Combine all model predictions
        all_predictions_list = []
        for algo_name, pred_df in predictions_data.items():
            all_predictions_list.append(pred_df.copy())
        
        all_predictions = pd.concat(all_predictions_list, ignore_index=True)
    
        # Aggregate by commit: for each commit, calculate average probability per model
        commit_predictions = {}
        
        for commit in all_predictions['commit'].unique():
            commit_data = all_predictions[all_predictions['commit'] == commit]
            
            # For each algorithm, calculate average predicted probability for this commit
            algo_probs = {}
            algo_predictions = {}
            
            for algo_name in algorithms.keys():
                algo_commit_data = commit_data[commit_data['algorithm'] == algo_name]
                if len(algo_commit_data) > 0:
                    # Average probability across all tests for this commit and algorithm
                    avg_prob = algo_commit_data['predicted_probability'].mean()
                    algo_probs[algo_name] = avg_prob
                    # Predicted regression: 1 if average probability > 0.5
                    algo_predictions[algo_name] = 1 if avg_prob > 0.5 else 0
                else:
                    # If algorithm didn't have predictions for this commit, set to 0
                    algo_probs[algo_name] = 0.0
                    algo_predictions[algo_name] = 0
            
            commit_predictions[commit] = {
                'commit': commit,
                **{f'{algo}_predicted_probability': algo_probs[algo] for algo in algorithms.keys()}
            }
        
        # Convert to DataFrame
        prediction_df = pd.DataFrame(list(commit_predictions.values()))
        
        # Define algorithm order for consistent column ordering
        algorithm_order = ['CNB', 'LR', 'DT', 'MLP', 'SVM', 'RF']
        if XGB_AVAILABLE:
            algorithm_order.append('XGBoost')
        if LGBM_AVAILABLE:
            algorithm_order.append('LGBM')
    
        # Only include algorithms that are actually in the data
        available_algorithms = [algo for algo in algorithm_order if algo in algorithms.keys()]
        algo_prob_cols = [f'{algo}_predicted_probability' for algo in available_algorithms]
        
        # Calculate predicted_regression: 1 if majority of models predict regression (> 0.5)
        avg_prob_all_models = prediction_df[algo_prob_cols].mean(axis=1)
        prediction_df['predicted_regression'] = (avg_prob_all_models > 0.5).astype(int)
        prediction_df['avg_predicted_probability'] = avg_prob_all_models
        
        # Sort by average predicted probability (descending) to show highest risk commits first
        prediction_df = prediction_df.sort_values('avg_predicted_probability', ascending=False)
        
        # Reorder columns: commit, predicted_regression, avg_predicted_probability, then all algorithm probabilities in fixed order
        column_order = ['commit', 'predicted_regression', 'avg_predicted_probability'] + algo_prob_cols
        prediction_df = prediction_df[column_order]
        
        # Ensure output directory exists and is writable before saving
        output_dir = Path(results_prediction).parent
        output_dir.mkdir(parents=True, exist_ok=True, mode=0o755)
        
        try:
            prediction_df.to_csv(results_prediction, index=False)
        except PermissionError as e:
            error_msg = (
                f"❌ 无法保存预测结果到: {results_prediction}\n"
                f"   错误: {e}\n"
                f"   请检查目录权限并执行:\n"
                f"   sudo chown -R {os.getenv('USER', 'your_user')}:{os.getenv('USER', 'your_user')} {output_dir}"
            )
            print(error_msg)
            raise
    else:
        # Create an empty file with headers to indicate the issue
        # Define algorithm order for consistent column ordering
        algorithm_order = ['CNB', 'LR', 'DT', 'MLP', 'SVM', 'RF']
        if XGB_AVAILABLE:
            algorithm_order.append('XGBoost')
        if LGBM_AVAILABLE:
            algorithm_order.append('LGBM')
        available_algorithms = [algo for algo in algorithm_order if algo in algorithms.keys()]
        algo_prob_cols = [f'{algo}_predicted_probability' for algo in available_algorithms]
        empty_columns = ['commit', 'predicted_regression', 'avg_predicted_probability'] + algo_prob_cols
        empty_df = pd.DataFrame(columns=empty_columns)
        
        # Ensure output directory exists and is writable before saving
        output_dir = Path(results_prediction).parent
        output_dir.mkdir(parents=True, exist_ok=True, mode=0o755)
        
        try:
            empty_df.to_csv(results_prediction, index=False)
        except PermissionError as e:
            error_msg = (
                f"❌ 无法保存空预测结果到: {results_prediction}\n"
                f"   错误: {e}\n"
                f"   请检查目录权限并执行:\n"
                f"   sudo chown -R {os.getenv('USER', 'your_user')}:{os.getenv('USER', 'your_user')} {output_dir}"
            )
            print(error_msg)
            raise

if __name__ == "__main__":
    main()
