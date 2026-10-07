import json
import os
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[3]))

from cpp.scripts.Constant import (
    data_dir, 
    COMMIT_CHANGE_FILE
)


def get_commit_change_functions(function_coverage_file=None):
    commit_change_file = COMMIT_CHANGE_FILE
    with open(commit_change_file) as json_file:
        commits_changes = json.load(json_file)

    with open(os.path.join(data_dir, function_coverage_file)) as json_file:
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
            changed_function_information = changed_function_label + ':' + str(
                commit_change['function_start_line']) + ':' + str(commit_change['function_end_line'])

            for item in function_execution_list:
                for value in item['function_execution']:
                    function_name = value['file_path'] + ':' + value['function_name']
                    if function_name == changed_function_label:
                        function_execution_set.add(item['test_case'] + ':' + changed_function_information)

        test_case_to_functions = {}
        for item in function_execution_set:
            parts = item.split(':')
            test_case = parts[0]
            file_path = parts[1]
            function_name = parts[2]
            start_line = parts[3]
            end_line = parts[4]

            # 生成结构化函数信息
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

            if test_case not in test_case_to_functions:
                test_case_to_functions[test_case] = [method_info]
            else:
                test_case_to_functions[test_case].append(method_info)

        for test_case, function_list in test_case_to_functions.items():
            tests_cover_functions_lists.append({
                'commit_hash': commit,
                'parent_commit': parent_commit,
                'test_case': test_case,
                'modify_files_methods': function_list
            })

    store_file = os.path.join(data_dir, 'bmk_test_covered_code_changes.json')

    with open(store_file, 'w') as f:
        json.dump(tests_cover_functions_lists, f, indent=2)


get_commit_change_functions(
    function_coverage_file="bmk_test_execution.json"
)

