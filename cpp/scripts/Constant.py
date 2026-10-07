"""
所有脚本的集中式配置文件。
所有模块特定的配置都整合在此文件中。

用户配置部分：
==========================
用户应在此文件开头自定义以下设置：
1. PROJECT_MODULE_NAME: 要导入的项目特定模块名称（例如：'mysql'、'postgresql'、'redis'）
2. 所有标记为"用户定义"的路径
"""
import os
import logging
from pathlib import Path

# 配置日志记录器
logging.basicConfig(level=logging.INFO, format='%(message)s')
logger = logging.getLogger(__name__)


def _ensure_dir_exists(path: Path, description: str = "") -> None:
    """
    确保目录存在，如果不存在则创建并记录日志。
    如果目录已存在但无法写入，会尝试修复权限。

    Args:
        path: 要检查/创建的目录路径
        description: 目录的描述信息（可选）
    """
    if not path.exists():
        path.mkdir(parents=True, exist_ok=True, mode=0o755)
        desc_info = f" ({description})" if description else ""
        logger.info(f"创建目录{desc_info}: {path}")
    else:
        # 检查目录是否可写，如果不可写，尝试修复权限
        if not os.access(path, os.W_OK):
            try:
                os.chmod(path, 0o755)
                logger.warning(f"已修复目录权限: {path}")
            except PermissionError:
                logger.error(
                    f"目录 {path} 没有写权限，且无法自动修复。\n"
                    f"请手动执行: sudo chown -R {os.getenv('USER', 'your_user')}:{os.getenv('USER', 'your_user')} {path}\n"
                    f"或: sudo chmod 755 {path}"
                )


# ========== 用户配置：项目模块选择 ==========
# 修改此值以在不同项目实现之间切换,但是需要配置相关被调用函数
# 选项：'mysql'、'postgresql'、'redis' 或任何自定义项目模块名称
PROJECT_MODULE_NAME = 'mysql'  # 用户定义：项目特定模块名称

# ========== 基础路径 ==========
_CURRENT_DIR = Path(__file__).resolve().parent  # `PerfJIT/cpp/scripts/` 目录
_ROOT_DIR = _CURRENT_DIR.parent  # `PerfJIT/cpp/` PerfJIT-C/C++ 项目目录
_PERFJIT_ROOT = _ROOT_DIR.parent  # PerfJIT 项目根目录
_SCRIPTS_DATA = _CURRENT_DIR / 'data'  # `PerfJIT/cpp/scripts/data/` 目录，用于中间数据
_RESULT_DATA = _ROOT_DIR / 'data'  # `PerfJIT/cpp/data/` 目录，用于结果数据

# 确保基础目录存在
_ensure_dir_exists(_SCRIPTS_DATA, "脚本数据目录")
_ensure_dir_exists(_RESULT_DATA, "结果数据目录")

# ========== scripts/data/ 共享数据目录与文件（多个模块使用） ==========
# 这些文件在 coverage、change 和 metric 模块之间共享

CHANGE_DATA_DIR = _SCRIPTS_DATA / 'change'
COMMIT_HASH_DIR = _SCRIPTS_DATA / 'commithash'
COMMIT_METRIC_DIR = _SCRIPTS_DATA / 'commitmetric'
METRIC_DATA_DIR = _SCRIPTS_DATA / "metric"  # 指标输出目录
PERF_METRIC_DIR = _SCRIPTS_DATA / 'performancemetric'
PERF_DATA_DIR = _SCRIPTS_DATA / 'perf_data'
STATIC_METRIC_DIR = _SCRIPTS_DATA / 'staticmetric'
TESTLIST_DIR = _SCRIPTS_DATA / 'testlist'

# change 模块输出文件
# 注意：此文件由 findCodeChange.py 生成，使用通用文件名 code_changes.json（与项目名称解耦）
CODE_CHANGE_FILE = CHANGE_DATA_DIR / 'code_changes.json'  # change模块输出，metric模块输入
TEST_COVERED_CODE_CHANGES_FILE = _SCRIPTS_DATA / 'test_covered_code_changes.json' # FIXME: 这个文件为什么不在 CHANGE_DATA_DIR 目录下？
BMK_TEST_COVERED_CODE_CHANGES_FILE = _SCRIPTS_DATA / 'bmk_test_covered_code_changes.json' # change模块输出
# commit hash 列表文件
COMMIT_LIST_FILE = COMMIT_HASH_DIR / 'commit.txt' # 其他模块输入
# coverage 模块输出文件
PERFORMANCE_CSV_FILE = PERF_METRIC_DIR / 'performance.csv' # 其他模块输入
TEST_EXECUTION_FILE = _SCRIPTS_DATA / 'test_execution.json' # change模块输入
FUNCTIONS_JSON_FILE = _SCRIPTS_DATA / 'functions.json'
FUNCTIONS_COVERAGE_JSON_FILE = _SCRIPTS_DATA / 'functions_coverage.json'  
RUNTIME_CSV_FILE = PERF_DATA_DIR / 'runtime.csv' # runtime数据
# staticdetect 模块输出文件
STATIC_DETECTION_CSV_FILE = STATIC_METRIC_DIR / 'staticdetectionmetric.csv' # recommend/model模块输入
# metric 模块输出文件
BMK_COMMIT_METRICS_FILE = COMMIT_METRIC_DIR / 'commitmetric.csv' # recommend/model模块输入
# 测试列表文件
BMK_TEST_LIST_FILE = TESTLIST_DIR / 'tests.txt' # recommend/evaluate模块使用

