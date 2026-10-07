"""
Generic BMK Commit Metric Extractor (MySQL-decoupled).

Adapted from bmk_commit_extractor.py:
- All paths are configurable (no hard-coded MySQL / perfJIT locations).

Usage example:
    python bmk_commit_extractor.py \\
        --repo /path/to/repo \\
        --data-dir /path/to/data \\
        --out-dir /path/to/output \\
        --commit-list /path/to/commit_list.txt
"""

import os
import sys
import argparse

# Add parent scripts directory to path for original bmk_commit_extractor
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '../../metric'))
from bmk_commit_extractor import BMKCommitMetricExtractor


def parse_args():
    parser = argparse.ArgumentParser(description="Generic BMK Commit Metric Extractor")
    parser.add_argument("--repo", required=True, help="Path to target repository (e.g., any C/C++ project)")
    parser.add_argument("--data-dir", required=True, help="Path to data directory for reading/writing metrics")
    parser.add_argument("--out-dir", required=True, help="Path to output directory for commit metrics")
    parser.add_argument("--commit-list", required=True, help="Path to commit list file (one hash per line)")
    parser.add_argument("--output-file", default=None, help="Optional explicit output CSV path")
    return parser.parse_args()


def main():
    args = parse_args()

    repo_path = os.path.abspath(args.repo)
    data_dir = os.path.abspath(args.data_dir)
    out_dir = os.path.abspath(args.out_dir)
    commit_list_file = os.path.abspath(args.commit_list)

    if not os.path.isdir(repo_path):
        print(f"错误: 仓库路径不存在: {repo_path}")
        sys.exit(1)
    if not os.path.isfile(commit_list_file):
        print(f"错误: commit 列表文件不存在: {commit_list_file}")
        sys.exit(1)

    os.makedirs(out_dir, exist_ok=True)

    extractor = BMKCommitMetricExtractor(repo_path, data_dir, out_dir)

    output_file = args.output_file
    if not output_file:
        output_file = os.path.join(out_dir, "bmk_commit_metrics_generic.csv")

    success_count, failed_count = extractor.batch_extract(commit_list_file, output_file)

    print(f"\n提取完成:")
    print(f"成功: {success_count} 个 commits")
    print(f"失败: {failed_count} 个 commits")
    print(f"结果保存到: {output_file}")


def entry_point():
    """Entry function for BMK commit metric extraction."""
    return main()


if __name__ == "__main__":
    main()


