# coding: utf-8 # Add encoding declaration
import os
import pandas as pd
import json
from sklearn.model_selection import train_test_split
from sklearn.preprocessing import MinMaxScaler
from sklearn.svm import LinearSVC
from sklearn.naive_bayes import ComplementNB
from sklearn.linear_model import LogisticRegression
from sklearn.tree import DecisionTreeClassifier
from sklearn.neural_network import MLPClassifier
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import classification_report, confusion_matrix, accuracy_score, roc_auc_score, precision_recall_curve, auc, f1_score, precision_score, recall_score
from imblearn.combine import SMOTETomek
from imblearn.over_sampling import SMOTE
from xgboost import XGBClassifier
from lightgbm import LGBMClassifier
import numpy as np
import pickle
from sklearn.impute import SimpleImputer
import traceback
import sys
from collections import defaultdict, Counter # For counting votes
import itertools # For pairwise combinations

from src.python.model.Constant import (
    data_dir, 
    json_file,
    output_dir,
    model_save_dir,
    processor_save_dir
)


# --- 创建输出目录 ---
try:
    os.makedirs(model_save_dir, exist_ok=True)
    os.makedirs(processor_save_dir, exist_ok=True)
    print(f"输出目录已创建/确认: {output_dir}")
except Exception as e:
    print(f"错误: 无法创建输出目录 {output_dir}: {e}")
    sys.exit(1)

# --- Helper Functions (Identical to previous version) ---

# 获取目录下的所有指标文件路径
def get_metric_files(directory):
    files = []
    if not os.path.isdir(directory):
        print(f"错误: 目录 {directory} 不存在或不是一个目录。")
        return files
    for filename in os.listdir(directory):
        if filename.endswith('.csv'):
            files.append(os.path.join(directory, filename))
    if not files:
        print(f"警告: 在目录 {directory} 中没有找到 .csv 文件。")
    return files

# 检查所有文件的列名是否一致
def check_columns(data_dir):
    metric_files = get_metric_files(data_dir)
    if not metric_files:
        print("没有找到任何指标文件，无法检查列名。")
        return False
    # 增加对空文件的检查
    valid_files = []
    try:
        for file in metric_files:
             try:
                  if os.path.getsize(file) > 0:
                       valid_files.append(file)
                  else:
                       print(f"警告: 文件 {file} 为空，将跳过列名检查。")
             except FileNotFoundError:
                 print(f"警告: 文件 {file} 未找到，跳过。")
                 continue
             except Exception as e:
                 print(f"检查文件 {file} 大小时出错: {e}，跳过。")
                 continue

        if not valid_files:
             print("错误: 未找到有效的 (非空) CSV 文件进行列名检查。")
             return False

        print(f"将使用第一个有效文件进行列名比较: {valid_files[0]}")
        first_columns = pd.read_csv(valid_files[0]).columns
        for file in valid_files[1:]:
            try:
                columns = pd.read_csv(file).columns
                if not columns.equals(first_columns):
                    print(f"错误: 文件 {file} 的列名与第一个有效文件 {valid_files[0]} 不一致。")
                    print(f"第一个文件列名: {first_columns.tolist()}")
                    print(f"不一致文件列名: {columns.tolist()}")
                    return False
            except pd.errors.EmptyDataError:
                 print(f"警告: 读取文件 {file} 时遇到 EmptyDataError，跳过此文件检查。")
                 continue
            except Exception as e:
                 print(f"读取或检查文件 {file} 时发生错误: {e}")
                 return False

        print("所有有效文件的列名一致。")
        columns_list = first_columns.tolist()
        columns_json_path = os.path.join(processor_save_dir, 'feature_columns_from_check.json')
        try:
            with open(columns_json_path, 'w') as f:
                json.dump(columns_list, f)
            print(f"列名已保存到 {columns_json_path}")
        except Exception as e:
            print(f"警告: 保存列名文件时出错: {e}")

        return True
    except pd.errors.EmptyDataError:
         print(f"错误: 第一个有效文件 {valid_files[0]} 为空或无法读取。")
         return False
    except FileNotFoundError:
         print(f"错误: 第一个有效文件 {valid_files[0]} 未找到。")
         return False
    except Exception as e:
        print(f"检查列名时发生未知错误: {e}")
        traceback.print_exc()
        return False

