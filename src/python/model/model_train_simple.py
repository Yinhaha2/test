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

from src.python.model.Constant import (
    data_dir, 
    json_file,
    model_save_dir,
    processor_save_dir
)


# --- 创建输出目录 ---
os.makedirs(model_save_dir, exist_ok=True)
os.makedirs(processor_save_dir, exist_ok=True)


# --- (get_metric_files, check_columns, merge_and_add_runtime 函数保持不变) ---
# ... (此处省略之前的 get_metric_files, check_columns, merge_and_add_runtime 代码) ...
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
             if os.path.getsize(file) == 0:
                  print(f"警告: 文件 {file} 为空，将跳过列名检查。")
                  # 可以选择移除空文件或在此处处理
        # 过滤掉空文件再检查
        valid_files = [f for f in metric_files if os.path.getsize(f) > 0]
        if not valid_files:
             print("所有文件都为空或未找到有效文件。")
             return False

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
        try:
            with open(os.path.join(processor_save_dir, 'feature_columns.json'), 'w') as f:
                json.dump(columns_list, f)
            print(f"列名已保存到 {os.path.join(processor_save_dir, 'feature_columns.json')}")
        except Exception as e:
            print(f"警告: 保存列名文件时出错: {e}")

        return True # 返回检查结果
    except pd.errors.EmptyDataError:
         print(f"错误: 第一个有效文件 {valid_files[0]} 为空或无法读取。")
         return False
    except Exception as e:
        print(f"检查列名时发生未知错误: {e}")
        return False


# 合并所有指标文件并添加 "Runtime" 列
def merge_and_add_runtime(data_dir, json_file):
    metric_files = get_metric_files(data_dir)
    if not metric_files:
        print("没有指标文件可以合并。")
        return None

    data_list = []
    print("开始合并 CSV 文件...")
    valid_files_count = 0
    try:
        for file in metric_files:
            try:
                if os.path.getsize(file) > 0: # 再次检查，避免空文件导致错误
                    print(f"  读取: {file}")
                    data = pd.read_csv(file)
                    if not data.empty:
                         data_list.append(data)
                         valid_files_count += 1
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
             print("错误: 没有成功读取到任何有效数据。")
             return None

        combined_data = pd.concat(data_list, ignore_index=True)
        print(f"合并完成，从 {valid_files_count} 个有效文件中读取，总共 {len(combined_data)} 条记录。")

    except Exception as e:
        print(f"合并 CSV 文件时出错: {e}")
        return None

    # 读取JSON文件中的inducing_commit_hash
    print(f"读取 JSON 文件: {json_file}")
    try:
        with open(json_file, 'r') as f:
            data_json = json.load(f)
        inducing_commits = set(item['inducing_commit_hash'] for item in data_json if 'inducing_commit_hash' in item)
        print(f"从 JSON 文件中找到 {len(inducing_commits)} 个 inducing commits。")
    except FileNotFoundError:
        print(f"错误: JSON 文件 {json_file} 未找到。")
        return None
    except Exception as e:
        print(f"读取或解析 JSON 文件时出错: {e}")
        return None

    # 添加"Runtime"列
    if 'commit' not in combined_data.columns:
        print("错误: 合并后的数据中缺少 'commit' 列，无法添加 'Runtime' 标签。")
        return None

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
    for col in combined_data.columns:
        if col not in non_metrics_for_dtype:
            # 尝试转换为数值类型，无法转换的将变为 NaN
            original_nan_count = combined_data[col].isnull().sum()
            combined_data[col] = pd.to_numeric(combined_data[col], errors='coerce')
            new_nan_count = combined_data[col].isnull().sum()
            if new_nan_count > original_nan_count:
                 print(f"  警告: 列 '{col}' 在转换为数值类型后引入了 {new_nan_count - original_nan_count} 个 NaN 值。将在后续步骤中处理。")
            elif combined_data[col].isnull().any():
                 print(f"  信息: 列 '{col}' 原本包含或转换后包含 NaN 值。将在后续步骤中处理。")
            # 只有成功转换为数值类型的列才作为特征
            if combined_data[col].dtype in [np.number, np.int64, np.float64]:
                 feature_columns_list.append(col)


    print(f"数据类型检查和转换完成。识别出的特征列 ({len(feature_columns_list)}): {feature_columns_list}")

    # 保存特征列列表，供推理使用
    try:
        with open(os.path.join(processor_save_dir, 'feature_columns.json'), 'w') as f:
            json.dump(feature_columns_list, f)
        print(f"特征列列表已保存到 {os.path.join(processor_save_dir, 'feature_columns.json')}")
    except Exception as e:
            print(f"警告: 保存特征列列表文件时出错: {e}")

    return combined_data, feature_columns_list # 返回数据和特征列列表


