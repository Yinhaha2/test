import json
import sys
import os
from pathlib import Path

# Add scripts directory to path for centralized Constant
_SCRIPTS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _SCRIPTS_DIR)
from cpp.scripts.Constant import _SCRIPTS_DATA

# Use shared paths from Constant
# Note: bmk_test_execution.json is not in shared paths, using data directory
input_file = str(_SCRIPTS_DATA / 'bmk_test_execution.json')
output_file = str(_SCRIPTS_DATA / 'used_test_cases.txt')

# Read JSON data from file
with open(input_file, 'r') as file:
    data = json.load(file)

# Extract unique test cases
test_cases = set()
for item in data:
    test_cases.add(item["test_case"])
    for func in item["function_execution"]:
        test_cases.add(func["test_case"])

# Write to a text file
with open(output_file, "w") as f:
    for test_case in test_cases:
        f.write(test_case + "\n")