# 确保共享目录存在
_ensure_dir_exists(CHANGE_DATA_DIR, "代码变更数据目录")
_ensure_dir_exists(COMMIT_METRIC_DIR, "提交指标数据目录")
_ensure_dir_exists(METRIC_DATA_DIR, "通用指标数据目录")
_ensure_dir_exists(PERF_METRIC_DIR, "性能指标数据目录")
_ensure_dir_exists(PERF_DATA_DIR, "运行时数据目录")
_ensure_dir_exists(STATIC_METRIC_DIR, "静态检测数据目录")
_ensure_dir_exists(TESTLIST_DIR, "测试列表数据目录")

# ========== 用户配置：Commit 代码变更路径 ==========
COMMIT_CHANGE_FROM_COMMIT = "48559bc1a0a5e60c7acde0edaf54f82dc789dac3" # 用户定义：起始提交哈希
COMMIT_CHANGE_TARGET_BRANCH = "8.0" # 用户定义：目标分支名称

# ========== 用户配置：通用覆盖率路径 ==========
#GENERIC_COVERAGE_REPO_PATH = Path('/home/zkchen/PerfJIT/data/mysql-server')  # 用户定义：源代码仓库路径
GENERIC_COVERAGE_REPO_PATH = Path('/home/yzy/Mysql/mysql-server')
#GENERIC_COVERAGE_TEST_DIR = Path('/home/zkchen/PerfJIT/data/mysql-server/build')  # 用户定义：测试/安装目录路径
GENERIC_COVERAGE_TEST_DIR = Path('/home/yzy/Mysql/mysql-server/build')
#GENERIC_COVERAGE_PERFORMANCE_TEST_SCRIPT_DIR = Path('/home/zkchen/PerfJIT/data/BMK/sb_exec')  # 用户定义：性能测试脚本目录路径
GENERIC_COVERAGE_PERFORMANCE_TEST_SCRIPT_DIR = Path('/home/yzy/Mysql/BMK/sb_exec')
GENERIC_COVERAGE_BUILD_DIR = _CURRENT_DIR / 'generic' / 'coverage' / 'build'  # 用户定义：构建目录路径

# 验证用户配置的路径是否存在
if not GENERIC_COVERAGE_REPO_PATH.exists():
    raise FileNotFoundError(
        f"通用覆盖率源代码仓库路径不存在: {GENERIC_COVERAGE_REPO_PATH}\n"
        f"请在 {__file__} 中配置正确的 GENERIC_COVERAGE_REPO_PATH 路径"
    )

if not GENERIC_COVERAGE_BUILD_DIR.exists():
    raise FileNotFoundError(
        f"通用覆盖率构建目录路径不存在: {GENERIC_COVERAGE_BUILD_DIR}\n"
        f"请在 {__file__} 中配置正确的 GENERIC_COVERAGE_BUILD_DIR 路径"
    )

if not GENERIC_COVERAGE_TEST_DIR.exists():
    raise FileNotFoundError(
        f"通用覆盖率测试目录路径不存在: {GENERIC_COVERAGE_TEST_DIR}\n"
        f"请在 {__file__} 中配置正确的 GENERIC_COVERAGE_TEST_DIR 路径"
    )

if not GENERIC_COVERAGE_PERFORMANCE_TEST_SCRIPT_DIR.exists():
    raise FileNotFoundError(
        f"通用覆盖率性能测试脚本目录路径不存在: {GENERIC_COVERAGE_PERFORMANCE_TEST_SCRIPT_DIR}\n"
        f"请在 {__file__} 中配置正确的 GENERIC_COVERAGE_PERFORMANCE_TEST_SCRIPT_DIR 路径"
    )

