import os
import pandas as pd
import json
import numpy as np
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import classification_report, confusion_matrix, roc_auc_score, precision_recall_curve, auc
from imblearn.combine import SMOTETomek
from xgboost import XGBClassifier
from lightgbm import LGBMClassifier

# 定义常量
base_dir = '../../../data'
DATA_DIR = base_dir+'/metric'
HISTORY_METRIC_FILE = base_dir+'/history_metric.csv'
NOW_METRIC_FILE = base_dir+'/now_metric.csv'
JSON_FILE = base_dir+'/imoc.json'

# 获取目录下的所有指标文件路径
def get_metric_files(directory):
    return [os.path.join(directory, f) for f in os.listdir(directory) if f.endswith('.csv')]

# 检查所有文件的列名是否一致
def check_columns(data_dir):
    metric_files = get_metric_files(data_dir)
    if not metric_files:
        print("没有找到任何指标文件。")
        return False
    first_columns = pd.read_csv(metric_files[0]).columns
    for file in metric_files[1:]:
        if not pd.read_csv(file).columns.equals(first_columns):
            print(f"文件 {file} 的列名与第一个文件不一致。")
            return False
    print("所有文件的列名一致。")
    return True

# 合并所有指标文件并添加 "Runtime" 列
def merge_and_add_runtime(data_dir, json_file):
    metric_files = get_metric_files(data_dir)
    data_list = []
    for file in metric_files:
        data = pd.read_csv(file, low_memory=False)
        data_list.append(data)
    combined_data = pd.concat(data_list, ignore_index=True)
    
    # 读取JSON文件中的inducing_commit_hash
    with open(json_file, 'r') as f:
        data_json = json.load(f)
    inducing_commits = set(item['inducing_commit_hash'] for item in data_json)
    
    # 添加"Runtime"列
    combined_data['Runtime'] = combined_data['commit'].apply(lambda x: 1 if x in inducing_commits else 0)
    
    return combined_data

# 划分数据为历史数据和当前数据
def split_data(data, history_ratio=0.7):
    data = data.sample(frac=1, random_state=0).reset_index(drop=True)
    history_rows = int(len(data) * history_ratio)
    return data.iloc[:history_rows], data.iloc[history_rows:]

# 保存数据到文件
def save_data(history_data, now_data, history_file, now_file):
    history_data.to_csv(history_file, index=False)
    now_data.to_csv(now_file, index=False)

# 构建模型，并进行SMOTE过采样
def build_model(history_file):
    history_data = pd.read_csv(history_file, low_memory=False)
    
    non_metrics = ['commit', 'parent_commit', 'Runtime']
    Y = history_data['Runtime']
    X = history_data.drop(non_metrics, axis=1)
    
    print("Original class distribution:")
    print(Y.value_counts())
    
    # 进行SMOTE + Tomek Links 过采样
    smote_tomek = SMOTETomek(random_state=0)
    X_resampled, Y_resampled = smote_tomek.fit_resample(X, Y)
    
    print("Resampled class distribution:")
    print(pd.Series(Y_resampled).value_counts())
    
    # 使用 XGBoost，并调整类别权重
    model = XGBClassifier(n_estimators=48, max_depth=10, random_state=0, scale_pos_weight=50)  # 增加类别 1 的权重
    model.fit(X_resampled, Y_resampled)
    return model

# 进行预测和评估
def predict_and_evaluate(model, now_file):
    now_data = pd.read_csv(now_file, low_memory=False)
    
    non_metrics = ['commit', 'parent_commit', 'Runtime']
    Y = now_data['Runtime']
    X = now_data.drop(non_metrics, axis=1)
    
    # 获取预测概率
    prediction_proba = model.predict_proba(X)[:, 1]
    
    # 调整阈值
    threshold = 0.3  # 降低阈值以提高类别 1 的召回率
    prediction = (prediction_proba > threshold).astype(int)
    
    # 打印分类报告
    print("Classification Report:")
    print(classification_report(Y, prediction))
    
    # 打印混淆矩阵
    print("Confusion Matrix:")
    print(confusion_matrix(Y, prediction))
    
    # 计算 ROC-AUC
    roc_auc = roc_auc_score(Y, prediction_proba)
    print(f"ROC-AUC: {roc_auc:.4f}")
    
    # 计算 PR-AUC
    precision, recall, _ = precision_recall_curve(Y, prediction_proba)
    pr_auc = auc(recall, precision)
    print(f"PR-AUC: {pr_auc:.4f}")

# 主函数
def main():
    # 检查所有文件的列名是否一致
    if not check_columns(DATA_DIR):
        return
    
    # 合并数据并添加 "Runtime" 列
    combined_data = merge_and_add_runtime(DATA_DIR, JSON_FILE)
    
    # 划分数据
    history_data, now_data = split_data(combined_data)
    
    # 保存数据到文件
    save_data(history_data, now_data, HISTORY_METRIC_FILE, NOW_METRIC_FILE)
    
    # 构建模型
    model = build_model(HISTORY_METRIC_FILE)
    
    # 预测和评估
    predict_and_evaluate(model, NOW_METRIC_FILE)

if __name__ == "__main__":
    main()