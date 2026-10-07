"""
Generic extractor for commit hashes from a coverage JSON file.

Adapted from extractcommit.py:
- removes hard-coded /perfJIT paths and mysql-specific naming

Usage:
    python extractcommit_generic.py \\
        --input /path/to/tests_cover_functions.json \\
        --output /path/to/commits.txt
"""

import json
import argparse
import os
import sys
from pathlib import Path

# Add scripts directory to path for centralized Constant
_SCRIPTS_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, _SCRIPTS_DIR)
from cpp.scripts.Constant import COMMIT_LIST_FILE, TEST_EXECUTION_FILE


def parse_args():
    parser = argparse.ArgumentParser(description="Generic commit list extractor")
    parser.add_argument("--input", default=None, help="Input JSON file with commit_hash entries (default: use shared TEST_EXECUTION_FILE)")
    parser.add_argument("--output", default=None, help="Output text file to write commit hashes (default: use shared COMMIT_LIST_FILE)")
    return parser.parse_args()


def main():
    args = parse_args()
    # Use shared paths if not specified
    input_file = Path(args.input) if args.input else TEST_EXECUTION_FILE
    output_file = Path(args.output) if args.output else COMMIT_LIST_FILE
    
    input_file = str(input_file)
    output_file = str(output_file)

    if not os.path.isfile(input_file):
        print(f"错误: 输入文件不存在: {input_file}")
        return

    with open(input_file, "r", encoding="utf-8") as f:
        data = json.load(f)

    commits = []
    for item in data:
        commit_hash = item.get("commit_hash")
        if commit_hash:
            commits.append(commit_hash)

    os.makedirs(os.path.dirname(output_file), exist_ok=True)
    with open(output_file, "w", encoding="utf-8") as out_f:
        for ch in commits:
            out_f.write(ch + "\n")



def entry_point():
    """Entry function for extracting commit hashes from coverage JSON."""
    return main()


if __name__ == "__main__":
    main()