# 合并所有指标文件并添加 "Runtime" 列
def merge_and_add_runtime(data_dir, json_file):
    metric_files = get_metric_files(data_dir)
    if not metric_files:
        print("没有指标文件可以合并。")
        return None, []

    data_list = []
    print("开始合并 CSV 文件...")
    valid_files_count = 0
    successfully_read_files = []
    try:
        for file in metric_files:
            try:
                if os.path.getsize(file) > 0:
                    # print(f"  读取: {file}") # Reduce verbosity maybe
                    data = pd.read_csv(file)
                    if not data.empty:
                         if 'commit' not in data.columns:
                              print(f"  警告: 文件 {file} 缺少 'commit' 列，已跳过。")
                              continue
                         data_list.append(data)
                         valid_files_count += 1
                         successfully_read_files.append(file)
                    # else: print(f"  警告: 文件 {file} 读取后为空，已跳过。") # Reduce verbosity
                # else: print(f"  警告: 文件 {file} 为空，已跳过。") # Reduce verbosity

            except pd.errors.EmptyDataError:
                 # print(f"  警告: 读取文件 {file} 时遇到 EmptyDataError，已跳过。") # Reduce verbosity
                 continue
            except Exception as e:
                 print(f"  警告: 读取文件 {file} 时出错: {e}，已跳过。")
                 continue

        if not data_list:
             print("错误: 没有成功读取到任何包含 'commit' 列的有效数据。")
             return None, []

        if valid_files_count > 1:
            first_cols = data_list[0].columns
            for i, df in enumerate(data_list[1:], 1):
                if not df.columns.equals(first_cols):
                    print(f"错误: 文件 {successfully_read_files[i]} 的列名与第一个文件 {successfully_read_files[0]} 不一致（在合并阶段发现）。")
                    return None, []


        combined_data = pd.concat(data_list, ignore_index=True)
        print(f"合并完成，从 {valid_files_count} 个有效文件中读取，总共 {len(combined_data)} 条记录。")

    except Exception as e:
        print(f"合并 CSV 文件时出错: {e}")
        traceback.print_exc()
        return None, []

    print(f"读取 JSON 文件: {json_file}")
    try:
        with open(json_file, 'r') as f:
            data_json = json.load(f)
        inducing_commits = set(item['inducing_commit_hash'] for item in data_json if 'inducing_commit_hash' in item)
        print(f"从 JSON 文件中找到 {len(inducing_commits)} 个 inducing commits。")
    except FileNotFoundError:
        print(f"错误: JSON 文件 {json_file} 未找到。")
        return None, []
    except Exception as e:
        print(f"读取或解析 JSON 文件时出错: {e}")
        traceback.print_exc()
        return None, []

    if 'commit' not in combined_data.columns:
        print("错误: 合并后的数据中缺少 'commit' 列，无法添加 'Runtime' 标签。")
        return None, []

    combined_data['commit'] = combined_data['commit'].astype(str)
    inducing_commits_str = set(map(str, inducing_commits))

    combined_data['Runtime'] = combined_data['commit'].apply(lambda x: 1 if x in inducing_commits_str else 0)
    runtime_counts = combined_data['Runtime'].value_counts()
    print(f"'Runtime' 列已添加。 正样本 (1): {runtime_counts.get(1, 0)}, 负样本 (0): {runtime_counts.get(0, 0)}")

    print("检查并转换数据类型...")
    non_metrics_for_dtype = ['commit', 'parent_commit', 'Runtime']
    feature_columns_list = []
    potential_feature_cols = [col for col in combined_data.columns if col not in non_metrics_for_dtype]

    if not potential_feature_cols:
         print("错误: 数据中除了标识列和目标列外，没有其他列可作为特征。")
         return None, []

    print(f"潜在特征列: {potential_feature_cols}")
    for col in potential_feature_cols:
        original_dtype = combined_data[col].dtype
        original_nan_count = combined_data[col].isnull().sum()
        if pd.api.types.is_numeric_dtype(original_dtype):
            # print(f"  信息: 列 '{col}' 已是数值类型 ({original_dtype})。") # Reduce verbosity
            # if original_nan_count > 0: print(f"    它包含 {original_nan_count} 个 NaN 值。将在后续步骤中处理。") # Reduce verbosity
            feature_columns_list.append(col)
            continue

        combined_data[col] = pd.to_numeric(combined_data[col], errors='coerce')
        new_nan_count = combined_data[col].isnull().sum()
        if combined_data[col].dtype in [np.int64, np.float64]:
            # print(f"  信息: 列 '{col}' (原类型 {original_dtype}) 已成功转换为数值类型 ({combined_data[col].dtype})。") # Reduce verbosity
            # if new_nan_count > original_nan_count: print(f"    转换引入了 {new_nan_count - original_nan_count} 个 NaN 值。将在后续步骤中处理。") # Reduce verbosity
            # elif new_nan_count > 0: print(f"    它包含 {new_nan_count} 个 NaN 值。将在后续步骤中处理。") # Reduce verbosity
            feature_columns_list.append(col)
        # else: print(f"  警告: 列 '{col}' (原类型 {original_dtype}) 无法完全转换为数值类型，将被忽略作为特征。") # Reduce verbosity

    if not feature_columns_list:
         print("错误: 没有列能成功转换为数值类型并用作特征。")
         return None, []

    print(f"\n数据类型检查和转换完成。识别出的最终特征列 ({len(feature_columns_list)})") #: {feature_columns_list}") # Don't print long list

    final_feature_list_path = os.path.join(processor_save_dir, 'feature_columns.json')
    try:
        with open(final_feature_list_path, 'w') as f:
            json.dump(feature_columns_list, f)
        print(f"最终特征列列表已保存到 {final_feature_list_path}")
    except Exception as e:
            print(f"警告: 保存最终特征列列表文件时出错: {e}")

    return combined_data, feature_columns_list


