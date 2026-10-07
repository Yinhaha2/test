import subprocess
import json
import os
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[3]))

from cpp.scripts.Constant import hadoop_repo as repo_path, bug_report_commit_path


def run_git_command():
    # 执行 git 命令
    result = subprocess.run(
        ["git", "log", "--grep=fix", "--grep=bug", "--format=%H %s"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        cwd=repo_path
    )
    print(result)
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
    with open(filename, 'w') as json_file:
        json.dump(data, json_file, indent=4)


def extractBugReportJsonFromCommit():
    git_log = run_git_command()
    print(git_log)
    if git_log:
        commits = parse_git_log(git_log)
        save_to_json(commits, bug_report_commit_path)
        print("Git log saved to git_log.json")
    else:
        with open(bug_report_commit_path, 'w') as json_file:
            json.dump({}, json_file, indent=4)
        print("Git log saved to git_log.json,this repo has no commits")


if __name__ == "__main__":
    extractBugReportJsonFromCommit()