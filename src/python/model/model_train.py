import os
import pandas as pd
import json
from sklearn.preprocessing import MinMaxScaler
# from sklearn.utils import resample # resample 未在代码中使用，可以移除
from sklearn.svm import LinearSVC
from sklearn.naive_bayes import ComplementNB
from sklearn.linear_model import LogisticRegression
from sklearn.tree import DecisionTreeClassifier
from sklearn.neural_network import MLPClassifier
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import classification_report, confusion_matrix, accuracy_score, roc_auc_score, precision_recall_curve, auc
from imblearn.over_sampling import SMOTE # SMOTETomek 中包含
from imblearn.under_sampling import RandomUnderSampler # SMOTETomek 中包含
from imblearn.combine import SMOTETomek
# from imblearn.pipeline import Pipeline # Pipeline 未在代码中使用，可以移除
from xgboost import XGBClassifier
from lightgbm import LGBMClassifier
import numpy as np
import pickle # 用于保存模型
from sklearn.impute import SimpleImputer # 用于处理缺失值

from src.python.model.Constant import (
    data_dir, 
    json_file,
)
from src.python.metric.Constant import PROJECT_ROOT_PATH


# 定义常量
# FIXME: 这个路径是model还是models?
model_save_dir = os.path.join(PROJECT_ROOT_PATH, 'model') # '/root/new_perf/perf/perfjit/model' # 定义模型保存目录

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
    try:
        first_columns = pd.read_csv(metric_files[0]).columns
        for file in metric_files[1:]:
            columns = pd.read_csv(file).columns
            if not columns.equals(first_columns):
                print(f"错误: 文件 {file} 的列名与第一个文件 {metric_files[0]} 不一致。")
                print(f"第一个文件列名: {first_columns.tolist()}")
                print(f"不一致文件列名: {columns.tolist()}")
                return False # 返回检查结果
        print("所有文件的列名一致。")
        return True # 返回检查结果
    except Exception as e:
        print(f"检查列名时发生错误: {e}")
        return False

# 合并所有指标文件并添加 "Runtime" 列
def merge_and_add_runtime(data_dir, json_file):
    metric_files = get_metric_files(data_dir)
    if not metric_files:
        print("没有指标文件可以合并。")
        return None

    data_list = []
    print("开始合并 CSV 文件...")
    try:
        for file in metric_files:
            print(f"  读取: {file}")
            data = pd.read_csv(file)
            data_list.append(data)
        combined_data = pd.concat(data_list, ignore_index=True)
        print(f"合并完成，总共 {len(combined_data)} 条记录。")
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
    combined_data['Runtime'] = combined_data['commit'].apply(lambda x: 1 if x in inducing_commits else 0)
    print(f"'Runtime' 列已添加。 正样本 (1): {combined_data['Runtime'].sum()}, 负样本 (0): {len(combined_data) - combined_data['Runtime'].sum()}")

    # 检查数据类型，尝试将非数值列（除了 commit, parent_commit）转换为数值
    print("检查并转换数据类型...")
    non_metrics_for_dtype = ['commit', 'parent_commit', 'Runtime']
    for col in combined_data.columns:
        if col not in non_metrics_for_dtype:
            # 尝试转换为数值类型，无法转换的将变为 NaN
            combined_data[col] = pd.to_numeric(combined_data[col], errors='coerce')
            if combined_data[col].isnull().any():
                 print(f"  警告: 列 '{col}' 在转换为数值类型后包含 NaN 值。将在后续步骤中处理。")

    print("数据类型检查和转换完成。")
    return combined_data

