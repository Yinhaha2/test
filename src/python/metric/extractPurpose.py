from src.python.metric.Constant import DATA_DIR
from src.python.metric.extractBugCommit import extractBugReportJsonFromCommit
import json
import os


def extract_purpose_offline(repo_path):
    extractBugReportJsonFromCommit(repo_path)
    repo_name = os.path.basename(repo_path.rstrip('/'))
    bug_report_commit_path = os.path.join(DATA_DIR, f'{repo_name}_bug_report.json')
    with open(bug_report_commit_path, 'r') as json_file:
        data = json.load(json_file)
    hash_table = {}
    for commit in data:
        commit_hash = commit["commit_hash"]
        commit_message = commit["commit_message"]
        hash_table[commit_hash] = commit_message
    return hash_table


