import os
from src.python.metric.Constant import (
    COMMIT_LEVEL_METRIC_FILE_DIR, 
    DATA_DIR,
    PROJECT_ROOT_PATH
)

# --- 常量定义 ---
data_dir = COMMIT_LEVEL_METRIC_FILE_DIR # Linux 路径通常用 /
json_file = os.path.join(DATA_DIR, 'imoc.json')
# --- 输出目录 ---
output_dir = os.path.join(PROJECT_ROOT_PATH, 'final_model_and_processors') # 保存最终模型、Imputer、Scaler的地方
model_save_dir = os.path.join(output_dir, 'models')
processor_save_dir = output_dir # Imputer/Scaler/Columns 直接放外层

history_metric_file = os.path.join(DATA_DIR, 'history_metric.csv')
now_metric_file = os.path.join(DATA_DIR, 'now_metric.csv')
