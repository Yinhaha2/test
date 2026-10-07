import os
import sys
from typing import Dict
import git
from pydriller import Repository
import subprocess
import json
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[3]))

from src.python.metric.Constant import COMMIT_LEVEL_CODE_FILE_CHANGE_DIR, PROJECT_ROOT_PATH


def is_git_repo(path):
    """检查给定路径是否是一个 Git 仓库"""
    try:
        _ = git.Repo(path).git_dir
        return True
    except git.InvalidGitRepositoryError:
        return False


def process_all_repos(base_dir, num_commits=20000000):
    """
    遍历 base_dir 下的所有一级子目录，对每个 Git 仓库执行 find_code_change 操作
    :param base_dir: 包含多个 Git 仓库的目录
    :param num_commits: 每个仓库要处理的最近提交数量
    """
    for dir_name in os.listdir(base_dir):
        repo_path = os.path.join(base_dir, dir_name)
        if os.path.isdir(repo_path) and is_git_repo(repo_path):
            print(f"Processing repository: {repo_path}")
            recent_commits = get_recent_commits(repo_path, num_commits)
            change_store_file = f"{dir_name}_code_changes.json"
            find_code_change(repo_path=repo_path, analysis_commit=recent_commits, change_store_file=change_store_file)


def get_recent_commits(repo_path, num_commits=20000000):
    """
    获取最近的提交
    :param repo_path: 仓库路径
    :param num_commits: 要获取的提交数量
    :return: 提交哈希列表
    """
    command = ["git", "-C", repo_path, "log", f"-{num_commits}", "--pretty=format:%H"]
    result = subprocess.run(command, stdout=subprocess.PIPE, text=True)
    commits = result.stdout.strip().split('\n')
    return [commit for commit in commits if commit]


def find_code_change(repo_path, analysis_commit=None, change_store_file=None,need_repo_path=False):
    """
    Find code change in each commit in the repo or a specific commit
    :param repo_path: 仓库路径
    :param analysis_commit: 要分析的提交列表
    :param change_store_file: 保存更改信息的文件名
    """
    print(f"Analyzing repository: {repo_path}")
    commit_changes = []

    try:
        if analysis_commit is None:
            repo = Repository(repo_path, order='reverse', only_modifications_with_file_types=['.java'])
        else:
            repo = Repository(repo_path, order='reverse', only_modifications_with_file_types=['.java'], only_commits=analysis_commit)

        for commit in repo.traverse_commits():
            print(f"Processing commit: {commit.hash}")

            if not commit.parents:
                print(f"Commit {commit.hash} has no parent. Skipping this commit.")
                continue

            commit_item: Dict = {
                "commit_hash": commit.hash,
                "parent_commit": commit.parents[0] if commit.parents else "",
            }
            modify_methods = []

            for modify in commit.modified_files:
                if not modify.filename or "Test" in modify.filename or not modify.filename.endswith('.java'):
                    continue

                try:
                    change_methods = modify.changed_methods
                    for change_method in change_methods:
                        if not change_method:
                            continue

                        method_name = change_method.name
                        final_method_name = method_name.split("::")[-1] if "::" in method_name else method_name

                        modify_method_item = {
                            "new_file_path": modify.new_path or "",
                            "old_file_path": modify.old_path or "",
                            "change_file_name": modify.filename,
                            "method_start_line": str(change_method.start_line),
                            "method_end_line": str(change_method.end_line),
                            "method_name": method_name,
                            "final_method_name": final_method_name,
                        }
                        modify_methods.append(modify_method_item)
                except Exception as e:
                    print(f"Error analyzing methods in {modify.filename} in commit {commit.hash}: {e}")
                    continue

            if not modify_methods:
                continue

            commit_item["modify_files_methods"] = modify_methods
            if need_repo_path:
                commit_item["repo_path"]=repo_path
            commit_changes.append(commit_item)
            print(f"Commit {commit.hash} processed successfully.")

            # 如果分析的是特定的提交列表，处理到最后一个提交时停止
            if analysis_commit and commit.hash == analysis_commit[-1]:
                break

        # 保存修改信息到文件
        if change_store_file:
            os.makedirs(COMMIT_LEVEL_CODE_FILE_CHANGE_DIR, exist_ok=True)
            save_path = os.path.join(COMMIT_LEVEL_CODE_FILE_CHANGE_DIR, change_store_file)
            with open(save_path, "w") as f:
                json.dump(commit_changes, f, ensure_ascii=False, indent=4)
            print(f"Changes saved to {save_path}")

    except Exception as e:
        print(f"Unexpected error during repository analysis: {e}")

    return commit_changes


# 示例用法
if __name__ == "__main__":
    base_directory = os.path.join(PROJECT_ROOT_PATH, "target")  # 替换为你的仓库目录路径
    process_all_repos(base_directory)
