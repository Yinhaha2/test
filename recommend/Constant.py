# directory for project
import os

# 获取项目根目录
_CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
# 统一数据目录（scripts/data）
_SCRIPTS_DIR = os.path.dirname(_CURRENT_DIR)  # scripts目录
_DATA_ROOT = os.path.join(_SCRIPTS_DIR, 'data')  # scripts/data目录

# 结果目录（本地结果）
result_dir = os.path.join(_CURRENT_DIR, 'result')

# 数据文件路径（统一到 scripts/data 的子目录）
# 性能数据文件
sql_performance_file = os.path.join(_DATA_ROOT, 'performancemetric', 'performance.csv')
# 静态检测数据文件
static_detection_file = os.path.join(_DATA_ROOT, 'staticmetric', 'staticdetectionmetric.csv')
# commit指标数据文件
bmk_commit_metrics_file = os.path.join(_DATA_ROOT, 'commitmetric', 'commitmetric.csv')
# 测试用例列表文件
bmk_file = os.path.join(_DATA_ROOT, 'testlist', 'tests.txt')

# 结果文件路径（相对路径，会在result_dir下）
bmk_runtime_dir = os.path.join(result_dir, 'bmkruntime')
bmk_baseline_runtime_file = os.path.join(bmk_runtime_dir, 'bmk_baseline_runtime.csv')

# 确保必要的目录存在
os.makedirs(result_dir, exist_ok=True)
os.makedirs(bmk_runtime_dir, exist_ok=True)