# ========== 通用覆盖率配置（自动生成） ==========
GENERIC_COVERAGE_DATA_DIR = _SCRIPTS_DATA
GENERIC_COVERAGE_INDIVIDUAL_TEST_COVERAGE_FILE = GENERIC_COVERAGE_DATA_DIR / "file_func_covered_test.json"
GENERIC_COVERAGE_COMMIT_CHANGE_FILE = GENERIC_COVERAGE_DATA_DIR / "code_change.csv"
GENERIC_COVERAGE_CHANGE_METHOD_COVERED_TEST_FILE = GENERIC_COVERAGE_DATA_DIR / "code_change_covered_test.csv"
GENERIC_COVERAGE_HISTORY_METRIC_FILE = GENERIC_COVERAGE_DATA_DIR / "history_metric.csv"
GENERIC_COVERAGE_CHANGED_FILE = GENERIC_COVERAGE_CHANGE_METHOD_COVERED_TEST_FILE  # GENERIC_COVERAGE_CHANGE_METHOD_COVERED_TEST_FILE 的别名
GENERIC_COVERAGE_CHANGED_METRIC_FILE = GENERIC_COVERAGE_DATA_DIR / "change_metric.csv"
GENERIC_COVERAGE_PERFORMANCE_CSV_PATH = PERFORMANCE_CSV_FILE  # 使用共享路径
GENERIC_COVERAGE_RUNTIME_CSV_PATH = RUNTIME_CSV_FILE  # 使用共享路径
GENERIC_COVERAGE_TEST_LIST_FILE = BMK_TEST_LIST_FILE  # 使用共享路径：指向 data/testlist/tests.txt
GENERIC_COVERAGE_TEST_EXECUTION_FILE = TEST_EXECUTION_FILE  # 使用共享路径
GENERIC_COVERAGE_TEST_COVERAGE_FILE = TEST_COVERED_CODE_CHANGES_FILE  # 使用共享路径
GENERIC_COVERAGE_FUNCTIONS_JSON_FILE = FUNCTIONS_JSON_FILE  # 使用共享路径
GENERIC_COVERAGE_FUNCTIONS_COVERAGE_JSON_FILE = FUNCTIONS_COVERAGE_JSON_FILE  # 使用共享路径
GENERIC_COVERAGE_GCOV_PREFIX_STRIP = 2  # GCOV 路径前缀剥离数量
GENERIC_COVERAGE_SERVICE_EXECUTABLE_PATH = None  # 服务可执行文件路径
GENERIC_COVERAGE_SERVICE_ADMIN_PATH = None  # 服务管理工具路径
GENERIC_COVERAGE_SERVICE_DATA_DIR = None  # 服务数据目录路径
GENERIC_COVERAGE_SERVICE_SOCKET_PATH = None  # 服务套接字路径
GENERIC_COVERAGE_SERVICE_STARTUP_TIMEOUT = 30  # 服务启动超时时间（秒）
GENERIC_COVERAGE_SERVICE_SHUTDOWN_TIMEOUT = 120  # 服务关闭超时时间（秒）
GENERIC_COVERAGE_TEST_USERS = "2"  # 测试并发用户数
GENERIC_COVERAGE_TEST_DURATION = "30"  # 测试持续时间（秒）
GENERIC_COVERAGE_PERFORMANCE_OUTPUT_PATTERNS = {
    'throughput': None,  # 吞吐量输出模式
    'latency': None,  # 延迟输出模式
    'fairness': None,  # 公平性输出模式
}
GENERIC_COVERAGE_BUILD_COMMANDS = {
    'configure': None,  # 配置命令
    'compile': None,  # 编译命令
}
GENERIC_COVERAGE_COVERAGE_C_FLAGS = "-g -pg -finstrument-functions --coverage"  # C 语言覆盖率编译标志
GENERIC_COVERAGE_COVERAGE_CXX_FLAGS = "-g -pg -finstrument-functions --coverage"  # C++ 语言覆盖率编译标志

# 注意：BUILD_DIR、TEST_DIR 和 PERFORMANCE_TEST_SCRIPT_DIR 是用户定义的
# 不要在此处自动创建它们 - 用户应在项目设置中手动创建
# 仅确保数据目录存在
_ensure_dir_exists(GENERIC_COVERAGE_PERFORMANCE_CSV_PATH.parent, "通用覆盖率性能数据目录")

GENERIC_CHANGE_DATA_DIR = _SCRIPTS_DATA / "change"  # 使用共享数据目录
# 向后兼容别名
CHANGE_DATA_DIR = GENERIC_CHANGE_DATA_DIR

# ========== 覆盖率配置（MySQL 特定） ==========
# 统一数据目录 - 使用 _RESULT_DATA 存储所有覆盖率/变更数据
COVERAGE_DATA_DIR = _RESULT_DATA  # 覆盖率数据目录
COVERAGE_PERFJIT_DIR = _PERFJIT_ROOT  # PerfJIT 项目根目录
COVERAGE_MYSQL_REPO = GENERIC_COVERAGE_REPO_PATH  # MySQL 仓库路径
# MySQL 构建/测试目录 - 这些是系统特定的，应根据环境配置
COVERAGE_MYSQL_DIR = Path('/')  # 可通过环境变量覆盖
COVERAGE_MYSQL_BUILD_DIR = Path('/mysql')  # 可通过环境变量覆盖
COVERAGE_MYSQL_TEST_DIR = Path('/mysql/mysql-build1')  # 可通过环境变量覆盖
COVERAGE_ANALYSIS_COMMIT = "444b2ea7afebf9f6c3d356154b71abfd0ea95b23"  # 分析提交哈希

