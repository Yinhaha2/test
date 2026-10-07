"""
提取代码变更信息。

用法：
    python findCodeChange.py \
        [--repo 待检测git代码仓库本地路径] \
        [--from-commit 起始提交哈希] \
        [--branch 分支名称] \
        [--num-commits 提取最新N个commit]

注意：
    - 如果不提供 --repo，将使用 Constant.py 中配置的 GENERIC_COVERAGE_REPO_PATH
    - 如果不提供 --from-commit，将使用 Constant.py 中配置的 COMMIT_CHANGE_FROM_COMMIT
    - 如果不提供 --branch，将使用 Constant.py 中配置的 COMMIT_CHANGE_TARGET_BRANCH
    - --num-commits 与 --from-commit 互斥，不可同时使用
"""

import os
import sys
import argparse
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[4]))

import json

from cpp.scripts.Constant import (
    CODE_CHANGE_FILE,
    COMMIT_LIST_FILE,
    GENERIC_COVERAGE_REPO_PATH,
    COMMIT_CHANGE_FROM_COMMIT,
    COMMIT_CHANGE_TARGET_BRANCH,
)
from cpp.scripts.change.findCodeChange import find_code_change


def write_commit_list(code_change_file, commit_list_file):
    """从 code change JSON 中提取 commit hash，写入 COMMIT_LIST_FILE。"""
    try:
        with open(code_change_file, 'r', encoding='utf-8') as f:
            changes = json.load(f)
        hashes = [entry['commit_hash'] for entry in changes if 'commit_hash' in entry]
        os.makedirs(os.path.dirname(commit_list_file), exist_ok=True)
        with open(commit_list_file, 'w', encoding='utf-8') as f:
            f.write('\n'.join(hashes))
        print(f"已将 {len(hashes)} 个 commit hash 写入: {commit_list_file}")
    except Exception as e:
        print(f"写入 commit list 时发生错误: {e}")


def main(repo_path, from_commit=None, target_branch=None, num_commits=None):
    if not os.path.isdir(repo_path):
        print(f"错误: 仓库路径不存在: {repo_path}")
        return

    find_code_change(
        repo_path=repo_path,
        from_commit=from_commit,
        target_branch=target_branch,
        output_file_path=CODE_CHANGE_FILE,
        copy_files_for_static_detection=False,
        num_commits=num_commits,
    )
    write_commit_list(CODE_CHANGE_FILE, str(COMMIT_LIST_FILE))


def entry_point(repo_path, from_commit=None, target_branch=None, num_commits=None):
    """Entry function for code change analysis."""
    return main(
        repo_path=repo_path,
        from_commit=from_commit,
        target_branch=target_branch,
        num_commits=num_commits,
    )


def parse_args():
    parser = argparse.ArgumentParser(
        description="Commit code change finder",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  # 使用 Constant.py 中的默认配置
  python findCodeChange.py

  # 指定自定义仓库路径
  python findCodeChange.py --repo /path/to/repo

  # 只提取最新 10 个 commit 的变更
  python findCodeChange.py --repo /path/to/repo --branch main --num-commits 10

  # 使用 from-commit 指定起始提交
  python findCodeChange.py --repo /path/to/repo --branch main --from-commit abc123
        """
    )
    parser.add_argument(
        "--repo",
        default=None,
        help="Path to target git repository (default: use GENERIC_COVERAGE_REPO_PATH from Constant.py)"
    )
    parser.add_argument(
        "--branch",
        default=None,
        help="Optional branch name to analyze (default: use COMMIT_CHANGE_TARGET_BRANCH from Constant.py)"
    )
    commit_range_group = parser.add_mutually_exclusive_group()
    commit_range_group.add_argument(
        "--from-commit",
        default=None,
        help="Starting commit hash; analyze from this commit to HEAD (default: use COMMIT_CHANGE_FROM_COMMIT from Constant.py)"
    )
    commit_range_group.add_argument(
        "--num-commits",
        type=int,
        default=None,
        metavar="N",
        help="Only analyze the latest N commits (mutually exclusive with --from-commit)"
    )
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    
    # 使用命令行参数，如果未提供则使用 Constant.py 中的配置
    repo_path = args.repo
    if repo_path is None:
        repo_path = str(GENERIC_COVERAGE_REPO_PATH)
    else:
        repo_path = os.path.abspath(repo_path)
    
    # --from-commit 与 --num-commits 互斥：指定了 --num-commits 则不使用 COMMIT_CHANGE_FROM_COMMIT 默认值
    if args.num_commits is not None:
        from_commit = None
    else:
        from_commit = args.from_commit if args.from_commit else COMMIT_CHANGE_FROM_COMMIT
    target_branch = args.branch if args.branch else COMMIT_CHANGE_TARGET_BRANCH

    main(
        repo_path=repo_path,
        from_commit=from_commit if from_commit else None,
        target_branch=target_branch if target_branch else None,
        num_commits=args.num_commits,
    )