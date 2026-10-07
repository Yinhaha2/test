import subprocess
import time
import os
from datetime import datetime

def extract_history(hadoop_repo, current_commit, parent_commit, file_methods):
    runtime_dir = os.getcwd()
    os.chdir(hadoop_repo)

    num_devs = 0
    time_list = []

    for class_method in file_methods:
        class_path = class_method['new_file_path']

        # Get list of commits that modified the file between parent and current
        log_cmd = f"git log --pretty='%ae|%ci' {parent_commit}..{current_commit} -- {class_path}"
        log_output = subprocess.getoutput(log_cmd)

        devs = set()
        times = []

        for line in log_output.split('\n'):
            if '|' in line:
                email, time_str = line.split('|', 1)
                devs.add(email.strip())
                try:
                    commit_time = datetime.strptime(time_str.strip(), "%Y-%m-%d %H:%M:%S %z")
                    times.append(commit_time.timestamp())
                except ValueError:
                    try:
                        commit_time = datetime.strptime(time_str.strip(), "%Y-%m-%d %H:%M:%S.%f %z")
                        times.append(commit_time.timestamp())
                    except ValueError:
                        print(f"无法解析时间格式: {time_str}")

        num_devs += len(devs)
        time_list.extend(times)

    os.chdir(runtime_dir)

    if not time_list:
        average_time = 0
    else:
        average_time = sum(time_list) / len(time_list)

    return [str(num_devs), str(average_time)]