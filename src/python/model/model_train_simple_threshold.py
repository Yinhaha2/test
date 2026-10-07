import os
import pandas as pd
import json
from sklearn.model_selection import train_test_split # 用于单次划分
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
import sys # For sys.exit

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
    sys.exit(1) # Exit if directories can't be created


# --- Helper Functions ---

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
        return False # 返回检查结果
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
                    return False # 返回检查结果
            except pd.errors.EmptyDataError:
                 print(f"警告: 读取文件 {file} 时遇到 EmptyDataError，跳过此文件检查。")
                 continue # 跳过空文件或格式错误的文件
            except Exception as e:
                 print(f"读取或检查文件 {file} 时发生错误: {e}")
                 return False # 出现其他读取错误则失败退出

        print("所有有效文件的列名一致。")
        # 保存列名到文件，推理时使用
        columns_list = first_columns.tolist()
        columns_json_path = os.path.join(processor_save_dir, 'feature_columns_from_check.json') # Use a distinct name
        try:
            with open(columns_json_path, 'w') as f:
                json.dump(columns_list, f)
            print(f"列名已保存到 {columns_json_path}")
        except Exception as e:
            print(f"警告: 保存列名文件时出错: {e}")

        return True # 返回检查结果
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
        return None, [] # Return None data and empty list

    data_list = []
    print("开始合并 CSV 文件...")
    valid_files_count = 0
    successfully_read_files = []
    try:
        for file in metric_files:
            try:
                if os.path.getsize(file) > 0: # 再次检查，避免空文件导致错误
                    print(f"  读取: {file}")
                    data = pd.read_csv(file)
                    if not data.empty:
                         # 检查是否存在 'commit' 列
                         if 'commit' not in data.columns:
                              print(f"  警告: 文件 {file} 缺少 'commit' 列，已跳过。")
                              continue
                         data_list.append(data)
                         valid_files_count += 1
                         successfully_read_files.append(file)
                    else:
                         print(f"  警告: 文件 {file} 读取后为空，已跳过。")
                else:
                    print(f"  警告: 文件 {file} 为空，已跳过。")

            except pd.errors.EmptyDataError:
                 print(f"  警告: 读取文件 {file} 时遇到 EmptyDataError，已跳过。")
                 continue
            except Exception as e:
                 print(f"  警告: 读取文件 {file} 时出错: {e}，已跳过。")
                 continue

        if not data_list:
             print("错误: 没有成功读取到任何包含 'commit' 列的有效数据。")
             return None, []

        # 确认所有成功读取的文件列名一致 (理论上 check_columns 已经保证)
        if valid_files_count > 1:
            first_cols = data_list[0].columns
            for i, df in enumerate(data_list[1:], 1):
                if not df.columns.equals(first_cols):
                    print(f"错误: 文件 {successfully_read_files[i]} 的列名与第一个文件 {successfully_read_files[0]} 不一致（在合并阶段发现）。")
                    # This case should ideally be caught by check_columns, but added as a safeguard.
                    return None, []


        combined_data = pd.concat(data_list, ignore_index=True)
        print(f"合并完成，从 {valid_files_count} 个有效文件中读取，总共 {len(combined_data)} 条记录。")

    except Exception as e:
        print(f"合并 CSV 文件时出错: {e}")
        traceback.print_exc()
        return None, []

    # 读取JSON文件中的inducing_commit_hash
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

    # 添加"Runtime"列
    if 'commit' not in combined_data.columns:
        # This check might be redundant given the earlier check per file, but safe.
        print("错误: 合并后的数据中缺少 'commit' 列，无法添加 'Runtime' 标签。")
        return None, []

    # 确保 'commit' 列是字符串类型，以防万一
    combined_data['commit'] = combined_data['commit'].astype(str)
    inducing_commits_str = set(map(str, inducing_commits)) # 确保集合中也是字符串

    combined_data['Runtime'] = combined_data['commit'].apply(lambda x: 1 if x in inducing_commits_str else 0)
    runtime_counts = combined_data['Runtime'].value_counts()
    print(f"'Runtime' 列已添加。 正样本 (1): {runtime_counts.get(1, 0)}, 负样本 (0): {runtime_counts.get(0, 0)}")

    # 检查数据类型，尝试将非数值列（除了 commit, parent_commit）转换为数值
    print("检查并转换数据类型...")
    non_metrics_for_dtype = ['commit', 'parent_commit', 'Runtime']
    feature_columns_list = [] # 保存实际的特征列名
    potential_feature_cols = [col for col in combined_data.columns if col not in non_metrics_for_dtype]

    if not potential_feature_cols:
         print("错误: 数据中除了标识列和目标列外，没有其他列可作为特征。")
         return None, []

    print(f"潜在特征列: {potential_feature_cols}")
    for col in potential_feature_cols:
        # 尝试转换为数值类型，无法转换的将变为 NaN
        original_dtype = combined_data[col].dtype
        original_nan_count = combined_data[col].isnull().sum()

        # Check if column is already numeric before attempting conversion
        if pd.api.types.is_numeric_dtype(original_dtype):
             print(f"  信息: 列 '{col}' 已是数值类型 ({original_dtype})。")
             if original_nan_count > 0:
                  print(f"    它包含 {original_nan_count} 个 NaN 值。将在后续步骤中处理。")
             feature_columns_list.append(col)
             continue # Skip conversion if already numeric

        # Attempt conversion for non-numeric columns
        combined_data[col] = pd.to_numeric(combined_data[col], errors='coerce')
        new_nan_count = combined_data[col].isnull().sum()

        if combined_data[col].dtype in [np.int64, np.float64]:
            print(f"  信息: 列 '{col}' (原类型 {original_dtype}) 已成功转换为数值类型 ({combined_data[col].dtype})。")
            if new_nan_count > original_nan_count:
                 print(f"    转换引入了 {new_nan_count - original_nan_count} 个 NaN 值。将在后续步骤中处理。")
            elif new_nan_count > 0:
                 print(f"    它包含 {new_nan_count} 个 NaN 值。将在后续步骤中处理。")
            feature_columns_list.append(col)
        else:
            print(f"  警告: 列 '{col}' (原类型 {original_dtype}) 无法完全转换为数值类型，将被忽略作为特征。")


    if not feature_columns_list:
         print("错误: 没有列能成功转换为数值类型并用作特征。")
         return None, []

    print(f"\n数据类型检查和转换完成。识别出的最终特征列 ({len(feature_columns_list)}): {feature_columns_list}")

    # 保存最终的特征列列表，供推理使用
    final_feature_list_path = os.path.join(processor_save_dir, 'feature_columns.json') # Final list path
    try:
        with open(final_feature_list_path, 'w') as f:
            json.dump(feature_columns_list, f)
        print(f"最终特征列列表已保存到 {final_feature_list_path}")
    except Exception as e:
            print(f"警告: 保存最终特征列列表文件时出错: {e}")

    # 返回包含所有原始列（包括非特征列）的数据框和最终确定的特征列名列表
    return combined_data, feature_columns_list