# --- 修改后的训练和评估函数 (单次运行) ---
def train_evaluate_save_single_model(data, feature_cols, algorithms, algo_param_dist, test_size=0.1, random_state=42):
    """
    对数据进行一次划分，训练、评估并保存每个算法的模型及预处理器。
    Args:
        data (pd.DataFrame): 包含特征和 'Runtime' 目标列的完整数据集。
        feature_cols (list): 要使用的特征列名列表。
        algorithms (dict): 包含算法名称和类的字典。
        algo_param_dist (dict): 包含算法参数的字典。
        test_size (float): 划分给测试集的数据比例。如果为 0，则在全部数据上训练。
        random_state (int): 随机种子。
    Returns:
        dict: 每个算法的评估结果 (如果在测试集上评估)。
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
            X = data[feature_cols]
            y = data['Runtime']
            X_train_df, X_test_df, Y_train, Y_test = train_test_split(X, y, test_size=test_size, random_state=random_state, stratify=y) # stratify 保证类别比例
            print(f"训练集大小: {X_train_df.shape}, 测试集大小: {X_test_df.shape}")
            print(f"训练集标签分布:\n{Y_train.value_counts(normalize=True)}")
            print(f"测试集标签分布:\n{Y_test.value_counts(normalize=True)}")
            train_on_full_data = False
        except Exception as e:
             print(f"数据划分时出错: {e}. 将尝试在全部数据上训练。")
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
        X_train_imputed = imputer.fit_transform(X_train_df) # 在训练集上拟合
        print("Imputer 拟合完成。")
        # 保存 Imputer
        imputer_path = os.path.join(processor_save_dir, 'imputer.pkl')
        with open(imputer_path, 'wb') as f:
            pickle.dump(imputer, f)
        print(f"Imputer 已保存到: {imputer_path}")
    except Exception as e:
        print(f"错误: 拟合或保存 Imputer 时出错: {e}")
        return {} # 预处理失败，无法继续

    # 2. Scaler
    print("数据缩放 (MinMaxScaler)...")
    scaler = MinMaxScaler()
    try:
        X_train_scaled = scaler.fit_transform(X_train_imputed) # 在已填充的训练集上拟合
        print("Scaler 拟合完成。")
        # 保存 Scaler
        scaler_path = os.path.join(processor_save_dir, 'scaler.pkl')
        with open(scaler_path, 'wb') as f:
            pickle.dump(scaler, f)
        print(f"Scaler 已保存到: {scaler_path}")
    except Exception as e:
        print(f"错误: 拟合或保存 Scaler 时出错: {e}")
        return {} # 预处理失败，无法继续

    # --- 重采样 (仅在训练数据上) ---
    print("\n--- 数据重采样 (SMOTETomek) ---")
    X_train_resampled, Y_train_resampled = X_train_scaled, Y_train # 默认值
    pos_count_before_resample = np.sum(Y_train == 1)
    if pos_count_before_resample < 2:
        print(f"警告: 原始训练集中少数类样本过少 ({pos_count_before_resample})，无法进行 SMOTETomek。跳过重采样。")
    else:
        try:
            n_minority = int(pos_count_before_resample)
            k_neighbors = min(5, n_minority - 1) if n_minority > 1 else 1 # 确保 k <= 少数样本数 - 1

            smote_tomek = SMOTETomek(random_state=random_state, smote=SMOTE(random_state=random_state, k_neighbors=k_neighbors))
            X_train_resampled, Y_train_resampled = smote_tomek.fit_resample(X_train_scaled, Y_train)
            print(f"重采样完成。原始形状: {X_train_scaled.shape}, 重采样后形状: {X_train_resampled.shape}")
            print(f"重采样后标签分布: 0s={np.sum(Y_train_resampled == 0)}, 1s={np.sum(Y_train_resampled == 1)}")
        except ValueError as ve:
            print(f"SMOTETomek 错误: {ve}. 可能少数类样本数仍不足 ({pos_count_before_resample})。跳过重采样。")
        except Exception as e:
            print(f"重采样时发生未知错误: {e}. 跳过重采样。")

    # --- 训练、评估 (如果可能) 和保存模型 ---
    results = {}
    print("\n--- 训练、评估和保存各个模型 ---")
    for algorithm_name, algorithm in algorithms.items():
        print(f"\n----- 处理模型: {algorithm_name} -----")
        try:
            # --- 构建模型 ---
            print("构建模型...")
            current_params = algo_param_dist.get(algorithm_name, {}).copy()
            if algorithm_name == 'XGBoost': # 动态计算 scale_pos_weight
                neg_count = np.sum(Y_train == 0)
                pos_count = pos_count_before_resample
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
                # 保存失败不影响评估，但记录下来
                results[algorithm_name] = {'error': f'Model saving failed: {e}'}
                continue # 处理下一个算法

            # --- 评估模型 (如果存在测试集) ---
            if not train_on_full_data and X_test_df is not None and Y_test is not None:
                print("在测试集上评估模型...")
                try:
                    # >> 必须先对测试集应用预处理 <<
                    X_test_imputed = imputer.transform(X_test_df) # 使用已拟合的 imputer
                    X_test_scaled = scaler.transform(X_test_imputed) # 使用已拟合的 scaler

                    # 获取预测概率
                    prob_pos = None
                    if hasattr(clf, "predict_proba"):
                        prob_pos = clf.predict_proba(X_test_scaled)[:, 1]
                    elif hasattr(clf, "decision_function"):
                        decision = clf.decision_function(X_test_scaled)
                        if decision.ndim == 1: # 确保是一维的
                            prob_pos = (decision - decision.min()) / (decision.max() - decision.min() + 1e-8) # 归一化 + 防止除零
                        else: # 例如多分类的 decision function
                             print("  警告: decision_function 输出不是一维，无法直接计算 AUC 或调整阈值。将使用 predict()。")
                    else:
                        print("  警告: 模型没有 predict_proba 或 decision_function。将使用 predict()。")


                    # >> 使用默认阈值 0.5 进行评估 <<
                    #   (强烈建议在实际应用中基于验证集调整阈值)
                    if prob_pos is not None:
                        prediction = (prob_pos > 0.76).astype(int)
                        roc_auc = roc_auc_score(Y_test, prob_pos)
                        precision_curve, recall_curve, _ = precision_recall_curve(Y_test, prob_pos)
                        pr_auc = auc(recall_curve, precision_curve)
                    else:
                        prediction = clf.predict(X_test_scaled)
                        roc_auc = None # 无法计算
                        pr_auc = None  # 无法计算

                    # 计算指标
                    accuracy = accuracy_score(Y_test, prediction)
                    f1 = f1_score(Y_test, prediction, zero_division=0)
                    precision = precision_score(Y_test, prediction, zero_division=0)
                    recall = recall_score(Y_test, prediction, zero_division=0) # 召回率 (对正类)
                    conf_matrix = confusion_matrix(Y_test, prediction)
                    tn, fp, fn, tp = conf_matrix.ravel() if conf_matrix.size == 4 else (0,0,0,0) # 解包混淆矩阵
                    specificity = tn / (tn + fp) if (tn + fp) > 0 else 0 # 特异性 (对负类)

                    report_dict = classification_report(Y_test, prediction, output_dict=True, zero_division=0)

                    results[algorithm_name] = {
                        'accuracy': accuracy,
                        'f1_score (class 1)': f1,
                        'precision (class 1)': precision,
                        'recall (class 1)': recall,
                        'specificity (class 0)': specificity,
                        'roc_auc': roc_auc,
                        'pr_auc': pr_auc,
                        'confusion_matrix': conf_matrix.tolist(), # 转为列表方便查看
                        'classification_report': report_dict
                    }
                    print("评估完成。")
                    print(f"  Accuracy: {accuracy:.4f}")
                    print(f"  ROC AUC: {roc_auc:.4f}" if roc_auc is not None else "  ROC AUC: N/A")
                    print(f"  PR AUC: {pr_auc:.4f}" if pr_auc is not None else "  PR AUC: N/A")
                    print(f"  F1 (Class 1): {f1:.4f}")
                    print(f"  Recall (Class 1): {recall:.4f}")
                    print(f"  Precision (Class 1): {precision:.4f}")
                    print(f"  Specificity (Class 0): {specificity:.4f}")
                    # print(f"  Confusion Matrix:\n{conf_matrix}")


                except Exception as eval_e:
                    print(f"错误: 在评估 {algorithm_name} 时出错: {eval_e}")
                    traceback.print_exc()
                    results[algorithm_name] = {'error': f'Evaluation failed: {eval_e}'}
            else:
                print("跳过评估，因为 test_size=0 或测试数据准备失败。")
                results[algorithm_name] = {'status': 'Trained, not evaluated'}

        except Exception as train_e:
            print(f"严重错误: 处理模型 {algorithm_name} 时失败: {train_e}")
            traceback.print_exc()
            results[algorithm_name] = {'error': f'Training or setup failed: {train_e}'}

    return results


# --- 主函数 ---
def main():
    print("--- 开始执行单次训练、评估和保存流程 ---")

    # 1. 检查列名 (会顺便保存列名)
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
    print(f"使用的特征列 ({len(feature_columns)}): {feature_columns}")
    print(f"Runtime 标签分布:\n{combined_data['Runtime'].value_counts()}")


    # 3. 定义算法和参数 (与之前类似，可按需调整)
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
    algo_param_dist = {
        'CNB': {'alpha': 0.001},
        'LR': {'max_iter': 1000, 'class_weight': 'balanced', 'solver': 'liblinear', 'random_state': 42},
        'DT': {'criterion': 'entropy', 'max_features': 0.3, 'max_depth': 6,
               'min_samples_leaf': 5, 'min_samples_split': 10, # 稍微调整防止过拟合
               'random_state': 42, 'class_weight': 'balanced'},
        'MLP': {'max_iter': 500, 'hidden_layer_sizes': (64, 32),
                'shuffle': True, 'learning_rate': 'adaptive', 'random_state': 42, 'early_stopping': True, 'n_iter_no_change': 15}, # 增加 n_iter_no_change
        'SVM': {'max_iter': 5000, 'class_weight': 'balanced', 'random_state': 42, 'dual': False, 'C': 0.1}, # 调整 C
        'XGBoost': {'objective': 'binary:logistic', 'n_estimators': 150, 'max_depth': 7, # 调整参数
                    'eta': 0.05, 'min_child_weight': 3, #'max_delta_step': 1,
                    'colsample_bytree': 0.7, 'subsample': 0.7,'learning_rate': 0.05,
                    'verbosity': 0,'random_state': 42, 'use_label_encoder': False, 'eval_metric':'logloss'},
        'RF': {'n_estimators': 150, 'max_depth': 10, 'min_samples_leaf': 3, 'min_samples_split': 8, # 调整参数
               'random_state': 42,'class_weight': 'balanced', 'n_jobs': -1},
        'LGBM': {'n_estimators': 150, 'max_depth': 7, 'learning_rate': 0.05, 'min_child_samples': 20, # 调整参数
                 'random_state': 42, 'class_weight': 'balanced', 'n_jobs': -1, 'reg_alpha': 0.1, 'reg_lambda': 0.1} # 增加正则化
    }
    print("模型和参数已定义。")


    # 4. 执行单次训练、评估和保存
    # test_size=0.1 表示用 90% 训练，10% 测试评估。
    # 如果要用全部数据训练最终模型，设为 test_size=0
    evaluation_results = train_evaluate_save_single_model(
        combined_data,
        feature_columns,
        algorithms,
        algo_param_dist,
        test_size=0.1, # <--- 在这里控制训练/测试划分比例
        random_state=42
    )

    # 5. 输出评估结果 (如果进行了评估)
    print("\n--- 步骤 5: 输出评估结果 ---")
    if evaluation_results:
        for algorithm_name, metrics in evaluation_results.items():
            print(f"\n----- {algorithm_name} (评估结果) -----")
            if 'error' in metrics:
                print(f"  错误: {metrics['error']}")
            elif 'status' in metrics:
                 print(f"  状态: {metrics['status']}")
            else:
                # 打印关键指标
                print(f"  Accuracy: {metrics.get('accuracy', 'N/A'):.4f}")
                roc_auc_val = metrics.get('roc_auc')
                print(f"  ROC AUC: {roc_auc_val:.4f}" if roc_auc_val is not None else "  ROC AUC: N/A")
                pr_auc_val = metrics.get('pr_auc')
                print(f"  PR AUC: {pr_auc_val:.4f}" if pr_auc_val is not None else "  PR AUC: N/A")
                print(f"  F1 (Class 1): {metrics.get('f1_score (class 1)', 'N/A'):.4f}")
                print(f"  Recall (Class 1): {metrics.get('recall (class 1)', 'N/A'):.4f}")
                print(f"  Precision (Class 1): {metrics.get('precision (class 1)', 'N/A'):.4f}")
                print(f"  Specificity (Class 0): {metrics.get('specificity (class 0)', 'N/A'):.4f}")
                # print(f"  Confusion Matrix:\n  {metrics.get('confusion_matrix', 'N/A')}")

    else:
        print("没有生成评估结果。")

    print("\n--- 脚本执行完毕 ---")


if __name__ == "__main__":
    main()