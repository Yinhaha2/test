import collections
import os
import sys
from scipy import stats
import re
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[3]))


def extract_runtime(runtime_csv_path=None):
    """
    preprocess the merge_runtime.csv, transform to runtime.csv
    Input : runtime.csv
    Output: runtime class label
    data:
    commit_test_runtime_dict dict
    key : commit + test
    value : 10 runtime
    """
    with open(runtime_csv_path, 'r') as f:
        runtime_raw_data = f.readlines()#读取整行

        commit_test_runtime_dict = collections.OrderedDict()#创建一个有序字典
        odd_even_number = 1  # odd is child commit, even is parent commit

        for runtime_raw_line in runtime_raw_data:#如果该行以字符串“Total”开头，则表示该行包含运行时信息。该函数提取运行时值并将其转换为秒。
            if runtime_raw_line.startswith('Total'):  # runtime raw data
                splits = runtime_raw_line.split(' ')
                runtime = splits[2]
                runtime_unit = splits[3].replace("\n", "")
                # second time unit
                if runtime_unit == 'Seconds':
                    runtime = float(runtime)
                # minute time unit
                else:
                    # minute = int(runtime.split('.')[0]) * 60
                    # second = int(runtime.split('.')[1])
                    runtime = float(runtime) * 60
                if odd_even_number % 2 == 0:  # child commit
                    commit_test_runtime_dict[child_key][0].append(runtime)#然后将提取的运行时附加到 commit_test_runtime_dict 中的适当列表
                else:                         # parent commit
                    commit_test_runtime_dict[child_key][1].append(runtime)

            else:  # commit test line
                if odd_even_number % 2 == 1:  # child commit
                    odd_even_number += 1
                    child_key = runtime_raw_line
                    if commit_test_runtime_dict.get(child_key) is None:
                        commit_test_runtime_dict[child_key] = [[], []]
                else:  # parent commit
                    parent_key = runtime_raw_line
                    if parent_key == child_key:  # the consecutive commit and test are the same
                        odd_even_number += 1
                    else:   # one commit compile fail, the current commit is child commit for next one
                        del commit_test_runtime_dict[child_key]
                        child_key = parent_key
                        commit_test_runtime_dict[child_key] = [[], []]

        for key, value in commit_test_runtime_dict.iteritems():
            child_commit_runtime_data = commit_test_runtime_dict[key][0]
            parent_commit_runtime_data = commit_test_runtime_dict[key][1]
            u, p_value = stats.mannwhitneyu(child_commit_runtime_data, parent_commit_runtime_data)#执行 Mann-Whitney U 检验以确定两次提交之间的运行时差异是否具有统计显着性
            if p_value < 0.05:
                print(1)
            else:
                print(0)


def extract_performance(performance_csv_path=None):
    """
    preprocess the performance counter, transform to performance.csv
    Input : perfcounter.csv
    Output:
    data:
    commit_test_performance_dict dict
    key : commit + test
    value : 10 performance
    """
    with open(performance_csv_path, 'r') as f:
        performance_raw_data = f.readlines()

        commit_test_user_dict = collections.OrderedDict()
        commit_test_mem_dict = collections.OrderedDict()
        commit_test_read_dict = collections.OrderedDict()
        commit_test_write_dict = collections.OrderedDict()

        odd_even_number = 1  # odd is child commit, even is parent commit

        for performance_raw_line in performance_raw_data:
            if performance_raw_line.startswith('p'):  # performance raw data

                if performance_raw_line[0:9] == 'pcputimes':
                    re_cpu = re.match(r'^pcputimes\(user=(.*),\ssystem=(.*),\schildren_user', performance_raw_line)
                    cpu_user = re_cpu.group(1)
                    commit_test_user_dict[child_key][odd_even_number % 2].append(cpu_user)
                if performance_raw_line[0:8] == 'pfullmem':
                    re_mem = re.match(r'^pfullmem.*\suss=(.*),\spss', performance_raw_line)
                    mem_pss = re_mem.group(1)
                    commit_test_mem_dict[child_key][odd_even_number % 2].append(mem_pss)
                if performance_raw_line[0:3] == 'pio':
                    re_io = re.match(r'^pio\(read_count=(.*),\swrite_count=(.*),\sread_bytes', performance_raw_line)
                    io_read_count = re_io.group(1)
                    io_write_count = re_io.group(2)
                    commit_test_read_dict[child_key][odd_even_number % 2].append(io_read_count)
                    commit_test_write_dict[child_key][odd_even_number % 2].append(io_write_count)

            elif performance_raw_line.startswith('Total'):
                pass
            else:  # commit test line
                if odd_even_number % 2 == 1:  # child commit
                    odd_even_number += 1
                    child_key = performance_raw_line
                    if commit_test_user_dict.get(child_key) is None:
                        commit_test_user_dict[child_key] = [[], []]
                        commit_test_mem_dict[child_key] = [[], []]
                        commit_test_read_dict[child_key] = [[], []]
                        commit_test_write_dict[child_key] = [[], []]
                else:  # parent commit
                    parent_key = performance_raw_line
                    if parent_key == child_key:  # the consecutive commit and test are the same
                        odd_even_number += 1
                    else:   # one commit compile fail, the current commit is child commit for next one
                        del commit_test_user_dict[child_key]
                        del commit_test_mem_dict[child_key]
                        del commit_test_read_dict[child_key]
                        del commit_test_write_dict[child_key]
                        child_key = parent_key
                        commit_test_user_dict[child_key] = [[], []]
                        commit_test_mem_dict[child_key] = [[], []]
                        commit_test_read_dict[child_key] = [[], []]
                        commit_test_write_dict[child_key] = [[], []]
        # print len(commit_test_user_dict)
        for key in commit_test_user_dict:
            child_commit_runtime_data = commit_test_mem_dict[key][0]
            parent_commit_runtime_data = commit_test_mem_dict[key][1]
            try:
                u, p_value = stats.mannwhitneyu(child_commit_runtime_data, parent_commit_runtime_data)
                if p_value < 0.05:
                    print(1)
                else:
                    print(0)
            except ValueError:
                print(0)


extract_runtime()
extract_performance()
