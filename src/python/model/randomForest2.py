import os
import pandas as pd
import json
from sklearn.preprocessing import MinMaxScaler
from sklearn.utils import resample
from sklearn.svm import LinearSVC
from sklearn.naive_bayes import ComplementNB
from sklearn.linear_model import LogisticRegression
from sklearn.tree import DecisionTreeClassifier
from sklearn.neural_network import MLPClassifier
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import classification_report, confusion_matrix, accuracy_score, roc_auc_score, precision_recall_curve, auc
from imblearn.over_sampling import SMOTE
from imblearn.under_sampling import RandomUnderSampler
from imblearn.combine import SMOTETomek
from imblearn.pipeline import Pipeline
from xgboost import XGBClassifier
from lightgbm import LGBMClassifier
import numpy as np

from src.python.model.Constant import (
    data_dir, 
    json_file,
)


# 获取目录下的所有指标文件路径
def get_metric_files(directory):
    files = []
    for filename in os.listdir(directory):
        if filename.endswith('.csv'):
            files.append(os.path.join(directory, filename))
    return files

# 检查所有文件的列名是否一致
def check_columns(data_dir):
    metric_files = get_metric_files(data_dir)
    if not metric_files:
        print("没有找到任何指标文件。")
        return
    first_file = metric_files[0]
    first_columns = pd.read_csv(first_file).columns
    for file in metric_files[1:]:
        columns = pd.read_csv(file).columns
        if not columns.equals(first_columns):
            print(f"文件 {file} 的列名与第一个文件不一致。")
            return
    print("所有文件的列名一致。")

# 合并所有指标文件并添加 "Runtime" 列
def merge_and_add_runtime(data_dir, json_file):
    metric_files = get_metric_files(data_dir)
    data_list = []
    for file in metric_files:
        data = pd.read_csv(file)
        data_list.append(data)
    combined_data = pd.concat(data_list, ignore_index=True)
    
    # 读取JSON文件中的inducing_commit_hash
    with open(json_file, 'r') as f:
        data_json = json.load(f)
    inducing_commits = set(item['inducing_commit_hash'] for item in data_json)
    
    # 添加"Runtime"列
    combined_data['Runtime'] = combined_data['commit'].apply(lambda x: 1 if x in inducing_commits else 0)
    
    return combined_data

# 划分数据为历史数据和当前数据 (修改此函数以进行多次训练和测试)
def split_data_and_train_test(data, N, algorithms, algo_param_dist):
    data = data.sample(frac=1, random_state=0).reset_index(drop=True)
    non_metrics = ['commit', 'parent_commit', 'Runtime']
    
    results = {}
    for algorithm_name, algorithm in algorithms.items():
        results[algorithm_name] = {
            'classification_reports': [],
            'confusion_matrices': [],
            'accuracy_scores': [],
            'roc_auc_scores': [],
            'pr_auc_scores': []
        }
        
        for i in range(N):
            # 使用不同的随机种子进行数据分割
            data_shuffled = data.sample(frac=1, random_state=i).reset_index(drop=True)
            total_rows = len(data_shuffled)
            history_rows = int(total_rows * 0.7)
            history_data = data_shuffled.iloc[:history_rows]
            now_data = data_shuffled.iloc[history_rows:]
            
            Y_train = history_data['Runtime']
            X_train = history_data.drop(non_metrics, axis=1)
            Y_test = now_data['Runtime']
            X_test = now_data.drop(non_metrics, axis=1)
            
            # 数据预处理: 使用 MinMaxScaler
            scaler = MinMaxScaler()
            X_train = scaler.fit_transform(X_train)
            X_test = scaler.transform(X_test)

            # 使用 SMOTE + Tomek Links 进行过采样
            smote_tomek = SMOTETomek(random_state=i)  # 使用不同的随机种子
            X_train_resampled, Y_train_resampled = smote_tomek.fit_resample(X_train, Y_train)

            # 构建模型
            clf = algorithm(**algo_param_dist[algorithm_name])
            
            #如果是xgboost，使用scale_pos_weight参数
            if algorithm_name == 'XGBoost':
                 clf.set_params(scale_pos_weight=20)
            
            clf.fit(X_train_resampled, Y_train_resampled)
            
            # 获取预测概率
            if hasattr(clf, "predict_proba"):
                prediction_proba = clf.predict_proba(X_test)
                prob_pos = prediction_proba[:, 1]
            else: # use decision function
                prob_pos = clf.decision_function(X_test)
                prob_pos = (prob_pos - prob_pos.min()) / (prob_pos.max() - prob_pos.min())

            # 调整阈值
            threshold = 0.76
            prediction = (prob_pos > threshold).astype(int)

            # 评估
            results[algorithm_name]['classification_reports'].append(classification_report(Y_test, prediction, output_dict=True))
            results[algorithm_name]['confusion_matrices'].append(confusion_matrix(Y_test, prediction))
            results[algorithm_name]['accuracy_scores'].append(accuracy_score(Y_test, prediction))
            results[algorithm_name]['roc_auc_scores'].append(roc_auc_score(Y_test, prob_pos))
            
            precision, recall, _ = precision_recall_curve(Y_test, prob_pos)
            results[algorithm_name]['pr_auc_scores'].append(auc(recall, precision))

    return results

