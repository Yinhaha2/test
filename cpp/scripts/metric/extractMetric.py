import os
import sys
import json
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[3]))

from cpp.scripts.metric.extractDiffusion import extract_diffusion
from cpp.scripts.metric.extractEntropy import extract_entropy
from cpp.scripts.metric.extractSize import extract_size, extract_SOL
from cpp.scripts.metric.extractCodeLevelMetric import extract_code_metric
from cpp.scripts.metric.extractHistory import extract_history
from cpp.scripts.metric.extractExperience import extract_experience
from cpp.scripts.metric.extractComplexity import extract_complexity_cpp
from cpp.scripts.metric.extractPurpose import extract_purpose_offline
from cpp.scripts.Constant import data_dir


def process_all_repos(base_dir):
    # 获取 base_dir 下的一级目录
    for dir_name in os.listdir(base_dir):
        repo_path = os.path.join(base_dir, dir_name)
        extract(repo_path)

def extract(repo_path):
    repo_name = os.path.basename(repo_path.rstrip('/'))
    metric_dir = data_dir + '/metric'
    metric_file_path = os.path.join(metric_dir, f"{repo_name}_metrics.csv")
    
    with open(data_dir + 'change/' + repo_name + '_code_changes.json', 'r') as f:
        changed_data = json.load(f)
    #print(changed_data)
    isNew = True
    repo_runtime_status = data_dir+repo_name+'_runtime_status.json'
    if not os.path.exists(repo_runtime_status):
        with open(repo_runtime_status, 'w') as file:
            json.dump({
                "commit_index": 0,
                "commit_hash": ""
            }, file)
        commit_index = 0
        commit_hash = ""
    else:
        with open(repo_runtime_status, 'r') as file:
            status = json.load(file)
            commit_index = status['commit_index']
            commit_hash = status['commit_hash']
        changed_data = changed_data[commit_index:]
        if changed_data and changed_data[0]['commit_hash'] == commit_hash:
            print(f"Start from index:{commit_index}, commit_hash:{commit_hash}")
            isNew = False
    
    with open(metric_file_path, 'a') as metric_file:
        if isNew:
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
        #print(repo_path)
        issue_purpose_dict = extract_purpose_offline()
        
        for index, commit in enumerate(changed_data):
            print("BEGIN PROCESS")
            commit_index = index
            commit_hash = commit['commit_hash']
            with open(repo_runtime_status, 'w') as file:
                json.dump({"commit_index": commit_index, "commit_hash": commit_hash}, file)
            
            print(f"Commit Hash: {commit_hash}")
            print(f"Parent Commit: {commit['parent_commit']}")
            if not commit['parent_commit']:
                print(f"Commit {commit['commit_hash']} has no parent. Skipping diff calculation.")
                continue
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


if __name__ == "__main__":
    print("process_all_repos('/mysql-server')")
    # process_all_repos('/mysql-server')
