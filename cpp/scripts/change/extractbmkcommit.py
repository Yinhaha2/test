import json
import os
import sys
from pathlib import Path

# Add scripts directory to path for centralized Constant
_SCRIPTS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _SCRIPTS_DIR)
from cpp.scripts.Constant import BMK_TEST_COVERED_CODE_CHANGES_FILE, _SCRIPTS_DATA

# Use shared paths from Constant
input_file = str(BMK_TEST_COVERED_CODE_CHANGES_FILE)
output_file = str(_SCRIPTS_DATA / 'bmk_commit.txt')

with open(input_file, "r") as f:
    data = json.load(f)

seen = set()
unique_commits = []

for item in data:
    commit_hash = item.get("commit_hash")
    if commit_hash and commit_hash not in seen:
        seen.add(commit_hash)             # 标记为已见
        unique_commits.append(commit_hash)  # 按顺序保留第一次出现的 commit_hash

with open(output_file, "w") as f:
    for commit in unique_commits:
        f.write(commit + "\n")
    f.flush()
    os.fsync(f.fileno())

print(f"共提取 {len(unique_commits)} 个唯一 commit_hash，写入文件 {output_file}")