# 划分数据, 多次训练测试, 保存模型并评估
def split_data_and_train_test(data, N, algorithms, algo_param_dist, model_save_dir):
    if data is None or data.empty:
        print("错误: 输入数据为空，无法进行训练和测试。")
        return {}

    # 确保模型保存目录存在
    try:
        os.makedirs(model_save_dir, exist_ok=True)
        print(f"模型将保存在: {model_save_dir}")
    except Exception as e:
        print(f"错误: 无法创建模型保存目录 {model_save_dir}: {e}")
        return {} # 无法保存模型，提前退出

    non_metrics = ['commit', 'parent_commit', 'Runtime']
    # 验证 non_metrics 是否都在 data 的列中
    for col in non_metrics:
        if col not in data.columns:
            print(f"警告: non_metric 列 '{col}' 不在数据中，请检查列名。")
            # 可以选择移除不存在的列或报错退出
            non_metrics.remove(col)

    # 识别特征列
    feature_cols = [col for col in data.columns if col not in non_metrics]
    if not feature_cols:
         print("错误: 没有找到任何特征列 (排除 non_metrics 后)。")
         return {}
    print(f"使用的特征列 ({len(feature_cols)}): {feature_cols}")


    results = {}
    for algorithm_name, algorithm in algorithms.items():
        results[algorithm_name] = {
            'classification_reports': [],
            'confusion_matrices': [],
            'accuracy_scores': [],
            'roc_auc_scores': [],
            'pr_auc_scores': []
        }

        print(f"\n----- 开始训练和测试 {algorithm_name} -----")
        for i in range(N):
            print(f"  --- Iteration {i+1}/{N} ---")
            try:
                # 使用不同的随机种子进行数据分割
                data_shuffled = data.sample(frac=1, random_state=i).reset_index(drop=True)
                total_rows = len(data_shuffled)
                history_rows = int(total_rows * 0.7)
                history_data = data_shuffled.iloc[:history_rows]
                now_data = data_shuffled.iloc[history_rows:]

                print(f"    数据划分: 训练集 {len(history_data)} 行, 测试集 {len(now_data)} 行")

                Y_train = history_data['Runtime']
                X_train_df = history_data[feature_cols] # 使用识别出的特征列
                Y_test = now_data['Runtime']
                X_test_df = now_data[feature_cols]   # 使用识别出的特征列

                # --- 缺失值处理 ---
                print("    处理缺失值 (使用均值)...")
                if X_train_df.isnull().values.any() or X_test_df.isnull().values.any():
                    imputer = SimpleImputer(strategy='mean')
                    X_train = imputer.fit_transform(X_train_df)
                    X_test = imputer.transform(X_test_df)
                    print("    缺失值处理完成。")
                else:
                    X_train = X_train_df.values # 转换为 NumPy 数组
                    X_test = X_test_df.values   # 转换为 NumPy 数组
                    print("    数据中无缺失值，跳过填充。")
                # --- 缺失值处理结束 ---


                # 数据预处理: 使用 MinMaxScaler
                print("    数据缩放 (MinMaxScaler)...")
                scaler = MinMaxScaler()
                X_train = scaler.fit_transform(X_train)
                X_test = scaler.transform(X_test)
                print("    数据缩放完成。")


                # 使用 SMOTE + Tomek Links 进行过采样
                print("    数据重采样 (SMOTETomek)...")
                pos_count_before_resample = np.sum(Y_train == 1)
                if pos_count_before_resample < 2: # SMOTE 需要至少 k_neighbors (默认5) 或至少2个少数类样本
                    print(f"    警告: 原始训练集中少数类样本过少 ({pos_count_before_resample})，无法进行 SMOTETomek。跳过重采样。")
                    X_train_resampled, Y_train_resampled = X_train, Y_train
                else:
                    try:
                        # 确保 k_neighbors 不大于少数类样本数
                        n_minority = int(pos_count_before_resample)
                        k_neighbors = min(5, n_minority - 1) if n_minority > 1 else 1

                        smote_tomek = SMOTETomek(random_state=i, smote=SMOTE(random_state=i, k_neighbors=k_neighbors))
                        X_train_resampled, Y_train_resampled = smote_tomek.fit_resample(X_train, Y_train)
                        print(f"    重采样完成。原始形状: {X_train.shape}, 重采样后形状: {X_train_resampled.shape}")
                        print(f"    重采样后标签分布: 0s={np.sum(Y_train_resampled == 0)}, 1s={np.sum(Y_train_resampled == 1)}")
                    except ValueError as ve:
                         print(f"    SMOTETomek 错误: {ve}. 可能少数类样本数仍不足。跳过重采样。")
                         X_train_resampled, Y_train_resampled = X_train, Y_train
                    except Exception as e:
                        print(f"    重采样时发生未知错误: {e}. 跳过重采样。")
                        X_train_resampled, Y_train_resampled = X_train, Y_train


                # 构建模型
                print(f"    构建和训练模型: {algorithm_name}...")
                # 复制参数字典以防修改影响后续迭代或其他算法
                current_params = algo_param_dist.get(algorithm_name, {}).copy()

                # 特别处理 XGBoost 的 scale_pos_weight (动态计算)
                if algorithm_name == 'XGBoost':
                    neg_count = np.sum(Y_train == 0) # 在原始 Y_train 上计算
                    pos_count = pos_count_before_resample
                    if pos_count > 0:
                        calculated_scale_pos_weight = neg_count / pos_count
                        # 如果用户在 algo_param_dist 中没有指定，或者希望覆盖，则使用计算值
                        # 这里假设如果用户指定了就用用户的，否则用计算的
                        if 'scale_pos_weight' not in current_params:
                             current_params['scale_pos_weight'] = calculated_scale_pos_weight
                             print(f"      为 XGBoost 动态计算并设置 scale_pos_weight: {calculated_scale_pos_weight:.2f}")
                        else:
                             print(f"      使用 algo_param_dist 中为 XGBoost 指定的 scale_pos_weight: {current_params['scale_pos_weight']}")
                    else:
                        print("      警告: 原始训练集中无正样本，无法计算 scale_pos_weight。使用默认值或 algo_param_dist 中的值（如果提供）。")
                        current_params.pop('scale_pos_weight', None) # 移除以使用默认值，或保留用户指定的值

                clf = algorithm(**current_params)
                clf.fit(X_train_resampled, Y_train_resampled)
                print("    模型训练完成。")


                # --- 模型保存 ---
                model_filename = os.path.join(model_save_dir, f"{algorithm_name}_iteration_{i}.pkl")
                try:
                    with open(model_filename, 'wb') as f_out:
                        pickle.dump(clf, f_out)
                    print(f"    模型已保存到: {model_filename}")
                except Exception as e:
                    print(f"    错误: 保存模型 {model_filename} 失败: {e}")
                # --- 模型保存结束 ---


                # --- 模型评估 ---
                print("    开始评估模型...")
                # 获取预测概率
                if hasattr(clf, "predict_proba"):
                    prediction_proba = clf.predict_proba(X_test)
                    prob_pos = prediction_proba[:, 1] # 获取正类的概率
                else: # 例如 LinearSVC 使用 decision_function
                    try:
                        prob_pos = clf.decision_function(X_test)
                        # 将 decision_function 的输出归一化到 [0, 1] 范围，模拟概率
                        prob_pos = (prob_pos - prob_pos.min()) / (prob_pos.max() - prob_pos.min())
                    except Exception as e:
                         print(f"    无法获取 decision_function 或进行归一化: {e}. 将使用 predict() 进行评估。")
                         prob_pos = None # 标记无法获取概率

                # --- 阈值调整 (保留用户逻辑，但添加注释警告) ---
                threshold = 0.76
                print(f"    使用固定阈值 {threshold} 进行分类预测。")
                # 警告: 使用固定的、未经验证的阈值可能导致模型泛化能力差。
                # 建议: 移除此固定阈值，使用默认0.5，或在验证集上动态选择阈值。
                if prob_pos is not None:
                    prediction = (prob_pos > threshold).astype(int)
                else: # 如果无法获取概率，则使用 predict
                     prediction = clf.predict(X_test)
                     print("    警告: 由于无法获取概率或置信度，阈值未应用，使用模型的 predict() 结果。")


                # 计算评估指标
                report = classification_report(Y_test, prediction, output_dict=True, zero_division=0)
                conf_matrix = confusion_matrix(Y_test, prediction)
                acc_score = accuracy_score(Y_test, prediction)

                # ROC AUC 和 PR AUC 需要概率分数
                roc_auc = None
                pr_auc = None
                if prob_pos is not None:
                    try:
                        roc_auc = roc_auc_score(Y_test, prob_pos)
                        precision, recall, _ = precision_recall_curve(Y_test, prob_pos)
                        pr_auc = auc(recall, precision)
                    except Exception as e:
                        print(f"    计算 ROC AUC 或 PR AUC 时出错: {e}")
                else:
                     print("    无法计算 ROC AUC 和 PR AUC，因为概率分数不可用。")


                # 存储结果
                results[algorithm_name]['classification_reports'].append(report)
                results[algorithm_name]['confusion_matrices'].append(conf_matrix)
                results[algorithm_name]['accuracy_scores'].append(acc_score)
                if roc_auc is not None:
                    results[algorithm_name]['roc_auc_scores'].append(roc_auc)
                if pr_auc is not None:
                     results[algorithm_name]['pr_auc_scores'].append(pr_auc)

                print("    评估完成。")
                # 打印当次迭代的关键指标
                print(f"      Accuracy: {acc_score:.4f}")
                if roc_auc is not None: print(f"      ROC AUC: {roc_auc:.4f}")
                if pr_auc is not None: print(f"      PR AUC: {pr_auc:.4f}")
                if '1' in report: # 检查是否存在正类 '1' 的报告
                     print(f"      Class 1 Precision: {report['1']['precision']:.4f}")
                     print(f"      Class 1 Recall: {report['1']['recall']:.4f}")
                     print(f"      Class 1 F1-score: {report['1']['f1-score']:.4f}")
                else:
                     print("      警告: 测试集中没有正类样本，无法报告 Class 1 指标。")


            except Exception as e:
                print(f"  错误: 在 {algorithm_name} 的第 {i+1} 次迭代中发生严重错误: {e}")
                import traceback
                traceback.print_exc() # 打印详细的错误堆栈信息
                print(f"  跳过本次迭代。")
                # 可以选择在这里将 None 或标记值添加到 results 中，或直接跳过

    return results

