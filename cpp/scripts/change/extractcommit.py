import json
import sys
import os
from pathlib import Path

# Add scripts directory to path for centralized Constant
_SCRIPTS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _SCRIPTS_DIR)
from cpp.scripts.Constant import TEST_EXECUTION_FILE, COMMIT_LIST_FILE

# Use shared paths from Constant
input_file = str(TEST_EXECUTION_FILE)
output_file = str(COMMIT_LIST_FILE)

# 读取 JSON 数据
with open(input_file, "r") as f:
    data = json.load(f)

# 提取 commit_hash 并写入到 txt 文件中
with open(output_file, "w") as out_f:
    for item in data:
        commit_hash = item.get("commit_hash")
        if commit_hash:
            out_f.write(commit_hash + "\n")

print(f"共提取 {len(data)} 个 commit_hash，写入文件 {output_file}")