# 保存数据到文件
def save_data(history_data, now_data, history_file, now_file):
    history_data.to_csv(history_file, index=False)
    now_data.to_csv(now_file, index=False)

# 主函数
def main():
    # 检查所有文件的列名是否一致
    check_columns(data_dir)

    # 合并数据并添加 "Runtime" 列
    combined_data = merge_and_add_runtime(data_dir, json_file)
    
    # 定义算法及其参数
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
        'LR': {'max_iter': 100, 'class_weight': 'balanced'},
        'DT': {'criterion': 'entropy', 'max_features': 0.3, 'max_depth': 6,
               'min_samples_leaf': 1, 'min_samples_split': 2,
               'random_state': 0, 'class_weight': 'balanced'},
        'MLP': {'max_iter': 200, 'hidden_layer_sizes': 7,
                'shuffle': False, 'learning_rate': 'adaptive'},
        'SVM': {'max_iter': 1000, 'class_weight': 'balanced'},
        'XGBoost': {'objective': 'binary:logistic', 'n_estimators': 100, 'max_depth': 8,
                    'eta': 0.05, 'min_child_weight': 5, 'max_delta_step': 1,
                    'colsample_bytree': 0.8, 'subsample': 0.8,'learning_rate': 0.1,
                    'verbosity': 0,'random_state': 50,'scale_pos_weight':63},
        'RF': {'n_estimators': 100, 'max_depth': 8,
               'random_state': 50,'class_weight': 'balanced'},
        'LGBM': {'n_estimators': 100, 'max_depth': 8, 'learning_rate': 0.1,'random_state': 50, 'class_weight': 'balanced'}
    }
    
    # 划分数据, 多次训练和测试, 并评估
    N = 1  # 设置迭代次数
    results = split_data_and_train_test(combined_data, N, algorithms, algo_param_dist)

    # 输出每个模型的平均评估指标
    for algorithm_name, metrics in results.items():
      print(f"----- {algorithm_name} -----")
      avg_accuracy = np.mean(metrics['accuracy_scores'])
      avg_roc_auc = np.mean(metrics['roc_auc_scores'])
      avg_pr_auc = np.mean(metrics['pr_auc_scores'])
      
      # 计算平均分类报告中的各个指标
      avg_precision_0 = np.mean([report['0']['precision'] for report in metrics['classification_reports']])
      avg_recall_0 = np.mean([report['0']['recall'] for report in metrics['classification_reports']])
      avg_f1_0 = np.mean([report['0']['f1-score'] for report in metrics['classification_reports']])
      
      avg_precision_1 = np.mean([report['1']['precision'] for report in metrics['classification_reports']])
      avg_recall_1 = np.mean([report['1']['recall'] for report in metrics['classification_reports']])
      avg_f1_1 = np.mean([report['1']['f1-score'] for report in metrics['classification_reports']])

      #print(f"  Average Accuracy: {avg_accuracy:.4f}")
      #print(f"  Average ROC AUC: {avg_roc_auc:.4f}")
      #print(f"  Average PR AUC: {avg_pr_auc:.4f}")
      #print(f"  Average Precision (Class 0): {avg_precision_0:.4f}")
      #print(f"  Average Recall (Class 0): {avg_recall_0:.4f}")
      #print(f"  Average F1-score (Class 0): {avg_f1_0:.4f}")
      print(f"  Average Precision (Class 1): {avg_precision_1:.4f}")
      print(f"  Average Recall (Class 1): {avg_recall_1:.4f}")
      print(f"  Average F1-score (Class 1): {avg_f1_1:.4f}")
    

if __name__ == "__main__":
    main()