# 覆盖率文件路径 - 使用 Path / 操作符
COVERAGE_INDIVIDUAL_TEST_COVERAGE_FILE = COVERAGE_DATA_DIR / "file_func_covered_test.json"  # 单个测试覆盖率文件
COVERAGE_COMMIT_CHANGE_FILE = COVERAGE_DATA_DIR / "code_change.csv"  # 提交变更文件
COVERAGE_CHANGE_METHOD_COVERED_TEST_FILE = COVERAGE_DATA_DIR / "code_change_covered_test.csv"  # 变更方法覆盖测试文件
COVERAGE_HISTORY_METRIC_FILE = COVERAGE_DATA_DIR / "hadoop_history_metric.csv"  # 历史指标文件
COVERAGE_CHANGED_FILE = COVERAGE_CHANGE_METHOD_COVERED_TEST_FILE  # COVERAGE_CHANGE_METHOD_COVERED_TEST_FILE 的别名
COVERAGE_CHANGED_METRIC_FILE = COVERAGE_DATA_DIR / "hadoop_change_metric.csv"  # 变更指标文件
COVERAGE_METRIC_FILENAME = COVERAGE_HISTORY_METRIC_FILE  # COVERAGE_HISTORY_METRIC_FILE 的别名
COVERAGE_EXPERIENCE_FILENAME = COVERAGE_DATA_DIR / "metric" / "experience.csv"  # 经验指标文件
COVERAGE_ISSUE_FILENAME = COVERAGE_DATA_DIR / "metric" / "jira-issue.csv"  # 问题文件
COVERAGE_COMPLEXITY_FILENAME = COVERAGE_DATA_DIR / "metric" / "complexity.csv"  # 复杂度文件
COVERAGE_RUNTIME_CSV_PATH = RUNTIME_CSV_FILE  # 使用共享路径（遗留的 MySQL 特定脚本）
COVERAGE_PERFORMANCE_CSV_PATH = COVERAGE_DATA_DIR / "perf_data" / "perfcounter.csv"  # 遗留的 MySQL 特定文件

COVERAGE_CHANGE_METRIC_HEADER = ["commit", "parent_commit", "impacted_test", "NS", "ND", "NF", "Entropy", "LA", "LD", "LT", "SOL", "NTM", "FN", "NDEV", "AGE", "EXP", "REXP", "Complexity", "if_add", "if_del", "if_chg", "elseif_add", "elseif_del", "elseif_chg", "else_add", "else_del", "else_chg", "for_add", "for_del", "for_chg", "while_add", "while_del", "while_chg", "do_add", "do_del", "do_chg", "break_add", "break_del", "break_chg", "continue_add", "continue_del", "continue_chg", "label_add", "label_del", "label_chg", "    switch_add", "switch_del", "switch_chg", "case_add", "case_del", "case_chg", "default_add", "default_del", "default_chg", "assert_add", "assert_del", "assert_chg", "return_add", "return_del", "return_chg", "try_add", "try_del", "try_chg", "catch_add", "catch_del", "catch_chg", "throw_add", "throw_del", "throw_chg", "throws_add", "throws_del", "throws_chg", "finally_add", "finally_del", "finally_chg", "final_add", "final_del", "final_chg", "static_add", "static_del", "static_chg", "synchronized_add", "synchronized_del", "synchronized_chg", "condition_add", "condition_del", "condition_chg", "loop_add", "loop_del", "loop_chg", "expVariable_add", "expVariable_del", "expVariable_chg", "expParameter_add", "expParameter_del", "expParameter_chg", "externalCall_add", "externalCall_del", "externalCall_chg"]
COVERAGE_METRIC_HEADER = []
COVERAGE_BASIC_TYPE = set(['boolean', 'byte', 'char', 'short', 'Short', 'int', 'Int', 'long', 'Long', 'float', 'Float', 'double', 'Double', 'String'])

# 覆盖率模块的向后兼容别名（字符串格式以保持兼容性）
data_dir = str(COVERAGE_DATA_DIR)  # 数据目录
mysql_test_dir = str(COVERAGE_MYSQL_TEST_DIR)  # MySQL 测试目录
mysql_repo = str(COVERAGE_MYSQL_REPO)  # MySQL 仓库路径
mysql_build_dir = str(COVERAGE_MYSQL_BUILD_DIR)  # MySQL 构建目录
mysql_dir = str(COVERAGE_MYSQL_DIR)  # MySQL 目录
perfJIT_dir = str(COVERAGE_PERFJIT_DIR)  # PerfJIT 目录
individual_test_coverage_file = str(COVERAGE_INDIVIDUAL_TEST_COVERAGE_FILE)  # 单个测试覆盖率文件
analysis_commit = COVERAGE_ANALYSIS_COMMIT  # 分析提交
commit_change_file = str(COVERAGE_COMMIT_CHANGE_FILE)  # 提交变更文件
change_method_covered_test_file = str(COVERAGE_CHANGE_METHOD_COVERED_TEST_FILE)  # 变更方法覆盖测试文件
history_metric_file = str(COVERAGE_HISTORY_METRIC_FILE)  # 历史指标文件
changed_file = str(COVERAGE_CHANGED_FILE)  # 变更文件
changed_metric_file = str(COVERAGE_CHANGED_METRIC_FILE)  # 变更指标文件
change_metric_header = COVERAGE_CHANGE_METRIC_HEADER  # 变更指标表头

