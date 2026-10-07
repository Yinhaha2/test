import subprocess
import math
import os
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[3]))


def entropy(change_list):
    """
    extract entropy
    input: triple
    output: entropy
    format: utilize the cmd git diff
    0	4	src/java/org/apache/cassandra/cql3/statements/ModificationStatement.java
    0	54	test/unit/org/apache/cassandra/cql3/validation/operations/DeleteTest.java
    1	52	test/unit/org/apache/cassandra/cql3/validation/operations/UpdateTest.java
    add del filename
    """
    sum_change = sum(change_list)
    # print sum_change
    entropy_value = 0.0
    for change in change_list:
        if sum_change==0:
            probability=0
        else:
            probability = float(change)/sum_change
        if probability == 0:
            continue
        entropy_value += ((-probability)*math.log(probability, 2))
    return entropy_value#计算信息熵


def extract_entropy(args):
    hadoop_repo = args[0]
    current_commit = args[1]
    parent_commit = args[2]

    runtime_dir = os.getcwd()  # 获取当前路径
    os.chdir(hadoop_repo)
    #sh.cd(hadoop_repo)
    diff_cmd = "git diff %s %s --numstat | grep java$" % (current_commit, parent_commit)
    # 执行 git diff 命令
    diffs = subprocess.getoutput(diff_cmd).strip()
    
    # 如果 diff 输出为空，直接返回 0
    if not diffs:
        print(f"No differences found between {current_commit} and {parent_commit}")
        return "0.0"

    diff_list = diffs.split('\n')  # 按行分割
    change_list = []
    
    for diff in diff_list:
        # 检查 diff 行是否合法
        parts = diff.split('\t')
        if len(parts) < 3 or not parts[0].isdigit() or not parts[1].isdigit():
            print(f"Skipping invalid diff line: {diff}")
            continue  # 跳过无效行

        # 提取新增和删除行数
        add_change = int(parts[0])
        del_change = int(parts[1])
        change_list.append(add_change + del_change)
    
    # 如果没有有效的变更，直接返回 0
    if not change_list:
        print("No valid changes found for entropy calculation.")
        return "0.0"
    
    # 计算信息熵
    entropy_value = entropy(change_list)

    #sh.cd(runtime_dir)  # 切换回原路径
    os.chdir(runtime_dir)
    return str(entropy_value)