# (移除 save_data 函数，因为它与当前循环逻辑不符且未被调用)
# def save_data(history_data, now_data, history_file, now_file):
#     history_data.to_csv(history_file, index=False)
#     now_data.to_csv(now_file, index=False)

# 主函数
def main():
    print("--- 开始执行脚本 ---")

    # 1. 检查所有文件的列名是否一致
    print("\n--- 步骤 1: 检查 CSV 文件列名一致性 ---")
    if not check_columns(data_dir):
        print("列名检查失败，脚本终止。")
        return # 退出

    # 2. 合并数据并添加 "Runtime" 列
    print("\n--- 步骤 2: 合并数据并添加 Runtime 标签 ---")
    combined_data = merge_and_add_runtime(data_dir, json_file)

    if combined_data is None:
        print("数据合并或标签添加失败，脚本终止。")
        return # 退出
    if combined_data.empty:
         print("合并后的数据为空，脚本终止。")
         return # 退出

    # 打印数据信息
    print("\n--- 合并后的数据信息 ---")
    print(f"数据形状: {combined_data.shape}")
    # print(combined_data.head()) # 可以取消注释查看前几行数据
    print(f"Runtime 标签分布:\n{combined_data['Runtime'].value_counts()}")


    # 3. 定义算法及其参数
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

    # 参数设置 (注意: 这些参数可能需要根据数据进行调优)
    # 移除 XGBoost 的 scale_pos_weight，让它动态计算或使用默认
    algo_param_dist = {
        'CNB': {'alpha': 0.001},
        'LR': {'max_iter': 1000, 'class_weight': 'balanced', 'solver': 'liblinear', 'random_state': 0}, # 增加 max_iter, solver, random_state
        'DT': {'criterion': 'entropy', 'max_features': 0.3, 'max_depth': 6,
               'min_samples_leaf': 1, 'min_samples_split': 2,
               'random_state': 0, 'class_weight': 'balanced'},
        'MLP': {'max_iter': 500, 'hidden_layer_sizes': (64, 32), # 增加复杂度
                'shuffle': True, 'learning_rate': 'adaptive', 'random_state': 0, 'early_stopping': True}, # 增加 shuffle, random_state, early_stopping
        'SVM': {'max_iter': 5000, 'class_weight': 'balanced', 'random_state': 0, 'dual': False}, # 增加 max_iter, random_state, dual=False 推荐当 n_samples > n_features
        'XGBoost': {'objective': 'binary:logistic', 'n_estimators': 100, 'max_depth': 8,
                    'eta': 0.05, 'min_child_weight': 5, 'max_delta_step': 1,
                    'colsample_bytree': 0.8, 'subsample': 0.8,'learning_rate': 0.1,
                    'verbosity': 0,'random_state': 50, 'use_label_encoder': False, 'eval_metric':'logloss'}, # 添加 use_label_encoder=False, eval_metric
        'RF': {'n_estimators': 100, 'max_depth': 8,
               'random_state': 50,'class_weight': 'balanced', 'n_jobs': -1}, # 添加 n_jobs=-1 使用所有 CPU
        'LGBM': {'n_estimators': 100, 'max_depth': 8, 'learning_rate': 0.1,
                 'random_state': 50, 'class_weight': 'balanced', 'n_jobs': -1} # 添加 n_jobs=-1
    }
    print("模型和参数已定义。")

    # 4. 划分数据, 多次训练和测试, 保存模型, 并评估
    N = 10  # 设置迭代次数 (建议增加以评估稳定性)
    print(f"\n--- 步骤 4: 开始 {N} 次迭代的训练、测试和模型保存 ---")
    results = split_data_and_train_test(combined_data, N, algorithms, algo_param_dist, model_save_dir)

    # 5. 输出每个模型的平均评估指标
    print(f"\n--- 步骤 5: 输出 {N} 次迭代的平均评估结果 ---")
    if not results:
        print("没有有效的评估结果。")
    else:
        for algorithm_name, metrics in results.items():
            print(f"\n----- {algorithm_name} (平均结果) -----")

            # 安全地计算平均值，处理可能因错误而丢失的迭代数据
            valid_iterations = len(metrics['accuracy_scores'])
            if valid_iterations == 0:
                print("  没有有效的迭代结果。")
                continue

            print(f"  有效迭代次数: {valid_iterations}/{N}")

            avg_accuracy = np.mean(metrics['accuracy_scores']) if metrics['accuracy_scores'] else 'N/A'
            avg_roc_auc = np.mean(metrics['roc_auc_scores']) if metrics['roc_auc_scores'] else 'N/A'
            avg_pr_auc = np.mean(metrics['pr_auc_scores']) if metrics['pr_auc_scores'] else 'N/A'

            # 计算平均分类报告指标 (更安全的方式)
            avg_precision_0, avg_recall_0, avg_f1_0 = 'N/A', 'N/A', 'N/A'
            avg_precision_1, avg_recall_1, avg_f1_1 = 'N/A', 'N/A', 'N/A'

            if metrics['classification_reports']:
                reports = metrics['classification_reports']
                precisions_0 = [report['0']['precision'] for report in reports if '0' in report]
                recalls_0 = [report['0']['recall'] for report in reports if '0' in report]
                f1s_0 = [report['0']['f1-score'] for report in reports if '0' in report]

                precisions_1 = [report['1']['precision'] for report in reports if '1' in report]
                recalls_1 = [report['1']['recall'] for report in reports if '1' in report]
                f1s_1 = [report['1']['f1-score'] for report in reports if '1' in report]

                if precisions_0: avg_precision_0 = np.mean(precisions_0)
                if recalls_0: avg_recall_0 = np.mean(recalls_0)
                if f1s_0: avg_f1_0 = np.mean(f1s_0)

                if precisions_1: avg_precision_1 = np.mean(precisions_1)
                if recalls_1: avg_recall_1 = np.mean(recalls_1)
                if f1s_1: avg_f1_1 = np.mean(f1s_1)


            print(f"  平均 Accuracy: {avg_accuracy if isinstance(avg_accuracy, str) else f'{avg_accuracy:.4f}'}")
            print(f"  平均 ROC AUC: {avg_roc_auc if isinstance(avg_roc_auc, str) else f'{avg_roc_auc:.4f}'}")
            print(f"  平均 PR AUC: {avg_pr_auc if isinstance(avg_pr_auc, str) else f'{avg_pr_auc:.4f}'}")
            # print(f"  平均 Precision (Class 0): {avg_precision_0 if isinstance(avg_precision_0, str) else f'{avg_precision_0:.4f}'}")
            # print(f"  平均 Recall (Class 0): {avg_recall_0 if isinstance(avg_recall_0, str) else f'{avg_recall_0:.4f}'}")
            # print(f"  平均 F1-score (Class 0): {avg_f1_0 if isinstance(avg_f1_0, str) else f'{avg_f1_0:.4f}'}")
            print(f"  平均 Precision (Class 1): {avg_precision_1 if isinstance(avg_precision_1, str) else f'{avg_precision_1:.4f}'}")
            print(f"  平均 Recall (Class 1): {avg_recall_1 if isinstance(avg_recall_1, str) else f'{avg_recall_1:.4f}'}")
            print(f"  平均 F1-score (Class 1): {avg_f1_1 if isinstance(avg_f1_1, str) else f'{avg_f1_1:.4f}'}")

    print("\n--- 脚本执行完毕 ---")


if __name__ == "__main__":
    main()