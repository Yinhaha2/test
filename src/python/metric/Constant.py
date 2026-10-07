import os


# 项目工程目录
PROJECT_ROOT_PATH = os.path.abspath(
    os.path.join(
        os.path.dirname(__file__), 
        '..', '..', '..'
    )
) # /root/new_perf/perf/perfjit

# 自定义目录 - 仅在unix系统下使用
REPOS_PATH = "/root/new_perf/repo"
DATA_DIR = os.path.join(PROJECT_ROOT_PATH, 'data')
PREDICT_TARGET_REPOS_DIR = os.path.join(REPOS_PATH, "target")
STATIC_CHECK_DIR = os.path.join(PROJECT_ROOT_PATH, "static_check")

# srcml namespace
SRCML_NS = { "src": "http://www.srcML.org/srcML/src" }
unitStart = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?> <unit xmlns="http://www.srcML.org/srcML/src" revision="0.9.5" language="Java">'
unitEnd = '</unit>'

SRCML_TEMPLATE = os.path.join(DATA_DIR, 'template', 'template.xml')

# global repo_name
repo_name='repo'
# def set_repo_name(new_name):
#     global repo_name
#     repo_name = new_name
# directory for project

COMMIT_LEVEL_CODE_FILE_CHANGE_DIR = os.path.join(DATA_DIR, "change") # data_dir+'/change/'
COMMIT_LEVEL_METRIC_FILE_DIR = os.path.join(DATA_DIR, "metric") # data_dir+'/metric/'
PREDICT_SINGLE_COMMIT_DIR = os.path.join(DATA_DIR, "single_predict_result") # '/root/new_perf/perf/perfjit/data/single_predict_result/'

REPO_CODE_CHANGE_NAME = f'{repo_name}_code_change.json'
BUG_REPORT_COMMIT_PATH = os.path.join(DATA_DIR, f'{repo_name}_bug_report.json')
REPO_RUNTIME_STATUS = os.path.join(DATA_DIR, f'{repo_name}_runtime_status.json')
# individual test coverage report
individual_test_coverage_file = os.path.join(DATA_DIR, "file_func_covered_test.json")
DESIGNITE_PATH = os.path.join(PROJECT_ROOT_PATH, 'tools', 'DesigniteJavaCommunity.jar')

DESIGNITE_TEMP_FILEPATH = os.path.join(DATA_DIR, 'temp')

# changed commit
analysis_commit = "444b2ea7afebf9f6c3d356154b71abfd0ea95b23" # "8e675d93df4f5e28757ff9d5a84c52e919d2f7b9"
commit_change_file = os.path.join(DATA_DIR, f"{repo_name}_code_change.csv")
change_method_covered_test_file = os.path.join(DATA_DIR, f"{repo_name}_code_change_covered_test.csv")

# files for metrics
HISTORY_METRIC_FILE = os.path.join(DATA_DIR, f"{repo_name}_history_metric.csv")
NOW_METRIC_FILE = os.path.join(DATA_DIR, f"{repo_name}_now_metric.csv")
changed_file = os.path.join(DATA_DIR, "code_change_covered_test.csv")
CHANGED_METRIC_FILE = os.path.join(DATA_DIR, "mall_change_metric.csv")

# commit change metrics header
change_metric_header = [
    "commit", "parent_commit", "impacted_test", 
    "NS", "ND", "NF", "Entropy", "LA", "LD", "LT", 
    "SOL", "NTM", "FN", "NDEV", "AGE", "EXP", "REXP", 
    "Complexity", "if_add", "if_del", "if_chg", 
    "elseif_add", "elseif_del", "elseif_chg", "else_add", 
    "else_del", "else_chg", "for_add", "for_del", 
    "for_chg", "while_add", "while_del", "while_chg", 
    "do_add", "do_del", "do_chg", "break_add", "break_del", 
    "break_chg", "continue_add", "continue_del", "continue_chg", 
    "label_add", "label_del", "label_chg", "switch_add", 
    "switch_del", "switch_chg", "case_add", "case_del", "case_chg", 
    "default_add", "default_del", "default_chg", "assert_add", 
    "assert_del", "assert_chg", "return_add", "return_del", "return_chg", 
    "try_add", "try_del", "try_chg", "catch_add", "catch_del", 
    "catch_chg", "throw_add", "throw_del", "throw_chg", "throws_add", 
    "throws_del", "throws_chg", "finally_add", "finally_del", "finally_chg", 
    "final_add", "final_del", "final_chg", "static_add", "static_del", 
    "static_chg", "synchronized_add", "synchronized_del", "synchronized_chg", 
    "condition_add", "condition_del", "condition_chg", "loop_add", "loop_del", 
    "loop_chg", "expVariable_add", "expVariable_del", "expVariable_chg", 
    "expParameter_add", "expParameter_del", "expParameter_chg", 
    "externalCall_add", "externalCall_del", "externalCall_chg"
]

# srcml path
SRCML_DIR = os.path.join(DATA_DIR, 'srcml')

# metric save file
metric_header = []
metric_filename = os.path.join(DATA_DIR, "hadoop_history_metric.csv")
experience_filename = os.path.join(COMMIT_LEVEL_METRIC_FILE_DIR, "experience.csv")    # read the developer experience
issue_filename = os.path.join(COMMIT_LEVEL_METRIC_FILE_DIR, "jira-issue.csv")         # for purpose
complexityFilename = os.path.join(COMMIT_LEVEL_METRIC_FILE_DIR, "complexity.csv")

# Hadoop 相关数据文件路径
hadoop_repo = '/root/new_perf/repo'
hadoop_understand_udb = os.path.join(hadoop_repo, "hadoop.udb")     # hadoop understand database
hadoop_understand_csv = os.path.join(hadoop_repo, "hadoop.csv")     # hadoop understand metrics csv file

# performance metric label files
runtime_csv_path = os.path.join(DATA_DIR, "perf_data", "runtime.csv")
performance_csv_path = os.path.join(DATA_DIR, "perf_data", "perfcounter.csv")

# basic java type include the String type
basic_type = set(
    [
        'boolean', 'byte', 'char', 
        'short', 'Short', 'int', 
        'Int', 'long', 'Long', 
        'float', 'Float', 'double', 
        'Double', 'String'
    ]
)

# external function call name definition
info = 'log.info'
warn = 'log.warn'
debug = 'log.debug'
error = 'log.error'
trace = 'log.trace'
fatal = 'log.fatal'
