import subprocess
import json
import os
from src.python.metric.Constant import DATA_DIR


def run_git_command(repo_path):
    # 执行 git 命令
    result = subprocess.run(
        ["git", "log", "--grep=fix", "--grep=bug", "--format=%H %s"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        cwd=repo_path
    )
    if result.returncode != 0:
        print(f"Error executing git command: {result.stderr}")
        return None
    return result.stdout

def parse_git_log(git_log):
    commits = []
    for line in git_log.strip().split("\n"):
        if line:
            commit_hash, commit_message = line.split(" ", 1)
            commits.append({
                "commit_hash": commit_hash,
                "commit_message": commit_message
            })
    return commits

def save_to_json(data, filename):
    # 检查目标路径是否是目录
    if os.path.isdir(filename):
        raise ValueError(f"The path '{filename}' is a directory. Please provide a valid file path.")
    
    # 确保目录存在
    os.makedirs(os.path.dirname(filename), exist_ok=True)
    
    # 保存 JSON 文件
    with open(filename, 'w') as json_file:
        json.dump(data, json_file, indent=4)

def extractBugReportJsonFromCommit(repo_path):
    # 定义 JSON 文件路径
    repo_name = os.path.basename(repo_path.rstrip('/'))
    bug_report_commit_path = os.path.join(DATA_DIR, f'{repo_name}_bug_report.json')
    
    git_log = run_git_command(repo_path)
    if git_log:
        commits = parse_git_log(git_log)
        save_to_json(commits, bug_report_commit_path)
        print(f"Git log saved to {bug_report_commit_path}")
    else:
        with open(bug_report_commit_path, 'w') as json_file:
            json.dump({}, json_file, indent=4)
        print(f"Git log saved to {bug_report_commit_path}, this repo has no commits")

if __name__ == "__main__":
    from src.python.metric.Constant import hadoop_repo as repo_path
    
    extractBugReportJsonFromCommit(repo_path)