# SrcML 目录 - 可通过环境变量配置
COVERAGE_SRCML_DIR = Path(os.environ.get("SRCML_DIR", str(COVERAGE_DATA_DIR / "srcml")))
srcml_dir = str(COVERAGE_SRCML_DIR)  # SrcML 目录
# srcml namespace
srcml_ns = { "src": "http://www.srcML.org/srcML/src" }
# FIXME: SrcML 遗留常量
unitStart = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?> <unit xmlns="http://www.srcML.org/srcML/src" revision="0.9.5" language="Java">'
unitEnd = '</unit>'

metric_header = COVERAGE_METRIC_HEADER  # 指标表头
metric_filename = str(COVERAGE_METRIC_FILENAME)  # 指标文件名
experience_filename = str(COVERAGE_EXPERIENCE_FILENAME)  # 经验文件名
issue_filename = str(COVERAGE_ISSUE_FILENAME)  # 问题文件名
complexityFilename = str(COVERAGE_COMPLEXITY_FILENAME)  # 复杂度文件名
runtime_csv_path = str(COVERAGE_RUNTIME_CSV_PATH)  # 运行时 CSV 路径
performance_csv_path = str(COVERAGE_PERFORMANCE_CSV_PATH)  # 性能 CSV 路径
basic_type = COVERAGE_BASIC_TYPE  # 基本类型

# external function call name definition
info = 'log.info'
warn = 'log.warn'
debug = 'log.debug'
error = 'log.error'
trace = 'log.trace'
fatal = 'log.fatal'

# ========== 变更配置（MySQL 特定） ==========
# 统一：使用与覆盖率相同的数据目录
CHANGE_DATA_DIR = COVERAGE_DATA_DIR  # 与 COVERAGE_DATA_DIR 统一
CHANGE_PERFJIT_DIR = COVERAGE_PERFJIT_DIR  # PerfJIT 目录
CHANGE_MYSQL_REPO = COVERAGE_MYSQL_REPO  # MySQL 仓库
CHANGE_MYSQL_DIR = COVERAGE_MYSQL_DIR  # MySQL 目录
CHANGE_MYSQL_BUILD_DIR = COVERAGE_MYSQL_BUILD_DIR  # MySQL 构建目录
CHANGE_ANALYSIS_COMMIT = COVERAGE_ANALYSIS_COMMIT  # 分析提交

# 变更文件路径 - 与覆盖率统一
CHANGE_INDIVIDUAL_TEST_COVERAGE_FILE = COVERAGE_INDIVIDUAL_TEST_COVERAGE_FILE  # 单个测试覆盖率文件
CHANGE_COMMIT_CHANGE_FILE = COVERAGE_COMMIT_CHANGE_FILE  # 提交变更文件
CHANGE_CHANGE_FUNCTION_COVERED_TEST_FILE = COVERAGE_CHANGE_METHOD_COVERED_TEST_FILE  # 变更函数覆盖测试文件
CHANGE_HISTORY_METRIC_FILE = COVERAGE_HISTORY_METRIC_FILE  # 历史指标文件
CHANGE_CHANGED_FILE = COVERAGE_CHANGED_FILE  # 变更文件
CHANGE_CHANGED_METRIC_FILE = COVERAGE_CHANGED_METRIC_FILE  # 变更指标文件
CHANGE_METRIC_FILENAME = COVERAGE_METRIC_FILENAME  # 指标文件名
CHANGE_EXPERIENCE_FILENAME = COVERAGE_EXPERIENCE_FILENAME  # 经验文件名
CHANGE_ISSUE_FILENAME = COVERAGE_ISSUE_FILENAME  # 问题文件名
CHANGE_COMPLEXITY_FILENAME = COVERAGE_COMPLEXITY_FILENAME  # 复杂度文件名
CHANGE_RUNTIME_CSV_PATH = COVERAGE_RUNTIME_CSV_PATH  # 运行时 CSV 路径
CHANGE_PERFORMANCE_CSV_PATH = COVERAGE_PERFORMANCE_CSV_PATH  # 性能 CSV 路径
CHANGE_CHANGE_METRIC_HEADER = COVERAGE_CHANGE_METRIC_HEADER  # 变更指标表头
CHANGE_METRIC_HEADER = COVERAGE_METRIC_HEADER  # 指标表头
CHANGE_BASIC_TYPE = COVERAGE_BASIC_TYPE  # 基本类型

# ========== 静态检测配置 ==========