# --- Training, Evaluation (Multi-Threshold, Store Predictions), and Saving Function ---
def train_evaluate_save_single_model(data, feature_cols, algorithms, algo_param_dist, test_size=0.1, random_state=42):
    """
    对数据进行一次划分，训练、评估(多阈值, 存储预测)并保存模型及预处理器。
    Args:
        data (pd.DataFrame): 包含特征和 'Runtime' 目标列的完整数据集。
        feature_cols (list): 要使用的特征列名列表。
        algorithms (dict): 包含算法名称和类的字典。
        algo_param_dist (dict): 包含算法参数的字典。
        test_size (float): 划分给测试集的数据比例。
        random_state (int): 随机种子。
    Returns:
        dict: 每个算法的评估结果 (包含多阈值指标和原始预测)。
        pd.DataFrame: 测试集的 DataFrame (X_test_df)，如果生成了测试集。
        pd.Series: 测试集的标签 (Y_test)，如果生成了测试集。
    """
    X_test_df_return, Y_test_return = None, None # Initialize return values
    if data is None or data.empty:
        print("错误: 输入数据为空，无法进行训练。")
        return {}, X_test_df_return, Y_test_return
    if not feature_cols:
         print("错误: 未提供特征列，无法进行训练。")
         return {}, X_test_df_return, Y_test_return

    # --- 数据划分 ---
    if test_size > 0 and test_size < 1:
        print(f"将数据划分为 {1-test_size:.0%} 训练集和 {test_size:.0%} 测试集...")
        try:
            if 'Runtime' not in data.columns:
                 print("错误: 数据中缺少 'Runtime' 列，无法进行划分。")
                 return {}, X_test_df_return, Y_test_return
            y = data['Runtime']
            min_class_count = y.value_counts().min()
            stratify_param = y if min_class_count >= 2 else None
            if stratify_param is None:
                 print(f"警告: 最小类别只有 {min_class_count} 个样本，无法进行分层抽样。")

            X = data[feature_cols]
            X_train_df, X_test_df, Y_train, Y_test = train_test_split(
                X, y, test_size=test_size, random_state=random_state, stratify=stratify_param
            )
            # Store test set for return
            X_test_df_return = X_test_df.copy() # Copy to avoid modification issues
            Y_test_return = Y_test.copy()
            print(f"训练集大小: {X_train_df.shape}, 测试集大小: {X_test_df.shape}")
            print(f"训练集标签分布:\n{Y_train.value_counts(normalize=True).round(4)}")
            print(f"测试集标签分布:\n{Y_test.value_counts(normalize=True).round(4)}")
            train_on_full_data = False
        except Exception as e:
             print(f"数据划分时出错: {e}. 将尝试在全部数据上训练。")
             traceback.print_exc()
             X_train_df = data[feature_cols]
             Y_train = data['Runtime']
             X_test_df, Y_test = None, None
             train_on_full_data = True
             test_size = 0
    elif test_size == 0:
         print("将在所有数据上训练模型 (test_size=0)。无法在脚本内评估或分析重叠。")
         X_train_df = data[feature_cols]
         Y_train = data['Runtime']
         X_test_df, Y_test = None, None
         train_on_full_data = True
    else:
         print(f"错误: test_size 参数无效 ({test_size})。应在 [0, 1) 范围内。")
         return {}, X_test_df_return, Y_test_return

    # --- 预处理器的拟合与保存 ---
    print("\n--- 拟合预处理器 (Imputer 和 Scaler) ---")
    imputer = SimpleImputer(strategy='mean')
    try:
        if X_train_df.isnull().values.any():
             print("  训练数据中检测到 NaN 值，将进行填充。")
             X_train_imputed = imputer.fit_transform(X_train_df)
        else:
             print("  训练数据中无 NaN 值，Imputer 已初始化。")
             imputer.fit(X_train_df)
             X_train_imputed = X_train_df.values
        imputer_path = os.path.join(processor_save_dir, 'imputer.pkl')
        with open(imputer_path, 'wb') as f: pickle.dump(imputer, f)
        print(f"Imputer 已保存到: {imputer_path}")
    except Exception as e:
        print(f"错误: 拟合或保存 Imputer 时出错: {e}")
        traceback.print_exc()
        return {}, X_test_df_return, Y_test_return

    scaler = MinMaxScaler()
    try:
        X_train_scaled = scaler.fit_transform(X_train_imputed)
        scaler_path = os.path.join(processor_save_dir, 'scaler.pkl')
        with open(scaler_path, 'wb') as f: pickle.dump(scaler, f)
        print(f"Scaler 已保存到: {scaler_path}")
    except Exception as e:
        print(f"错误: 拟合或保存 Scaler 时出错: {e}")
        traceback.print_exc()
        return {}, X_test_df_return, Y_test_return

    # --- 重采样 (仅在训练数据上) ---
    print("\n--- 数据重采样 (SMOTETomek) ---")
    X_train_resampled, Y_train_resampled = X_train_scaled, Y_train
    pos_count_before_resample = np.sum(Y_train == 1)
    required_minority_samples = 6
    if pos_count_before_resample < required_minority_samples:
        print(f"警告: 原始训练集中少数类样本过少 ({pos_count_before_resample})，需要至少 {required_minority_samples}。跳过重采样。")
    else:
        try:
            smote_tomek = SMOTETomek(random_state=random_state)
            X_train_resampled, Y_train_resampled = smote_tomek.fit_resample(X_train_scaled, Y_train)
            print(f"重采样完成。重采样后形状: {X_train_resampled.shape}, "
                  f"标签分布: 0s={np.sum(Y_train_resampled == 0)}, 1s={np.sum(Y_train_resampled == 1)}")
        except ValueError as ve:
            print(f"SMOTETomek 错误: {ve}. 跳过重采样。")
        except Exception as e:
            print(f"重采样时发生未知错误: {e}. 跳过重采样。")
            traceback.print_exc()

    # --- 训练、评估 (多阈值, 存预测) 和保存模型 ---
    results = {}
    print("\n--- 训练、评估 (多阈值, 存预测) 和保存各个模型 ---")
    for algorithm_name, algorithm in algorithms.items():
        print(f"\n----- 处理模型: {algorithm_name} -----")
        try:
            # --- 构建模型 ---
            # print("构建模型...") # Reduce verbosity
            current_params = algo_param_dist.get(algorithm_name, {}).copy()
            if algorithm_name == 'XGBoost':
                neg_count = np.sum(Y_train == 0)
                pos_count = pos_count_before_resample
                if pos_count > 0:
                    calculated_scale_pos_weight = neg_count / pos_count
                    if 'scale_pos_weight' not in current_params:
                        current_params['scale_pos_weight'] = calculated_scale_pos_weight
                        # print(f"  为 XGBoost 动态计算并设置 scale_pos_weight: {calculated_scale_pos_weight:.2f}") # Reduce verbosity
                # else: print("  警告: 原始训练集中无正样本，无法计算 scale_pos_weight。") # Reduce verbosity
            clf = algorithm(**current_params)

            # --- 训练模型 ---
            print(f"训练模型 {algorithm_name}...")
            clf.fit(X_train_resampled, Y_train_resampled)
            print("训练完成。")

            # --- 保存模型 ---
            model_filename = os.path.join(model_save_dir, f"{algorithm_name}_final.pkl")
            try:
                with open(model_filename, 'wb') as f_out: pickle.dump(clf, f_out)
                print(f"模型已保存到: {model_filename}")
            except Exception as e:
                print(f"错误: 保存模型 {model_filename} 失败: {e}")
                results[algorithm_name] = {'error': f'Model saving failed: {e}'}

            # --- 评估模型 (如果存在测试集) ---
            algo_results = results.get(algorithm_name, {}) # Get existing dict if saving failed

            if not train_on_full_data and X_test_df is not None and Y_test is not None:
                print("在测试集上评估模型 (多阈值)...")
                try:
                    # >> 预处理测试数据 <<
                    if X_test_df.isnull().values.any():
                         # print("  测试数据中检测到 NaN 值，将使用已拟合的 Imputer 进行填充。") # Reduce verbosity
                         X_test_imputed = imputer.transform(X_test_df)
                    else:
                         # print("  测试数据中无 NaN 值。") # Reduce verbosity
                         X_test_imputed = X_test_df.values
                    X_test_scaled = scaler.transform(X_test_imputed)
                    # print("  测试数据预处理完成。") # Reduce verbosity

                    # >> 获取预测概率 <<
                    prob_pos = None
                    # print("  尝试获取预测概率...") # Reduce verbosity
                    if hasattr(clf, "predict_proba"):
                        try: prob_pos = clf.predict_proba(X_test_scaled)[:, 1]
                        except Exception: pass # Ignore errors for now, will fallback
                    if prob_pos is None and hasattr(clf, "decision_function"):
                         try:
                            decision = clf.decision_function(X_test_scaled)
                            if decision.ndim == 1:
                                decision_min, decision_max = decision.min(), decision.max()
                                if decision_max > decision_min: prob_pos = (decision - decision_min) / (decision_max - decision_min)
                                else: prob_pos = np.full_like(decision, 0.5)
                         except Exception: pass
                    # if prob_pos is None: print("  信息: 无法获取概率或置信分数。将使用 predict() 进行评估。") # Reduce verbosity

                    # --- 评估逻辑 ---
                    raw_predictions_this_model = {} # Store raw predictions {threshold: prediction_array}
                    if prob_pos is not None:
                        # >> 计算与阈值无关的指标 <<
                        try:
                            roc_auc = roc_auc_score(Y_test, prob_pos)
                            precision_curve, recall_curve, _ = precision_recall_curve(Y_test, prob_pos)
                            pr_auc = auc(recall_curve, precision_curve)
                            algo_results['roc_auc'] = roc_auc
                            algo_results['pr_auc'] = pr_auc
                            print(f"\n  阈值无关指标: ROC AUC={roc_auc:.4f}, PR AUC={pr_auc:.4f}")
                        except ValueError as auc_ve:
                             print(f"  警告: 计算 AUC 指标时出错: {auc_ve}")
                             algo_results['roc_auc'], algo_results['pr_auc'] = None, None
                        except Exception as auc_e:
                             print(f"  警告: 计算 AUC 指标时发生未知错误: {auc_e}")
                             algo_results['roc_auc'], algo_results['pr_auc'] = None, None

                        # >> 迭代阈值 <<
                        thresholds = np.arange(0.5, 0.91, 0.05).round(2)
                        threshold_eval_results = {}
                        print("  按阈值评估:")
                        for threshold in thresholds:
                            threshold_key = f"{threshold:.2f}"
                            prediction = (prob_pos >= threshold).astype(np.uint8) # Use uint8 for memory efficiency
                            raw_predictions_this_model[threshold_key] = prediction # <<< STORE RAW PREDICTION ARRAY

                            accuracy = accuracy_score(Y_test, prediction)
                            f1 = f1_score(Y_test, prediction, pos_label=1, zero_division=0)
                            precision = precision_score(Y_test, prediction, pos_label=1, zero_division=0)
                            recall = recall_score(Y_test, prediction, pos_label=1, zero_division=0)
                            conf_matrix = confusion_matrix(Y_test, prediction)
                            tn, fp, fn, tp = 0, 0, 0, 0
                            if conf_matrix.shape == (2, 2): tn, fp, fn, tp = conf_matrix.ravel()
                            else: # Handle edge case predictions
                                unique_preds = np.unique(prediction)
                                if len(unique_preds) == 1:
                                    if unique_preds[0] == 0: tn, fn = np.sum(Y_test == 0), np.sum(Y_test == 1)
                                    else: fp, tp = np.sum(Y_test == 0), np.sum(Y_test == 1)
                            specificity = tn / (tn + fp) if (tn + fp) > 0 else 0

                            metrics_at_threshold = {'accuracy': accuracy, 'f1_score (class 1)': f1,
                                'precision (class 1)': precision, 'recall (class 1)': recall,
                                'specificity (class 0)': specificity, 'TP': int(tp), 'FP': int(fp), 'FN': int(fn), 'TN': int(tn)}
                            threshold_eval_results[threshold_key] = metrics_at_threshold

                            # print(f"    阈值={threshold_key}: F1={f1:.4f}, Rec={recall:.4f}, Prec={precision:.4f} (TP:{tp}, FP:{fp}, FN:{fn}, TN:{tn})") # Less verbose output
                        algo_results['evaluation_by_threshold'] = threshold_eval_results
                        algo_results['predictions_by_threshold'] = raw_predictions_this_model # <<< ADD RAW PREDICTIONS TO RESULTS

                    else:
                        # >> 处理只有 clf.predict() 的情况 <<
                        print("\n  使用模型的默认 predict() 方法进行评估 (单一结果)。")
                        try:
                            prediction = clf.predict(X_test_scaled).astype(np.uint8)
                            raw_predictions_this_model['default'] = prediction # <<< STORE RAW PREDICTION ARRAY

                            accuracy = accuracy_score(Y_test, prediction)
                            f1 = f1_score(Y_test, prediction, pos_label=1, zero_division=0)
                            precision = precision_score(Y_test, prediction, pos_label=1, zero_division=0)
                            recall = recall_score(Y_test, prediction, pos_label=1, zero_division=0)
                            conf_matrix = confusion_matrix(Y_test, prediction)
                            tn, fp, fn, tp = 0, 0, 0, 0
                            if conf_matrix.shape == (2, 2): tn, fp, fn, tp = conf_matrix.ravel()
                            specificity = tn / (tn + fp) if (tn + fp) > 0 else 0

                            default_metrics = {'accuracy': accuracy, 'f1_score (class 1)': f1,
                                'precision (class 1)': precision, 'recall (class 1)': recall,
                                'specificity (class 0)': specificity, 'TP': int(tp), 'FP': int(fp), 'FN': int(fn), 'TN': int(tn)}
                            algo_results['evaluation_default_predict'] = default_metrics
                            algo_results['predictions_default'] = raw_predictions_this_model # <<< ADD RAW PREDICTIONS TO RESULTS
                            algo_results['roc_auc'], algo_results['pr_auc'] = None, None
                            print(f"    默认 Predict 结果: F1={f1:.4f}, Rec={recall:.4f}, Prec={precision:.4f} (TP:{tp}, FP:{fp}, FN:{fn}, TN:{tn})")
                        except Exception as predict_eval_e:
                             print(f"  错误: 使用 predict() 进行评估时失败: {predict_eval_e}")
                             algo_results['evaluation_default_predict'] = {'error': str(predict_eval_e)}

                    results[algorithm_name] = algo_results
                except Exception as eval_e:
                    print(f"错误: 在评估 {algorithm_name} 期间发生意外错误: {eval_e}")
                    traceback.print_exc()
                    if algorithm_name not in results: results[algorithm_name] = {}
                    results[algorithm_name]['error'] = f'Evaluation failed critically: {eval_e}'
            else:
                # print("跳过评估，因为 test_size=0 或测试数据准备失败。") # Reduce verbosity
                if algorithm_name not in results: results[algorithm_name] = {}
                results[algorithm_name]['status'] = 'Trained, not evaluated'
        except Exception as train_e:
            print(f"严重错误: 处理模型 {algorithm_name} 时失败 (训练或设置阶段): {train_e}")
            traceback.print_exc()
            results[algorithm_name] = {'error': f'Training or setup failed: {train_e}'}

    # Return results and also the test set DataFrame/Series if they exist
    return results, X_test_df_return, Y_test_return