# --- Training, Evaluation (Multi-Threshold), and Saving Function ---
def train_evaluate_save_single_model(data, feature_cols, algorithms, algo_param_dist, test_size=0.1, random_state=42):
    """
    对数据进行一次划分，训练、评估(多阈值)并保存每个算法的模型及预处理器。
    Args:
        data (pd.DataFrame): 包含特征和 'Runtime' 目标列的完整数据集。
        feature_cols (list): 要使用的特征列名列表。
        algorithms (dict): 包含算法名称和类的字典。
        algo_param_dist (dict): 包含算法参数的字典。
        test_size (float): 划分给测试集的数据比例。如果为 0，则在全部数据上训练。
        random_state (int): 随机种子。
    Returns:
        dict: 每个算法的评估结果 (如果在测试集上评估，包含多阈值信息)。
    """
    if data is None or data.empty:
        print("错误: 输入数据为空，无法进行训练。")
        return {}
    if not feature_cols:
         print("错误: 未提供特征列，无法进行训练。")
         return {}

    # --- 数据划分 ---
    if test_size > 0 and test_size < 1:
        print(f"将数据划分为 {1-test_size:.0%} 训练集和 {test_size:.0%} 测试集...")
        try:
            # Ensure 'Runtime' exists before stratifying
            if 'Runtime' not in data.columns:
                 print("错误: 数据中缺少 'Runtime' 列，无法进行划分。")
                 return {}
            y = data['Runtime']
             # Ensure we have enough samples in the smallest class for stratification
            min_class_count = y.value_counts().min()
            if min_class_count < 2 and test_size > 0:
                 print(f"警告: 最小类别只有 {min_class_count} 个样本，无法进行分层抽样。将使用非分层抽样。")
                 stratify_param = None
            else:
                 stratify_param = y

            X = data[feature_cols]
            X_train_df, X_test_df, Y_train, Y_test = train_test_split(
                X, y,
                test_size=test_size,
                random_state=random_state,
                stratify=stratify_param # Use determined stratify parameter
            )
            print(f"训练集大小: {X_train_df.shape}, 测试集大小: {X_test_df.shape}")
            print(f"训练集标签分布:\n{Y_train.value_counts(normalize=True)}")
            print(f"测试集标签分布:\n{Y_test.value_counts(normalize=True)}")
            train_on_full_data = False
        except Exception as e:
             print(f"数据划分时出错: {e}. 将尝试在全部数据上训练。")
             traceback.print_exc()
             X_train_df = data[feature_cols]
             Y_train = data['Runtime']
             X_test_df, Y_test = None, None
             train_on_full_data = True
             test_size = 0 # 标记没有测试集
    elif test_size == 0:
         print("将在所有数据上训练模型 (test_size=0)。注意：无法在脚本内评估模型性能。")
         X_train_df = data[feature_cols]
         Y_train = data['Runtime']
         X_test_df, Y_test = None, None
         train_on_full_data = True
    else:
         print(f"错误: test_size 参数无效 ({test_size})。应在 [0, 1) 范围内。")
         return {}


    # --- 预处理器的拟合与保存 ---
    print("\n--- 拟合预处理器 (Imputer 和 Scaler) ---")
    # 1. Imputer
    print("处理缺失值 (使用均值)...")
    imputer = SimpleImputer(strategy='mean')
    try:
        # Check for NaNs before fitting
        if X_train_df.isnull().values.any():
             print("  训练数据中检测到 NaN 值，将进行填充。")
             X_train_imputed = imputer.fit_transform(X_train_df) # 在训练集上拟合
             print("  Imputer 拟合和转换完成。")
        else:
             print("  训练数据中无 NaN 值，Imputer 已初始化但未进行填充 (fit仍会计算均值)。")
             imputer.fit(X_train_df) # Still fit to learn means for potential future NaNs
             X_train_imputed = X_train_df.values # Use original values (as numpy array)

        # 保存 Imputer
        imputer_path = os.path.join(processor_save_dir, 'imputer.pkl')
        with open(imputer_path, 'wb') as f:
            pickle.dump(imputer, f)
        print(f"Imputer 已保存到: {imputer_path}")
    except Exception as e:
        print(f"错误: 拟合或保存 Imputer 时出错: {e}")
        traceback.print_exc()
        return {} # 预处理失败，无法继续

    # 2. Scaler
    print("数据缩放 (MinMaxScaler)...")
    scaler = MinMaxScaler()
    try:
        X_train_scaled = scaler.fit_transform(X_train_imputed) # 在已填充的训练集上拟合
        print("Scaler 拟合和转换完成。")
        # 保存 Scaler
        scaler_path = os.path.join(processor_save_dir, 'scaler.pkl')
        with open(scaler_path, 'wb') as f:
            pickle.dump(scaler, f)
        print(f"Scaler 已保存到: {scaler_path}")
    except Exception as e:
        print(f"错误: 拟合或保存 Scaler 时出错: {e}")
        traceback.print_exc()
        return {} # 预处理失败，无法继续

    # --- 重采样 (仅在训练数据上) ---
    print("\n--- 数据重采样 (SMOTETomek) ---")
    X_train_resampled, Y_train_resampled = X_train_scaled, Y_train # 默认值
    pos_count_before_resample = np.sum(Y_train == 1)
    # SMOTE's k_neighbors default is 5. It needs at least k_neighbors + 1 samples in the minority class.
    required_minority_samples = 6 # For default k_neighbors=5
    if pos_count_before_resample < required_minority_samples:
        print(f"警告: 原始训练集中少数类样本过少 ({pos_count_before_resample})，需要至少 {required_minority_samples} 个才能使用默认 SMOTETomek。跳过重采样。")
    else:
        try:
            # Default k_neighbors=5 should be fine here since we passed the check
            smote_tomek = SMOTETomek(random_state=random_state)
            X_train_resampled, Y_train_resampled = smote_tomek.fit_resample(X_train_scaled, Y_train)
            print(f"重采样完成。原始形状: {X_train_scaled.shape}, 重采样后形状: {X_train_resampled.shape}")
            print(f"重采样后标签分布: 0s={np.sum(Y_train_resampled == 0)}, 1s={np.sum(Y_train_resampled == 1)}")
        except ValueError as ve:
             # This might happen if k_neighbors is explicitly set higher or due to edge cases
            print(f"SMOTETomek 错误: {ve}. 可能少数类样本数相对于k_neighbors不足。跳过重采样。")
        except Exception as e:
            print(f"重采样时发生未知错误: {e}. 跳过重采样。")
            traceback.print_exc()

    # --- 训练、评估 (多阈值) 和保存模型 ---
    results = {}
    print("\n--- 训练、评估 (多阈值) 和保存各个模型 ---")
    for algorithm_name, algorithm in algorithms.items():
        print(f"\n----- 处理模型: {algorithm_name} -----")
        try:
            # --- 构建模型 ---
            print("构建模型...")
            current_params = algo_param_dist.get(algorithm_name, {}).copy()
            if algorithm_name == 'XGBoost': # 动态计算 scale_pos_weight
                neg_count = np.sum(Y_train == 0)
                pos_count = pos_count_before_resample # Use count *before* resampling
                if pos_count > 0:
                    calculated_scale_pos_weight = neg_count / pos_count
                    if 'scale_pos_weight' not in current_params: # 仅当用户未指定时使用计算值
                        current_params['scale_pos_weight'] = calculated_scale_pos_weight
                        print(f"  为 XGBoost 动态计算并设置 scale_pos_weight: {calculated_scale_pos_weight:.2f}")
                    else:
                        print(f"  使用 algo_param_dist 中为 XGBoost 指定的 scale_pos_weight: {current_params['scale_pos_weight']}")
                else:
                     print("  警告: 原始训练集中无正样本，无法计算 scale_pos_weight。")
                     current_params.pop('scale_pos_weight', None)

            clf = algorithm(**current_params)

            # --- 训练模型 ---
            print(f"训练模型 {algorithm_name}...")
            clf.fit(X_train_resampled, Y_train_resampled)
            print("训练完成。")

            # --- 保存模型 ---
            model_filename = os.path.join(model_save_dir, f"{algorithm_name}_final.pkl")
            try:
                with open(model_filename, 'wb') as f_out:
                    pickle.dump(clf, f_out)
                print(f"模型已保存到: {model_filename}")
            except Exception as e:
                print(f"错误: 保存模型 {model_filename} 失败: {e}")
                # Even if saving fails, proceed to evaluation if possible, but log the error.
                results[algorithm_name] = {'error': f'Model saving failed: {e}'}
                # Don't continue here, allow evaluation if possible

            # --- 评估模型 (如果存在测试集) ---
            algo_results = results.get(algorithm_name, {}) # Get existing dict if saving failed

            if not train_on_full_data and X_test_df is not None and Y_test is not None:
                print("在测试集上评估模型 (多阈值)...")
                # algo_results = {} # Re-initialize or update existing from save error
                try:
                    # >> 预处理测试数据 <<
                    # Use the *fitted* imputer and scaler
                    if X_test_df.isnull().values.any():
                         print("  测试数据中检测到 NaN 值，将使用已拟合的 Imputer 进行填充。")
                         X_test_imputed = imputer.transform(X_test_df)
                    else:
                         print("  测试数据中无 NaN 值。")
                         X_test_imputed = X_test_df.values # Use original values (as numpy array)

                    X_test_scaled = scaler.transform(X_test_imputed)
                    print("  测试数据预处理完成。")

                    # >> 获取预测概率 <<
                    prob_pos = None
                    print("  尝试获取预测概率...")
                    if hasattr(clf, "predict_proba"):
                        try:
                            prob_pos = clf.predict_proba(X_test_scaled)[:, 1]
                            print("    成功获取 predict_proba。")
                        except Exception as proba_e:
                            print(f"  警告: 获取 predict_proba 时出错: {proba_e}。将尝试其他方法。")
                    # Fallback to decision_function if predict_proba failed or doesn't exist
                    if prob_pos is None and hasattr(clf, "decision_function"):
                         try:
                            decision = clf.decision_function(X_test_scaled)
                            if decision.ndim == 1:
                                # 归一化 decision function 到近似 [0, 1] 范围 - 允许使用阈值
                                # 注意: 这只是一个近似，行为可能不如真实概率
                                decision_min = decision.min()
                                decision_max = decision.max()
                                if decision_max > decision_min:
                                     prob_pos = (decision - decision_min) / (decision_max - decision_min)
                                else: # Handle case where all decision values are the same
                                     prob_pos = np.full_like(decision, 0.5) # Assign a neutral probability
                                print("    成功获取并归一化 decision_function。")
                            else:
                                print("  警告: decision_function 输出不是一维。将使用 predict()。")
                         except Exception as decision_e:
                            print(f"  警告: 获取 decision_function 时出错: {decision_e}。将使用 predict()。")
                    # Final fallback message
                    if prob_pos is None:
                         print("  信息: 无法获取概率或置信分数。将使用 predict() 进行评估。")


                    # --- 评估逻辑 ---
                    if prob_pos is not None:
                        # >> 计算与阈值无关的指标 <<
                        try:
                            roc_auc = roc_auc_score(Y_test, prob_pos)
                            precision_curve, recall_curve, _ = precision_recall_curve(Y_test, prob_pos)
                            pr_auc = auc(recall_curve, precision_curve)
                            algo_results['roc_auc'] = roc_auc
                            algo_results['pr_auc'] = pr_auc
                            print(f"\n  阈值无关指标:")
                            print(f"    ROC AUC: {roc_auc:.4f}")
                            print(f"    PR AUC: {pr_auc:.4f}")
                        except ValueError as auc_ve:
                             # Handle cases like only one class present in Y_test
                             print(f"  警告: 计算 AUC 指标时出错 (可能测试集中只有一个类别): {auc_ve}")
                             algo_results['roc_auc'] = None
                             algo_results['pr_auc'] = None
                        except Exception as auc_e:
                             print(f"  警告: 计算 AUC 指标时发生未知错误: {auc_e}")
                             traceback.print_exc()
                             algo_results['roc_auc'] = None
                             algo_results['pr_auc'] = None

                        # >> 迭代阈值 <<
                        thresholds = np.arange(0.5, 0.91, 0.05).round(2) # 0.5, 0.55, ..., 0.90, round to avoid float issues
                        threshold_eval_results = {}
                        print("\n  按阈值评估:")

                        for threshold in thresholds:
                            threshold_key = f"{threshold:.2f}" # Format for dictionary key "0.50", "0.55" etc.
                            # 使用 >= 使得阈值本身被包含在正类预测中
                            prediction = (prob_pos >= threshold).astype(int)

                            # 计算当前阈值的指标
                            accuracy = accuracy_score(Y_test, prediction)
                            # 明确指定 pos_label=1 (正类)
                            f1 = f1_score(Y_test, prediction, pos_label=1, zero_division=0)
                            precision = precision_score(Y_test, prediction, pos_label=1, zero_division=0)
                            recall = recall_score(Y_test, prediction, pos_label=1, zero_division=0)
                            conf_matrix = confusion_matrix(Y_test, prediction)

                            # 安全地解包混淆矩阵
                            if conf_matrix.shape == (2, 2):
                                tn, fp, fn, tp = conf_matrix.ravel()
                            else: # Handle cases where predictions are all 0 or all 1
                                # Check unique values in Y_test and prediction to determine TN/FP/FN/TP
                                unique_preds = np.unique(prediction)
                                unique_true = Y_test.unique()
                                tn, fp, fn, tp = 0, 0, 0, 0
                                if len(unique_preds) == 1: # All predictions are the same
                                    if unique_preds[0] == 0: # All predicted 0
                                        tn = np.sum((Y_test == 0))
                                        fn = np.sum((Y_test == 1))
                                    else: # All predicted 1
                                        fp = np.sum((Y_test == 0))
                                        tp = np.sum((Y_test == 1))
                                # This assumes Y_test has both classes. If Y_test also has only one class,
                                # the standard metrics functions might handle it or raise errors (caught below).

                            specificity = tn / (tn + fp) if (tn + fp) > 0 else 0

                            metrics_at_threshold = {
                                'accuracy': accuracy,
                                'f1_score (class 1)': f1,
                                'precision (class 1)': precision,
                                'recall (class 1)': recall,
                                'specificity (class 0)': specificity,
                                'confusion_matrix': conf_matrix.tolist(), # 转为列表方便查看/序列化
                                'TP': int(tp), 'FP': int(fp), 'FN': int(fn), 'TN': int(tn) # 确保是标准 int 类型
                            }
                            threshold_eval_results[threshold_key] = metrics_at_threshold

                            # 打印当前阈值的结果
                            print(f"    阈值={threshold_key}: "
                                  f"Acc={accuracy:.4f}, F1={f1:.4f}, Rec={recall:.4f}, Prec={precision:.4f}, Spec={specificity:.4f} "
                                  f"(TP:{tp}, FP:{fp}, FN:{fn}, TN:{tn})")

                        algo_results['evaluation_by_threshold'] = threshold_eval_results

                    else:
                        # >> 处理只有 clf.predict() 的情况 <<
                        print("\n  使用模型的默认 predict() 方法进行评估 (单一结果)。")
                        try:
                            prediction = clf.predict(X_test_scaled)
                            # 基于默认预测计算指标
                            accuracy = accuracy_score(Y_test, prediction)
                            f1 = f1_score(Y_test, prediction, pos_label=1, zero_division=0)
                            precision = precision_score(Y_test, prediction, pos_label=1, zero_division=0)
                            recall = recall_score(Y_test, prediction, pos_label=1, zero_division=0)
                            conf_matrix = confusion_matrix(Y_test, prediction)
                            # 安全解包
                            if conf_matrix.shape == (2, 2): tn, fp, fn, tp = conf_matrix.ravel()
                            else: tn, fp, fn, tp = 0,0,0,0 # Simplified handling for this case
                            specificity = tn / (tn + fp) if (tn + fp) > 0 else 0

                            default_metrics = {
                                'accuracy': accuracy,
                                'f1_score (class 1)': f1,
                                'precision (class 1)': precision,
                                'recall (class 1)': recall,
                                'specificity (class 0)': specificity,
                                'confusion_matrix': conf_matrix.tolist(),
                                'TP': int(tp), 'FP': int(fp), 'FN': int(fn), 'TN': int(tn)
                            }
                            algo_results['evaluation_default_predict'] = default_metrics
                            # 打印默认结果
                            print(f"    默认 Predict 结果: "
                                  f"Acc={accuracy:.4f}, F1={f1:.4f}, Rec={recall:.4f}, Prec={precision:.4f}, Spec={specificity:.4f} "
                                  f"(TP:{tp}, FP:{fp}, FN:{fn}, TN:{tn})")
                            # AUCs 无法计算
                            algo_results['roc_auc'] = None
                            algo_results['pr_auc'] = None
                        except Exception as predict_eval_e:
                             print(f"  错误: 使用 predict() 进行评估时失败: {predict_eval_e}")
                             traceback.print_exc()
                             algo_results['evaluation_default_predict'] = {'error': str(predict_eval_e)}


                    # 存储该算法的所有评估结果
                    results[algorithm_name] = algo_results

                except Exception as eval_e:
                    print(f"错误: 在评估 {algorithm_name} 期间发生意外错误: {eval_e}")
                    traceback.print_exc()
                    # Store error in results even if partial results were calculated before error
                    if algorithm_name not in results: results[algorithm_name] = {}
                    results[algorithm_name]['error'] = f'Evaluation failed critically: {eval_e}'
            else:
                print("跳过评估，因为 test_size=0 或测试数据准备失败。")
                # Ensure there's an entry in results even if not evaluated
                if algorithm_name not in results: results[algorithm_name] = {}
                results[algorithm_name]['status'] = 'Trained, not evaluated'

        except Exception as train_e:
            print(f"严重错误: 处理模型 {algorithm_name} 时失败 (训练或设置阶段): {train_e}")
            traceback.print_exc()
            # Ensure there's an entry in results for this failed algorithm
            results[algorithm_name] = {'error': f'Training or setup failed: {train_e}'}

    return results # 返回包含所有算法结果的字典


