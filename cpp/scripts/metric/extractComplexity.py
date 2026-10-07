import subprocess
import os
import sys
import lizard
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[3]))


def get_functions_from_file(file_path):
    """从C++文件中提取函数名（简化实现）"""
    functions = set()
    try:
        with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
            for line in f:
                line = line.strip()
                if line.endswith(')') and ('{' in line or line.endswith(';')) and '(' in line:
                    name = line.split('(')[0].split()[-1]
                    functions.add(name)
    except Exception as e:
        print(f"读取失败: {file_path} -> {e}")
    return functions

def extract_fan_in_out(function_name):
    """使用 cscope 提取 FAN-IN 和 FAN-OUT 数量"""
    fanin = subprocess.getoutput(f"cscope -dL1 {function_name}")
    fanout = subprocess.getoutput(f"cscope -dL2 {function_name}")
    fanin_count = len(fanin.strip().split('\n')) if fanin.strip() else 0
    fanout_count = len(fanout.strip().split('\n')) if fanout.strip() else 0
    return fanin_count, fanout_count

def extract_wmc_with_lizard(file_path):
    """使用 Lizard 计算该文件的 WMC 值"""
    try:
        analysis = lizard.analyze_file(file_path)
        total_ccn = sum(func.cyclomatic_complexity for func in analysis.function_list)
        return total_ccn
    except Exception as e:
        print(f"Lizard 分析失败: {file_path} -> {e}")
        return 0

def build_cscope_database(repo_path):
    """构建 cscope 数据库"""
    os.chdir(repo_path)
    subprocess.run("find . -name '*.cpp' -o -name '*.h' > cscope.files", shell=True)
    subprocess.run("cscope -bqk", shell=True)

def extract_complexity_cpp(repo_path, current_commit, parent_commit, class_methods):
    runtime_path = os.getcwd()
    os.chdir(repo_path)

    def checkout_and_extract(commit, file_key):
        subprocess.run(f"git checkout -f {commit}", shell=True)
        build_cscope_database(repo_path)

        fanin_total, fanout_total, wmc_total = 0, 0, 0
        seen_funcs = set()

        for class_method in class_methods:
            file_path = class_method[file_key]
            if not file_path: continue
            abs_path = os.path.join(repo_path, file_path)
            if not os.path.isfile(abs_path): continue

            # 提取 WMC
            wmc = extract_wmc_with_lizard(abs_path)
            wmc_total += wmc

            # 提取函数名并计算 FAN-IN/OUT
            funcs = get_functions_from_file(abs_path)
            for func in funcs:
                if func in seen_funcs: continue
                seen_funcs.add(func)
                fanin, fanout = extract_fan_in_out(func)
                fanin_total += fanin
                fanout_total += fanout

        return wmc_total, fanin_total, fanout_total

    # 当前版本
    wmc_new, fanin_new, fanout_new = checkout_and_extract(current_commit, 'new_file_path')
    # 父版本
    wmc_old, fanin_old, fanout_old = checkout_and_extract(parent_commit, 'old_file_path')

    os.chdir(runtime_path)
    return [wmc_new - wmc_old, fanin_new - fanin_old, fanout_new - fanout_old]