#STATICDETECT_REPO_PATH = _CURRENT_DIR / 'staticdetect' / 'repo'  # 源代码仓库路径（静态检测）
STATICDETECT_REPO_PATH = COVERAGE_MYSQL_REPO  # 源代码仓库路径（静态检测）
STATICDETECT_TARGET_DIR = _CURRENT_DIR / 'staticdetect' / 'target'  # 目标目录（待检测文件）
STATICDETECT_RESULT_DIR = _CURRENT_DIR / 'staticdetect' / 'result'  # 结果目录
STATICDETECT_STATICMETRIC_DIR = STATIC_DETECTION_CSV_FILE.parent  # 使用共享目录
STATICDETECT_COMMIT_LIST_FILE = _SCRIPTS_DATA / 'commithash' / 'commit.txt'  # 提交列表文件
STATICDETECT_CSV_OUTPUT_FILE = STATIC_DETECTION_CSV_FILE  # 使用共享路径
STATICDETECT_DETECTION_RESULTS_FILE = STATICDETECT_STATICMETRIC_DIR / 'detection_results.jsonl'  # 检测结果文件（JSONL 格式）
STATICDETECT_CALL_GRAPH_FILE = STATICDETECT_STATICMETRIC_DIR / 'call_graph.txt'  # 调用图文件
STATICDETECT_FUNCTION_POSITIONS_FILE = STATICDETECT_STATICMETRIC_DIR / 'function_positions.jsonl'  # 函数位置映射文件（JSONL 格式）

# 确保目录存在
_ensure_dir_exists(STATICDETECT_RESULT_DIR, "静态检测结果目录")
_ensure_dir_exists(STATICDETECT_STATICMETRIC_DIR, "静态检测指标目录")
_ensure_dir_exists(STATICDETECT_TARGET_DIR, "静态检测目标目录")

# 静态检测模块的向后兼容别名（字符串格式）
# 注意：静态检测脚本应直接导入 STATICDETECT_* 常量
# 向后兼容：保留旧名称（已废弃，建议使用 STATICDETECT_REPO_PATH）
STATICDETECT_MYSQL_REPO_PATH = STATICDETECT_REPO_PATH  # 已废弃，使用 STATICDETECT_REPO_PATH
repo_path = str(STATICDETECT_REPO_PATH)
mysql_repo_path = str(STATICDETECT_REPO_PATH)  # 向后兼容别名
target_dir = str(STATICDETECT_TARGET_DIR)
staticdetect_result_dir = str(STATICDETECT_RESULT_DIR)
commit_list_file = str(STATICDETECT_COMMIT_LIST_FILE)
staticmetric_dir = str(STATICDETECT_STATICMETRIC_DIR)
csv_output_file = str(STATICDETECT_CSV_OUTPUT_FILE)
detection_results_file = str(STATICDETECT_DETECTION_RESULTS_FILE)
call_graph_file = str(STATICDETECT_CALL_GRAPH_FILE)
function_positions_file = str(STATICDETECT_FUNCTION_POSITIONS_FILE)


# ========== 推荐配置 ==========
RECOMMEND_RESULT_DIR = _CURRENT_DIR / 'recommend' / 'result'  # 推荐结果目录
RECOMMEND_BMK_RUNTIME_DIR = RECOMMEND_RESULT_DIR / 'bmkruntime'  # 基准测试运行时目录
RECOMMEND_SQL_PERFORMANCE_FILE = PERFORMANCE_CSV_FILE  # 使用共享路径
RECOMMEND_STATIC_DETECTION_FILE = STATIC_DETECTION_CSV_FILE  # 使用共享路径
RECOMMEND_BMK_COMMIT_METRICS_FILE = BMK_COMMIT_METRICS_FILE  # 使用共享路径
RECOMMEND_BMK_FILE = BMK_TEST_LIST_FILE  # 使用共享路径
RECOMMEND_BMK_BASELINE_RUNTIME_FILE = RECOMMEND_BMK_RUNTIME_DIR / 'bmk_baseline_runtime.csv'  # 基准测试基线运行时文件

# 确保目录存在
_ensure_dir_exists(RECOMMEND_RESULT_DIR, "推荐结果目录")
_ensure_dir_exists(RECOMMEND_BMK_RUNTIME_DIR, "基准测试运行时目录")

# 推荐模块的向后兼容别名（字符串格式）
# 为了 recommend/models.py 兼容性 - 使用 result_dir 作为 RECOMMEND_RESULT_DIR 的别名
result_dir = str(RECOMMEND_RESULT_DIR)  # 推荐模块的主要别名
bmk_baseline_runtime_file = str(RECOMMEND_BMK_BASELINE_RUNTIME_FILE)
sql_performance_file = str(RECOMMEND_SQL_PERFORMANCE_FILE)
static_detection_file = str(RECOMMEND_STATIC_DETECTION_FILE)
bmk_commit_metrics_file = str(RECOMMEND_BMK_COMMIT_METRICS_FILE)
bmk_file = str(RECOMMEND_BMK_FILE)