# --- 主函数 ---
def main():
    print("--- 开始执行单次训练、评估 (多阈值) 和保存流程 ---")
    run_timestamp = pd.Timestamp.now().strftime('%Y%m%d_%H%M%S') # Add timestamp for potential unique runs/logs if needed

    # 1. 检查列名 (会顺便保存列名)
    print("\n--- 步骤 1: 检查 CSV 文件列名一致性 ---")
    if not check_columns(data_dir):
        print("列名检查失败或文件存在问题，脚本终止。")
        return # 使用 return 退出 main 函数

    # 2. 合并数据
    print("\n--- 步骤 2: 合并数据并添加 Runtime 标签 ---")
    combined_data, feature_columns = merge_and_add_runtime(data_dir, json_file)

    if combined_data is None or combined_data.empty or not feature_columns:
        print("数据合并、标签添加或特征列识别失败，脚本终止。")
        return
    print(f"\n--- 合并后的数据信息 ---")
    print(f"数据形状: {combined_data.shape}")
    print(f"使用的特征列 ({len(feature_columns)}): {feature_columns}")
    runtime_dist = combined_data['Runtime'].value_counts()
    print(f"Runtime 标签分布: 0={runtime_dist.get(0,0)}, 1={runtime_dist.get(1,0)}")


    # 3. 定义算法和参数 (根据需要调整)
    print("\n--- 步骤 3: 定义模型和参数 ---")
    algorithms = {
        'CNB': ComplementNB,
        'LR': LogisticRegression,
        'DT': DecisionTreeClassifier,
        'MLP': MLPClassifier,
        'SVM': LinearSVC,
        'XGBoost': XGBClassifier,
        'RF': RandomForestClassifier,
        'LGBM': LGBMClassifier
    }
    # 参数可以根据之前的实验或默认值进行调整
    # 注意: random_state=42 用于可复现性
    algo_param_dist = {
        'CNB': {'alpha': 0.001},
        'LR': {'max_iter': 1000, 'class_weight': 'balanced', 'solver': 'liblinear', 'random_state': 42},
        'DT': {'criterion': 'entropy', 'max_features': 0.3, 'max_depth': 8, # Slightly deeper DT
               'min_samples_leaf': 5, 'min_samples_split': 10,
               'random_state': 42, 'class_weight': 'balanced'},
        'MLP': {'max_iter': 500, 'hidden_layer_sizes': (64, 32), # Standard MLP size
                'activation': 'relu', 'solver': 'adam', 'alpha': 0.0001, # Common defaults
                'batch_size':'auto', 'learning_rate': 'adaptive', 'learning_rate_init': 0.001,
                'shuffle': True, 'random_state': 42, 'early_stopping': True, 'n_iter_no_change': 10, # Default early stopping
                'validation_fraction': 0.1},
        'SVM': {'max_iter': 5000, 'class_weight': 'balanced', 'random_state': 42,
                'dual': False, # Recommended when n_samples > n_features
                'C': 1.0}, # Default C
        'XGBoost': {'objective': 'binary:logistic', 'n_estimators': 150, 'max_depth': 7,
                    'learning_rate': 0.05, # Renamed from eta
                    'min_child_weight': 3, #'max_delta_step': 1, # Often not needed
                    'gamma': 0.1, # Added gamma for regularization
                    'colsample_bytree': 0.7, 'subsample': 0.7,
                    'verbosity': 0,'random_state': 42,
                    'eval_metric':'logloss', # Common metric
                    # 'scale_pos_weight' will be added dynamically if not present
                   },
        'RF': {'n_estimators': 150, 'max_depth': 12, 'min_samples_leaf': 3, 'min_samples_split': 8, # Slightly deeper RF
               'random_state': 42,'class_weight': 'balanced', 'n_jobs': -1, # Use all CPU cores
               'max_features': 'sqrt'}, # Common practice for RF
        'LGBM': {'n_estimators': 150, 'max_depth': 7, 'learning_rate': 0.05, 'min_child_samples': 20,
                 'num_leaves': 31, # Default for max_depth=7 is often around 2^7, but 31 is common default
                 'random_state': 42, 'class_weight': 'balanced', 'n_jobs': -1,
                 'reg_alpha': 0.1, 'reg_lambda': 0.1, # L1/L2 regularization
                 'colsample_bytree': 0.8, 'subsample': 0.8} # Feature/data fraction per tree
    }
    print("模型和参数已定义。")


    # 4. 执行单次训练、评估 (多阈值) 和保存
    # test_size=0.1 表示用 90% 训练，10% 测试评估。
    # 如果要用全部数据训练最终模型，设为 test_size=0 (无法评估)
    current_test_size = 0.1 # <--- 在这里控制训练/测试划分比例 [0, 1)
    print(f"\n--- 步骤 4: 开始训练、评估 (Test Size={current_test_size:.0%}) 和模型保存 ---")
    evaluation_results = train_evaluate_save_single_model(
        combined_data,
        feature_columns,
        algorithms,
        algo_param_dist,
        test_size=current_test_size,
        random_state=42
    )

    # 5. 输出评估结果 (如果进行了评估)
    print("\n--- 步骤 5: 输出评估结果 ---")
    if current_test_size == 0:
         print("模型在所有数据上训练，未进行评估。")
    elif evaluation_results:
        print(f"\n--- 详细评估结果 (在 {current_test_size:.0%} 的测试集上) ---")
        for algorithm_name, metrics in evaluation_results.items():
            print(f"\n========== {algorithm_name} ==========")
            if 'error' in metrics:
                print(f"  错误: {metrics['error']}")
                continue # Skip to next algorithm if there was a critical error

            if 'status' in metrics and metrics['status'] == 'Trained, not evaluated':
                 print(f"  状态: {metrics['status']}") # Should not happen if test_size > 0
                 continue

            # Print threshold-independent metrics
            roc_auc_val = metrics.get('roc_auc')
            pr_auc_val = metrics.get('pr_auc')
            print(f"  阈值无关指标:")
            print(f"    ROC AUC: {roc_auc_val:.4f}" if roc_auc_val is not None else "    ROC AUC: N/A")
            print(f"    PR AUC: {pr_auc_val:.4f}" if pr_auc_val is not None else "    PR AUC: N/A")


            # Print results by threshold (if available)
            if 'evaluation_by_threshold' in metrics:
                print("\n  按阈值评估详情:")
                threshold_data = metrics['evaluation_by_threshold']
                # Optional: Find and highlight best threshold based on a metric (e.g., F1)
                best_f1 = -1
                best_threshold = None
                for threshold_str, thresh_metrics in threshold_data.items():
                     current_f1 = thresh_metrics.get('f1_score (class 1)', -1)
                     if current_f1 > best_f1:
                          best_f1 = current_f1
                          best_threshold = threshold_str

                for threshold_str, thresh_metrics in threshold_data.items():
                    is_best = "*" if threshold_str == best_threshold else "" # Mark the best F1
                    tm = thresh_metrics # Shorter alias
                    print(f"    {is_best}阈值={threshold_str}: "
                          f"Acc={tm.get('accuracy', -1):.4f}, "
                          f"F1={tm.get('f1_score (class 1)', -1):.4f}, "
                          f"Rec={tm.get('recall (class 1)', -1):.4f}, "
                          f"Prec={tm.get('precision (class 1)', -1):.4f}, "
                          f"Spec={tm.get('specificity (class 0)', -1):.4f} "
                          f"(TP:{tm.get('TP', -1)}, FP:{tm.get('FP', -1)}, FN:{tm.get('FN', -1)}, TN:{tm.get('TN', -1)})")
                if best_threshold:
                     print(f"    * 基于最高 F1 分数 ({best_f1:.4f}) 的最佳阈值: {best_threshold}")


            # Print default predict results (if available)
            elif 'evaluation_default_predict' in metrics:
                 print("\n  使用默认 predict() 的评估结果:")
                 def_metrics = metrics['evaluation_default_predict']
                 if 'error' in def_metrics:
                      print(f"    错误: {def_metrics['error']}")
                 else:
                      dm = def_metrics # Shorter alias
                      print(f"    默认 Predict: "
                            f"Acc={dm.get('accuracy', -1):.4f}, "
                            f"F1={dm.get('f1_score (class 1)', -1):.4f}, "
                            f"Rec={dm.get('recall (class 1)', -1):.4f}, "
                            f"Prec={dm.get('precision (class 1)', -1):.4f}, "
                            f"Spec={dm.get('specificity (class 0)', -1):.4f} "
                            f"(TP:{dm.get('TP', -1)}, FP:{dm.get('FP', -1)}, FN:{dm.get('FN', -1)}, TN:{dm.get('TN', -1)})")
            else:
                 # This case indicates an issue if evaluation was expected but no results found
                 print("  警告: 未找到评估结果 ('evaluation_by_threshold' 或 'evaluation_default_predict')。")

    else:
        # This case should only be hit if evaluation_results itself is empty, implying a major failure earlier.
        print("错误: 未生成任何评估结果。请检查之前的日志。")

    print(f"\n--- 脚本执行完毕 ({pd.Timestamp.now().strftime('%Y-%m-%d %H:%M:%S')}) ---")


if __name__ == "__main__":
    main()