# --- New Analysis Function ---
def analyze_prediction_overlaps(evaluation_results, X_test_df, Y_test):
    """
    Analyzes overlaps in positive predictions across models and thresholds.
    Args:
        evaluation_results (dict): Results from train_evaluate_save_single_model,
                                   must contain raw predictions.
        X_test_df (pd.DataFrame): The test set features DataFrame (used for index).
        Y_test (pd.Series): The true labels for the test set.
    Returns:
        dict: Analysis results including vote counts and intersection details.
    """
    print("\n--- 开始分析预测重叠和投票 ---")
    analysis = {}
    if X_test_df is None or Y_test is None:
        print("错误: 无法分析重叠，因为没有测试集数据。")
        return analysis

    test_indices = X_test_df.index # Get the original indices of the test data points
    num_test_samples = len(test_indices)

    # 1. Extract positive predictions for each model/threshold
    # Structure: positive_indices[model_name][threshold_str] = set(indices where prediction is 1)
    positive_indices = defaultdict(dict)
    valid_models_for_analysis = []

    for model_name, results in evaluation_results.items():
        if 'error' in results or 'status' in results:
            print(f"跳过模型 {model_name} 的分析，因为它存在错误或未评估。")
            continue

        predictions_found = False
        if 'predictions_by_threshold' in results:
            valid_models_for_analysis.append(model_name)
            for threshold_str, pred_array in results['predictions_by_threshold'].items():
                if len(pred_array) == num_test_samples: # Ensure prediction array matches test set size
                    positive_mask = (pred_array == 1)
                    positive_indices[model_name][threshold_str] = set(test_indices[positive_mask])
                    predictions_found = True
                else:
                    print(f"警告: 模型 {model_name} 阈值 {threshold_str} 的预测长度 ({len(pred_array)}) 与测试集长度 ({num_test_samples}) 不匹配，已跳过。")
        elif 'predictions_default' in results: # Handle models using only predict()
             valid_models_for_analysis.append(model_name)
             pred_array = results['predictions_default'].get('default')
             if pred_array is not None and len(pred_array) == num_test_samples:
                  positive_mask = (pred_array == 1)
                  positive_indices[model_name]['default'] = set(test_indices[positive_mask])
                  predictions_found = True
             else:
                  print(f"警告: 模型 {model_name} 的默认预测长度与测试集长度不匹配或缺失，已跳过。")

        if not predictions_found:
            print(f"警告: 未能为模型 {model_name} 提取任何有效的预测结果。")
            if model_name in valid_models_for_analysis:
                 valid_models_for_analysis.remove(model_name) # Remove if no preds found

    if not valid_models_for_analysis:
         print("错误: 没有模型可用于重叠分析。")
         return analysis

    print(f"有效参与分析的模型: {valid_models_for_analysis}")

    # 2. Calculate vote count per data point
    # Vote = how many (model, threshold) pairs predicted this point as positive
    # Using thresholds >= 0.5 (as evaluated)
    data_point_votes = Counter()
    total_possible_votes_per_point = 0 # Track max possible votes
    true_positives_indices = set(Y_test[Y_test == 1].index) # Indices of actual positive samples

    for model_name in valid_models_for_analysis:
        if model_name in positive_indices:
            for threshold_str, indices_set in positive_indices[model_name].items():
                total_possible_votes_per_point += 1 # Increment for each valid model-threshold pair
                for index in indices_set:
                    data_point_votes[index] += 1

    analysis['total_possible_votes'] = total_possible_votes_per_point // len(valid_models_for_analysis) if valid_models_for_analysis else 0 # Avg possible per model
    analysis['votes_per_data_point'] = dict(data_point_votes)

    # 3. Identify most likely problematic data points (highest votes)
    sorted_votes = data_point_votes.most_common() # List of (index, vote_count) sorted by count desc
    analysis['data_points_by_vote_count'] = sorted_votes

    print(f"\n--- 数据点投票分析 (共 {total_possible_votes_per_point} 个 model-threshold 组合) ---")
    print(f"总共 {len(sorted_votes)} 个数据点至少被一个组合预测为正类。")
    # Display top N data points
    top_n = 20
    print(f"\n--- 最常被预测为正类 (Top {top_n}) 的数据点 (索引和投票数): ---")
    print(f" (索引)\t\t(投票数)\t(是否真阳性)")
    print("-" * 45)
    for index, count in sorted_votes[:top_n]:
        is_tp = "是" if index in true_positives_indices else "否"
        print(f" {index}\t\t{count}\t\t({is_tp})")

    # 4. Calculate pairwise intersections (optional, can be computationally intensive)
    # Let's focus on intersection at a specific threshold, e.g., the "best F1" threshold found earlier or a fixed one like 0.70
    analysis['pairwise_intersections'] = {}
    target_threshold_for_intersect = "0.70" # Example threshold
    print(f"\n--- 模型两两交集分析 (在阈值 {target_threshold_for_intersect}) ---")
    intersection_details = {}

    model_pairs = list(itertools.combinations(valid_models_for_analysis, 2))
    if not model_pairs:
         print("需要至少两个有效模型才能计算交集。")
    else:
        for model_a, model_b in model_pairs:
            set_a = positive_indices.get(model_a, {}).get(target_threshold_for_intersect)
            set_b = positive_indices.get(model_b, {}).get(target_threshold_for_intersect)

            pair_key = f"{model_a}_vs_{model_b}"

            if set_a is not None and set_b is not None:
                intersection_set = set_a.intersection(set_b)
                intersection_count = len(intersection_set)
                union_set = set_a.union(set_b)
                jaccard_index = intersection_count / len(union_set) if len(union_set) > 0 else 0

                intersection_details[pair_key] = {
                    'count_A': len(set_a),
                    'count_B': len(set_b),
                    'intersection_count': intersection_count,
                    'jaccard_index': round(jaccard_index, 4),
                    # 'intersection_indices': list(intersection_set) # Optional: store indices, can be large
                }
                print(f"  {model_a} ({len(set_a)}) vs {model_b} ({len(set_b)}): "
                      f"交集={intersection_count}, Jaccard={jaccard_index:.4f}")
            else:
                intersection_details[pair_key] = {'error': f'缺少阈值 {target_threshold_for_intersect} 的预测'}
                print(f"  {model_a} vs {model_b}: 无法计算交集 (缺少阈值 {target_threshold_for_intersect} 的预测)")

        analysis['pairwise_intersections'][f'threshold_{target_threshold_for_intersect}'] = intersection_details

    print("\n--- 分析完成 ---")
    return analysis