# ========== 模型配置 ==========
MODEL_RESULTS_DIR = _CURRENT_DIR / 'model' / 'result'  # 模型结果目录
MODEL_STATICMETRIC_DIR = _SCRIPTS_DATA / 'staticmetric'  # 静态指标目录
MODEL_METRICS_FILE = BMK_COMMIT_METRICS_FILE  # 使用共享路径
MODEL_PERFORMANCE_FILE = PERFORMANCE_CSV_FILE  # 性能文件（直接使用 performance.csv，而不是 regression 文件）
MODEL_STATIC_DETECTION_FILE = STATIC_DETECTION_CSV_FILE  # 使用共享路径
MODEL_STATIC_DETECTION_FILE_CUMULATIVE = MODEL_STATICMETRIC_DIR / 'static_detection_summary_cumulative.csv'  # 累积静态检测摘要
MODEL_STATIC_DETECTION_FILE_YUAN = MODEL_STATICMETRIC_DIR / 'static_detection_summary_yuan.csv'  # Yuan 静态检测摘要
MODEL_STATIC_DETECTION_FILE_YUAN_CUMULATIVE = MODEL_STATICMETRIC_DIR / 'static_detection_summary_yuan_cumulative.csv'  # Yuan 累积静态检测摘要
MODEL_RESULTS_FEATURE_IMPORTANCE = MODEL_RESULTS_DIR / 'detailed_feature_importance_analysis.png'  # 详细特征重要性分析图
MODEL_RESULTS_FEATURE_SCORES = MODEL_RESULTS_DIR / 'comprehensive_feature_scores.csv'  # 综合特征分数
MODEL_RESULTS_COMPARISON = MODEL_RESULTS_DIR / 'feature_comparison_results.csv'  # 特征比较结果
MODEL_RESULTS_OPTIMIZED_FEATURES = MODEL_RESULTS_DIR / 'comprehensive_optimized_features.txt'  # 综合优化特征
MODEL_RESULTS_FINAL_MODEL = MODEL_RESULTS_DIR / 'final_model_results_max_performance.csv'  # 最终模型结果（最大性能）
MODEL_RESULTS_PREDICTION = MODEL_RESULTS_DIR / 'regression_prediction_results.csv'  # 预测集的风险退化预测值
MODEL_RESULTS_FEATURE_ANALYSIS = MODEL_RESULTS_DIR / 'feature_importance_analysis.png'  # 特征重要性分析图
MODEL_RESULTS_FEATURE_SCORES_SIMPLE = MODEL_RESULTS_DIR / 'feature_scores.csv'  # 特征分数（简化版）
MODEL_RESULTS_SELECTION_SUMMARY = MODEL_RESULTS_DIR / 'feature_selection_summary.csv'  # 特征选择摘要
MODEL_RESULTS_OPTIMIZED_FEATURES_SIMPLE = MODEL_RESULTS_DIR / 'optimized_features.txt'  # 优化特征（简化版）

# 待预测 commit 列表（--use 时未指定 commithash 则取此文件最后一行的 commit）
TO_PREDICT_COMMITS_FILE = _SCRIPTS_DATA / 'commithash' / 'to_predict_commits.txt'

# 模型保存路径（用于 --build 和 --use 模式）
MODEL_SAVED_MODEL_DIR = MODEL_RESULTS_DIR / 'saved_models'  # 保存的模型目录
MODEL_SAVED_MODEL_FILE = MODEL_SAVED_MODEL_DIR / 'randomforest_model.pkl'  # 随机森林模型文件
RECOMMEND_SAVED_MODEL_DIR = RECOMMEND_RESULT_DIR / 'saved_models'  # 推荐模型保存目录
RECOMMEND_SAVED_MODEL_FILE = RECOMMEND_SAVED_MODEL_DIR / 'recommend_model.pkl'  # 推荐模型文件

# 确保目录存在
_ensure_dir_exists(MODEL_RESULTS_DIR, "模型结果目录")
_ensure_dir_exists(MODEL_SAVED_MODEL_DIR, "模型保存目录")
_ensure_dir_exists(RECOMMEND_SAVED_MODEL_DIR, "推荐模型保存目录")

# 模型模块的向后兼容别名（字符串格式）
results_dir = str(MODEL_RESULTS_DIR)
metrics_file = str(MODEL_METRICS_FILE)
performance_file = str(MODEL_PERFORMANCE_FILE)
static_detection_file_cumulative = str(MODEL_STATIC_DETECTION_FILE_CUMULATIVE)
static_detection_file_yuan = str(MODEL_STATIC_DETECTION_FILE_YUAN)
static_detection_file_yuan_cumulative = str(MODEL_STATIC_DETECTION_FILE_YUAN_CUMULATIVE)
results_feature_importance = str(MODEL_RESULTS_FEATURE_IMPORTANCE)
results_feature_scores = str(MODEL_RESULTS_FEATURE_SCORES)
results_comparison = str(MODEL_RESULTS_COMPARISON)
results_optimized_features = str(MODEL_RESULTS_OPTIMIZED_FEATURES)
results_final_model = str(MODEL_RESULTS_FINAL_MODEL)
results_prediction = str(MODEL_RESULTS_PREDICTION)
results_feature_analysis = str(MODEL_RESULTS_FEATURE_ANALYSIS)
results_feature_scores_simple = str(MODEL_RESULTS_FEATURE_SCORES_SIMPLE)
results_selection_summary = str(MODEL_RESULTS_SELECTION_SUMMARY)
results_optimized_features_simple = str(MODEL_RESULTS_OPTIMIZED_FEATURES_SIMPLE)


