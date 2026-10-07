"""
Generic metric extraction driver.

Adapted from extractMetric.py:
- accepts a base directory of repositories (monorepo or multiple projects)
- reuses existing extract* helpers and Constant.data_dir config

Usage:
    python extractMetric.py [--repo /path/to/repo]

If --repo is not given, defaults to GENERIC_COVERAGE_REPO_PATH in Constant.py.
"""
import sys
import json
import os
import argparse

from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[4]))

from cpp.scripts.metric.extractDiffusion import extract_diffusion
from cpp.scripts.metric.extractEntropy import extract_entropy
from cpp.scripts.metric.extractSize import extract_size, extract_SOL
from cpp.scripts.metric.extractCodeLevelMetric import extract_code_metric
from cpp.scripts.metric.extractHistory import extract_history
from cpp.scripts.metric.extractExperience import extract_experience
from cpp.scripts.metric.extractComplexity import extract_complexity_cpp
from cpp.scripts.metric.extractPurpose import extract_purpose_offline       
from cpp.scripts.Constant import (
    _PERFJIT_ROOT,
    BMK_COMMIT_METRICS_FILE,
    GENERIC_METRIC_CODE_CHANGE_FILE as code_change_file,
    GENERIC_COVERAGE_REPO_PATH,
)


def process_all_repos(base_dir):
    """Traverse all first-level subdirectories under base_dir and extract metrics."""
    for dir_name in os.listdir(base_dir):
        repo_path = os.path.join(base_dir, dir_name)
        if not os.path.isdir(repo_path):
            continue
        extract(repo_path)


def entry_point(repo_path=None):
    """
    Entry function for metric extraction.
    
    Args:
        repo_path: Path to repository (if None, uses command line args)
    """
    if repo_path is None:
        if len(sys.argv) > 1:
            repo_path = sys.argv[1]
        else:
            repo_path = os.getcwd()
    return extract(repo_path)


def extract(repo_path):
    repo_name = os.path.basename(repo_path.rstrip('/'))
    os.makedirs(BMK_COMMIT_METRICS_FILE.parent, exist_ok=True)
    metric_file_path = BMK_COMMIT_METRICS_FILE
    
    # 使用共享的代码变更文件（通用文件名 code_changes.json，与项目名称解耦）
    # 此文件由 findCodeChange.py 生成，位于 scripts/data/change/code_changes.json
    code_change_path = code_change_file
    
    if not os.path.exists(code_change_path):
        print(f"错误: 代码变更文件不存在: {code_change_path}")
        print(f"请先运行 findCodeChange.py 生成代码变更文件")
        return

    with open(code_change_path, 'r') as f:
        changed_data = json.load(f)

    # 检查输出文件是否已存在，决定是否写入表头
    file_exists = os.path.exists(metric_file_path)
    file_size = os.path.getsize(metric_file_path) if file_exists else 0
    
    # 使用 'w' 模式重新创建文件，或 'a' 模式追加（如果文件已有数据）
    file_mode = 'w' if not file_exists or file_size == 0 else 'a'
    
    with open(metric_file_path, file_mode) as metric_file:
        # 只在文件不存在或为空时写入表头
        if file_mode == 'w':
            change_metric_header = [
                "commit", "parent_commit", "NS", "ND", "NF", "Entropy", "LA", "LD", "SOL",
                "NTM", "FN", "NDEV", "AGE", "EXP", "REXP", "Complexity", "FANIN", "FANOUT",
                "if_add", "if_del", "if_chg", "elseif_add", "elseif_del", "elseif_chg",
                "else_add", "else_del", "else_chg", "for_add", "for_del", "for_chg",
                "while_add", "while_del", "while_chg", "do_add", "do_del", "do_chg",
                "break_add", "break_del", "break_chg", "continue_add", "continue_del",
                "continue_chg", "label_add", "label_del", "label_chg", "switch_add",
                "switch_del", "switch_chg", "case_add", "case_del", "case_chg",
                "default_add", "default_del", "default_chg", "assert_add", "assert_del",
                "assert_chg", "return_add", "return_del", "return_chg", "try_add", "try_del",
                "try_chg", "catch_add", "catch_del", "catch_chg", "throw_add", "throw_del",
                "throw_chg", "throws_add", "throws_del", "throws_chg", "finally_add",
                "finally_del", "finally_chg", "final_add", "final_del", "final_chg",
                "static_add", "static_del", "static_chg", "synchronized_add",
                "synchronized_del", "synchronized_chg", "condition_add", "condition_del",
                "condition_chg", "loop_add", "loop_del", "loop_chg", "expVariable_add",
                "expVariable_del", "expVariable_chg", "expParameter_add", "expParameter_del",
                "expParameter_chg", "externalCall_add", "externalCall_del", "externalCall_chg"
            ]
            metric_file.write(','.join(change_metric_header) + '\n')

        issue_purpose_dict = extract_purpose_offline()
        
        processed_count = 0
        skipped_count = 0
        
        for index, commit in enumerate(changed_data):
            commit_hash = commit['commit_hash']
            
            if not commit['parent_commit']:
                skipped_count += 1
                continue
            
            try:
                current_commit = commit['commit_hash']
                parent_commit = commit['parent_commit']
                file_methods = commit.get('modify_files_methods', [])
                
                metrics = []
                metrics.extend([current_commit, parent_commit])
                
                diffusion = extract_diffusion([current_commit, file_methods])
                metrics.extend(map(str, diffusion))
                
                entropy = extract_entropy([repo_path, current_commit, parent_commit])
                metrics.append(str(entropy))
                
                size_metrics = extract_size([repo_path, current_commit, parent_commit, file_methods])
                metrics.extend(map(str, size_metrics))
                
                class_size = extract_SOL([repo_path, current_commit, file_methods])
                metrics.extend(map(str, class_size))
                
                purpose = 0
                if issue_purpose_dict.get(current_commit) is not None:
                    purpose = 1
                metrics.append(str(purpose))
                
                history = extract_history(repo_path, current_commit, parent_commit, file_methods)
                metrics.extend(map(str, history))
                
                experience = extract_experience(repo_path, current_commit, parent_commit, file_methods)
                metrics.extend(map(str, experience))
                
                complexity = extract_complexity_cpp(repo_path, current_commit, parent_commit, file_methods)
                metrics.extend(map(str, complexity))
                
                code_entity = extract_code_metric([repo_path, current_commit, parent_commit, file_methods])
                metrics.extend(map(str, code_entity))
                
                metric_file.write(','.join(metrics) + '\n')
                metric_file.flush()  # 确保数据立即写入
                processed_count += 1
            except Exception as e:
                skipped_count += 1
                continue


def parse_args():
    parser = argparse.ArgumentParser(
        description=f"提取 commit 级代码变更指标，输出到 {BMK_COMMIT_METRICS_FILE.relative_to(_PERFJIT_ROOT)}",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  # 使用 Constant.py 中配置的仓库路径
  python extractMetric.py

  # 显式指定仓库路径
  python extractMetric.py --repo /path/to/mysql-server
        """
    )
    parser.add_argument(
        "--repo",
        default=str(GENERIC_COVERAGE_REPO_PATH),
        help="Git 仓库路径（默认：使用 Constant.py 中的 GENERIC_COVERAGE_REPO_PATH）"
    )
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    extract(os.path.abspath(args.repo))
