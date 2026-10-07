"""
Generic mapping from code changes to covered tests (unit / integration).

Adapted from commitChangeCoveredTest.py:
- uses generic Constant for data_dir (no MySQL naming)
- does not hard-code mysql-specific filenames

Usage:
    python commitChangeCoveredTest_generic.py \\
        --change-file code_changes.json \\
        --coverage-file test_execution.json \\
        --output test_covered_code_changes.json
"""

import json
import os
import argparse
import sys
from pathlib import Path
# Add scripts directory to path for centralized Constant
_SCRIPTS_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, _SCRIPTS_DIR)
from cpp.scripts.Constant import CHANGE_DATA_DIR, CODE_CHANGE_FILE, TEST_EXECUTION_FILE, TEST_COVERED_CODE_CHANGES_FILE


def parse_args():
    parser = argparse.ArgumentParser(description="Generic code-change to test-case mapper")
    parser.add_argument("--change-file", default=None, help="Code changes JSON file (default: use shared CODE_CHANGE_FILE)")
    parser.add_argument("--coverage-file", default=None, help="Function coverage JSON file (default: use shared TEST_EXECUTION_FILE)")
    parser.add_argument("--output", default=None, help="Output JSON file name (default: use shared TEST_COVERED_CODE_CHANGES_FILE)")
    return parser.parse_args()


def get_commit_change_functions(change_path: str, coverage_path: str, store_path: str):
    with open(change_path, encoding="utf-8") as json_file:
        commits_changes = json.load(json_file)

    with open(coverage_path, encoding="utf-8") as json_file:
        function_execution_list = json.load(json_file)

    tests_cover_functions_lists = []

    for commit_changes in commits_changes:
        function_execution_set = set()
        commit = commit_changes['commit_hash']
        parent_commit = commit_changes['parent_commit']

        for commit_change in commit_changes['commit_changes']:
            file_path = commit_change['change_file_path']
            changed_function_name = commit_change['function_name']
            changed_function_label = file_path + ":" + changed_function_name
            changed_function_information = (
                changed_function_label + ':' +
                str(commit_change['function_start_line']) + ':' +
                str(commit_change['function_end_line'])
            )

            for item in function_execution_list:
                for value in item['function_execution']:
                    function_name = value['file_path'] + ':' + value['function_name']
                    if function_name == changed_function_label:
                        testspec = item['test_case'] + ':' + changed_function_information
                        function_execution_set.add(testspec)

        test_case_to_functions = {}
        for item in function_execution_set:
            parts = item.split(':')
            test_case = parts[0]
            file_path = parts[1]
            function_name = parts[2]
            start_line = parts[3]
            end_line = parts[4]

            file_name = os.path.basename(file_path)
            method_info = {
                "new_file_path": file_path,
                "old_file_path": file_path,
                "change_file_name": file_name,
                "method_start_line": start_line,
                "method_end_line": end_line,
                "method_name": f"{file_name}::{function_name}",
                "final_method_name": function_name
            }

            test_case_to_functions.setdefault(test_case, []).append(method_info)

        for test_case, function_list in test_case_to_functions.items():
            tests_cover_functions_lists.append({
                'commit_hash': commit,
                'parent_commit': parent_commit,
                'test_case': test_case,
                'modify_files_methods': function_list
            })

    with open(store_path, 'w', encoding="utf-8") as f:
        json.dump(tests_cover_functions_lists, f, indent=2)


def main():
    args = parse_args()
    # Use shared paths if not specified
    change_path = Path(args.change_file) if args.change_file else CODE_CHANGE_FILE
    coverage_path = Path(args.coverage_file) if args.coverage_file else TEST_EXECUTION_FILE
    output_path = Path(args.output) if args.output else TEST_COVERED_CODE_CHANGES_FILE


    get_commit_change_functions(str(change_path), str(coverage_path), str(output_path))
    print("生成完成。")


def entry_point():
    """Entry function for mapping code changes to covered tests."""
    return main()


if __name__ == "__main__":
    main()


