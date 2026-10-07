import random
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import classification_report, confusion_matrix, accuracy_score

from src.python.metric.Constant import HISTORY_METRIC_FILE, CHANGED_METRIC_FILE, NOW_METRIC_FILE, DATA_DIR


def get_dataset(target_name, metric_file):
    data = pd.read_csv(metric_file)

    non_metrics = ['commit', 'parent_commit',target_name]

    Y = data[target_name]
    X = data.drop(non_metrics, axis=1)

    return X, Y


def build_model():
    X, Y = get_dataset(target_name='Runtime', metric_file=HISTORY_METRIC_FILE)

    model = RandomForestClassifier(n_estimators=50, max_depth=10, bootstrap=False, random_state=0)

    model.fit(X, Y)

    prediction = model.predict(X)
    print(prediction)
    print(confusion_matrix(Y, prediction))
    print(classification_report(Y, prediction))
    print(accuracy_score(Y, prediction))

    return model


import pandas as pd
import os

def split_metric_file(history_ratio=0.85):
    """
    将指标文件按比例划分为历史指标文件和当前指标文件。

    Args:
        changed_metric_file: 原始指标文件路径。
        data_dir: 数据目录。
        repo_name: 代码仓库名称。
        history_ratio: 历史指标文件占比，默认为 0.85 (85%)。
    """

    # 1. 读取原始指标文件
    try:
        commit_change_metric = pd.read_csv(CHANGED_METRIC_FILE)
    except FileNotFoundError:
        print(f"错误：找不到文件 {CHANGED_METRIC_FILE}")
        return

    # 2. 计算划分点
    total_rows = len(commit_change_metric)
    history_rows = int(total_rows * history_ratio)

    # 3. 划分数据
    history_metric = commit_change_metric.iloc[:history_rows]
    now_metric = commit_change_metric.iloc[history_rows:]


    # 5. 创建目录（如果不存在）
    os.makedirs(DATA_DIR, exist_ok=True)

    # 6. 保存划分后的数据到新文件
    history_metric.to_csv(HISTORY_METRIC_FILE, index=False)
    now_metric.to_csv(NOW_METRIC_FILE, index=False)

    print(f"成功将 {CHANGED_METRIC_FILE} 划分为：")
    print(f"  - {HISTORY_METRIC_FILE} ({history_ratio*100:.0f}%, {len(history_metric)} 行)")
    print(f"  - {NOW_METRIC_FILE} ({100 - history_ratio*100:.0f}%, {len(now_metric)} 行)")


def add_runtime_column(csv_file, output_file=None):
    """
    向 CSV 文件添加一个名为 "Runtime" 的列，并用随机生成的 0 或 1 填充。

    Args:
        csv_file: 输入 CSV 文件路径。
        output_file: 输出 CSV 文件路径。如果为 None，则覆盖原始文件。
    """

    # 1. 读取 CSV 文件
    try:
        df = pd.read_csv(csv_file)
    except FileNotFoundError:
        print(f"错误：找不到文件 {csv_file}")
        return

    # 2. 生成随机的 0 和 1
    num_rows = len(df)
    runtime_values = [random.randint(0, 1) for _ in range(num_rows)]

    # 3. 添加 "Runtime" 列
    df['Runtime'] = runtime_values

    # 4. 保存修改后的 DataFrame 到 CSV 文件
    if output_file is None:
        output_file = csv_file  # 如果未指定输出文件，则覆盖原始文件
    df.to_csv(output_file, index=False)

    print(f"成功添加 'Runtime' 列到 {output_file}")


def predict_commit_change():
    add_runtime_column(CHANGED_METRIC_FILE)
    split_metric_file()
    now_commit_change_metric = pd.read_csv(NOW_METRIC_FILE)
    non_metrics = ['commit', 'parent_commit','Runtime']

    test_Y = now_commit_change_metric['Runtime']
    # X = data.drop(non_metrics, axis=1)
    # non_metric = ['commit', 'parent_commit']
    test_X = now_commit_change_metric.drop(non_metrics, axis=1)

    model = build_model()

    prediction = model.predict(test_X)
    prediction_proba = model.predict_proba(test_X)

# 假设你已经有了 test_Y, prediction, 和 prediction_proba
# test_Y 是真实的标签
# prediction 是模型预测的标签
# prediction_proba 是模型预测的概率

    # 计算分类报告
    report = classification_report(test_Y, prediction)
   
    # 打印报告
    print(report)
    print(prediction)
    print(prediction_proba)

if __name__ == "__main__":
    predict_commit_change()