# ========== LLM 配置 ==========
LLM_DATA_DIR = _ROOT_DIR / 'data'  # LLM 数据目录
LLM_RESULT_DIR = _CURRENT_DIR / 'llm' / 'result'  # LLM 结果目录
LLM_LOG_DIR = _CURRENT_DIR / 'llm'  # LLM 日志目录
LLM_REPO_PATH = _ROOT_DIR / 'src' / 'python' / 'staticdetect' / 'mysql-server'  # LLM 仓库路径
LLM_COMMIT_FILE = LLM_DATA_DIR / 'bmk_commit.txt'  # LLM 提交文件
LLM_CODE_CHANGES_FILE = LLM_DATA_DIR / 'mysql_code_changes.json'  # LLM 代码变更文件
LLM_BMK_FILE = LLM_DATA_DIR / 'bmk.txt'  # LLM 基准测试文件
LLM_LOG_FILE = LLM_LOG_DIR / 'llm_test_recommendation.log'  # LLM 测试推荐日志文件

# 确保目录存在
_ensure_dir_exists(LLM_RESULT_DIR, "LLM结果目录")
_ensure_dir_exists(LLM_LOG_DIR, "LLM日志目录")

# LLM 模块的向后兼容别名（字符串格式）
data_dir_llm = str(LLM_DATA_DIR)
log_dir = str(LLM_LOG_DIR)
commit_file = str(LLM_COMMIT_FILE)
code_changes_file = str(LLM_CODE_CHANGES_FILE)
bmk_file_llm = str(LLM_BMK_FILE)
repo_path_llm = str(LLM_REPO_PATH)
log_file = str(LLM_LOG_FILE)


# ========== 评估配置 ==========
EVALUATE_RESULT_DIR = _CURRENT_DIR / 'evaluate' / 'result'  # 评估结果目录
EVALUATE_LLM_RESULT_DIR = _CURRENT_DIR / 'llm' / 'result'  # LLM 结果目录（评估用）
EVALUATE_RECOMMEND_RESULT_DIR = _CURRENT_DIR / 'recommend' / 'result'  # 推荐结果目录（评估用）
EVALUATE_PERFORMANCE_FILE = PERFORMANCE_CSV_FILE  # 使用共享路径
EVALUATE_BMK_FILE = BMK_TEST_LIST_FILE  # 使用共享路径

# 确保目录存在
_ensure_dir_exists(EVALUATE_RESULT_DIR, "评估结果目录")

# 评估模块的向后兼容别名（字符串格式）
evaluate_result_dir = str(EVALUATE_RESULT_DIR)
llm_result_dir = str(EVALUATE_LLM_RESULT_DIR)
recommend_result_dir = str(EVALUATE_RECOMMEND_RESULT_DIR)


# ========== 监控配置 ==========
MONITOR_TEST_SCRIPT_DIR = _PERFJIT_ROOT / 'test'  # 监控测试脚本目录
MONITOR_DATA_DIR = _RESULT_DATA  # 监控数据目录
MONITOR_CSV_OUTPUT_FILE = MONITOR_DATA_DIR / 'mysql_test_cpu_mem.csv'  # 监控 CSV 输出文件
MONITOR_MYSQL_TEST_DIR = COVERAGE_MYSQL_TEST_DIR  # MySQL 测试目录（监控用）

# 确保目录存在
_ensure_dir_exists(MONITOR_TEST_SCRIPT_DIR, "监控测试脚本目录")

# 监控模块的向后兼容别名（字符串格式）
# 注意：这些会覆盖覆盖率模块中的 data_dir 和 mysql_test_dir
monitor_script_dir = str(MONITOR_TEST_SCRIPT_DIR)
monitor_csv_output = str(MONITOR_CSV_OUTPUT_FILE)
monitor_data_dir = str(MONITOR_DATA_DIR)
monitor_mysql_test_dir = str(MONITOR_MYSQL_TEST_DIR)
monitor_output_script_dir = str(MONITOR_TEST_SCRIPT_DIR)


# ========== 通用指标配置 ==========
# 通用指标模块使用的输入文件路径
GENERIC_METRIC_CODE_CHANGE_FILE = CODE_CHANGE_FILE  # 输入：来自 change 模块的代码变更文件（code_changes.json）
GENERIC_METRIC_RUNTIME_STATUS_FILE = _SCRIPTS_DATA / "runtime_status.json"  # 运行时状态跟踪文件

# ========== 指标配置（遗留） ==========
# 这些用于从 coverage/Constant 导入的 metric/ 脚本
hadoop_repo = str(COVERAGE_MYSQL_REPO)  # 遗留别名
bug_report_commit_path = str(COVERAGE_DATA_DIR / "bug_report_commit.txt")  # Bug 报告提交路径
COVERAGE_CHANGED_METRIC_FILE = _SCRIPTS_DATA / "change_metric.csv"  # 指标输出文件（遗留名称）