# --- 主函数 ---
def main():
    print("--- 开始执行单次训练、评估 (多阈值, 存预测) 和保存流程 ---")
    run_timestamp = pd.Timestamp.now().strftime('%Y%m%d_%H%M%S')

    # 1. 检查列名
    print("\n--- 步骤 1: 检查 CSV 文件列名一致性 ---")
    if not check_columns(data_dir):
        print("列名检查失败或文件存在问题，脚本终止。")
        return

    # 2. 合并数据
    print("\n--- 步骤 2: 合并数据并添加 Runtime 标签 ---")
    combined_data, feature_columns = merge_and_add_runtime(data_dir, json_file)

    if combined_data is None or combined_data.empty or not feature_columns:
        print("数据合并、标签添加或特征列识别失败，脚本终止。")
        return
    print(f"\n--- 合并后的数据信息 ---")
    print(f"数据形状: {combined_data.shape}")
    # print(f"使用的特征列 ({len(feature_columns)}): {feature_columns}") # Too long maybe
    runtime_dist = combined_data['Runtime'].value_counts()
    print(f"Runtime 标签分布: 0={runtime_dist.get(0,0)}, 1={runtime_dist.get(1,0)}")


    # 3. 定义算法和参数
    print("\n--- 步骤 3: 定义模型和参数 ---")
    algorithms = {
        'CNB': ComplementNB, 'LR': LogisticRegression, 'DT': DecisionTreeClassifier,
        'MLP': MLPClassifier, 'SVM': LinearSVC, 'XGBoost': XGBClassifier,
        'RF': RandomForestClassifier, 'LGBM': LGBMClassifier
    }
    algo_param_dist = { # Using parameters from previous complete example
        'CNB': {'alpha': 0.001},
        'LR': {'max_iter': 1000, 'class_weight': 'balanced', 'solver': 'liblinear', 'random_state': 42},
        'DT': {'criterion': 'entropy', 'max_features': 0.3, 'max_depth': 8,
               'min_samples_leaf': 5, 'min_samples_split': 10,
               'random_state': 42, 'class_weight': 'balanced'},
        'MLP': {'max_iter': 500, 'hidden_layer_sizes': (64, 32), 'activation': 'relu', 'solver': 'adam',
                'alpha': 0.0001, 'batch_size':'auto', 'learning_rate': 'adaptive', 'learning_rate_init': 0.001,
                'shuffle': True, 'random_state': 42, 'early_stopping': True, 'n_iter_no_change': 10,
                'validation_fraction': 0.1},
        'SVM': {'max_iter': 5000, 'class_weight': 'balanced', 'random_state': 42, 'dual': False, 'C': 1.0},
        'XGBoost': {'objective': 'binary:logistic', 'n_estimators': 150, 'max_depth': 7, 'learning_rate': 0.05,
                    'min_child_weight': 3, 'gamma': 0.1, 'colsample_bytree': 0.7, 'subsample': 0.7,
                    'verbosity': 0,'random_state': 42, 'eval_metric':'logloss'},
        'RF': {'n_estimators': 150, 'max_depth': 12, 'min_samples_leaf': 3, 'min_samples_split': 8,
               'random_state': 42,'class_weight': 'balanced', 'n_jobs': -1, 'max_features': 'sqrt'},
        'LGBM': {'n_estimators': 150, 'max_depth': 7, 'learning_rate': 0.05, 'min_child_samples': 20,
                 'num_leaves': 31, 'random_state': 42, 'class_weight': 'balanced', 'n_jobs': -1,
                 'reg_alpha': 0.1, 'reg_lambda': 0.1, 'colsample_bytree': 0.8, 'subsample': 0.8}
    }
    print("模型和参数已定义。")


    # 4. 执行单次训练、评估 (多阈值, 存预测) 和保存
    current_test_size = 0.1 # <<< 控制测试集比例 (e.g., 0.1 for 10%)
    print(f"\n--- 步骤 4: 开始训练、评估 (Test Size={current_test_size:.0%}) 和模型保存 ---")
    evaluation_results, X_test_df, Y_test = train_evaluate_save_single_model(
        combined_data,
        feature_columns,
        algorithms,
        algo_param_dist,
        test_size=current_test_size,
        random_state=42
    )

    # 5. 输出评估结果
    print("\n--- 步骤 5: 输出评估结果 ---")
    if current_test_size == 0:
         print("模型在所有数据上训练，未进行评估。")
    elif evaluation_results:
        print(f"\n--- 详细评估结果 (在 {current_test_size:.0%} 的测试集上) ---")
        # (Optional: Add back the detailed print loop for metrics per threshold if needed)
        # ... (Loop through evaluation_results and print metrics as in the previous version) ...
        print("详细评估指标已在训练过程中打印。") # Assume user saw them during the run
    else:
        print("错误: 未生成任何评估结果。")


    # 6. 执行预测重叠分析 (如果评估已执行)
    if current_test_size > 0 and evaluation_results and X_test_df is not None:
        print("\n--- 步骤 6: 分析预测重叠 ---")
        overlap_analysis_results = analyze_prediction_overlaps(evaluation_results, X_test_df, Y_test)
        # The analysis function already prints its findings.
        # You could optionally save 'overlap_analysis_results' to a file here.
        analysis_output_path = os.path.join(output_dir, 'overlap_analysis.json')
        try:
             # Convert sets/counters if necessary before saving complex structures to JSON
             # For simplicity, analysis function mainly prints; saving might need adjustments
             # Example: Convert Counter to dict for saving
             if 'votes_per_data_point' in overlap_analysis_results:
                  overlap_analysis_results['votes_per_data_point'] = dict(overlap_analysis_results['votes_per_data_point'])
             # Example: Convert sets in intersections if they were stored
             # ...

             # with open(analysis_output_path, 'w') as f:
             #      json.dump(overlap_analysis_results, f, indent=2)
             # print(f"重叠分析结果 (部分) 已尝试保存到: {analysis_output_path}")
             pass # Skip saving JSON for now as it requires careful type handling
        except Exception as e:
             print(f"警告: 保存重叠分析结果到 JSON 时出错: {e}")

    elif current_test_size == 0:
         print("\n步骤 6: 跳过重叠分析，因为模型在全部数据上训练 (test_size=0)。")
    else:
         print("\n步骤 6: 跳过重叠分析，因为评估失败或测试数据不可用。")


    print(f"\n--- 脚本执行完毕 ({pd.Timestamp.now().strftime('%Y-%m-%d %H:%M:%S')}) ---")


if __name__ == "__main__":
    main()