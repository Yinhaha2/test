import os
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[3]))

from cpp.scripts.Constant import bug_report_commit_path
from cpp.scripts.metric.extractBugCommit import extractBugReportJsonFromCommit
import json

def extract_purpose_offline():
    extractBugReportJsonFromCommit()

    with open(bug_report_commit_path, 'r') as json_file:
        data = json.load(json_file)
    hash_table = {}
    for commit in data:
        commit_hash = commit["commit_hash"]
        commit_message = commit["commit_message"]
        hash_table[commit_hash] = commit_message
    return hash_table


