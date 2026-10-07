import os
import sys
import subprocess
import shutil
import json
from pathlib import Path
import psutil
from memory_profiler import memory_usage
import csv
import time
import threading
from queue import Queue

sys.path.append(str(Path(__file__).resolve().parents[3]))

from cpp.scripts.Constant import data_dir

# 读取 commit 版本列表
with open(os.path.join(data_dir, 'mysql_commit.txt'), 'r') as version_file:
    versions = version_file.readlines()

# 读取受影响的 test case
with open(os.path.join(data_dir, 'mysql_test_covered_code_changes.json'), 'r') as f:
    test_coverage_data = json.load(f)

# 读取 mysql_test.txt 并构建测试用例名称到编号的映射
test_case_to_number = {}
with open(os.path.join(data_dir, 'mysql_test.txt'), 'r') as f:
    for line in f:
        line = line.strip()
        if line.startswith('Test'):
            # 提取编号和测试用例名称，例如 "Test   #1: hp_test1" -> ("1", "hp_test1")
            parts = line.split(':')  # 8 个空格（2 级缩进）
            if len(parts) >= 2:
                number = parts[0].split('#')[1].strip()
                test_name = parts[1].strip()
                test_case_to_number[test_name] = number

# 构建 commit 到 test case 编号的映射
commit_to_test_numbers = {}
for entry in test_coverage_data:
    commit_hash = entry.get('commit_hash', '')
    test_case = entry.get('test_case', '')
    if commit_hash and test_case and test_case in test_case_to_number:
        test_number = test_case_to_number[test_case]
        if commit_hash not in commit_to_test_numbers:
            commit_to_test_numbers[commit_hash] = set()
        commit_to_test_numbers[commit_hash].add((test_case, test_number))

def run_python_script(filepath, timeout=7500):
    """
    运行 Python 脚本作为子进程
    filepath: 脚本路径
    timeout: 超时时间（秒）
    返回：子进程对象、标准输出、标准错误、返回码
    """
    command = ["python3", str(filepath)]
    try:
        process = subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding='utf-8'
        )
        return process, None, None, None
    except Exception as e:
        print(f"Failed to start {filepath}: {e}")
        return None, "", str(e), -1

def monitor_memory_usage(process, queue, interval=0.005):
    """
    监控子进程的内存使用量
    """
    if not process:
        queue.put(0)
        return
    try:
        mem_usage = memory_usage(
            proc=process.pid,
            interval=interval,
            timeout=None,
            include_children=True
        )
        max_memory = max(mem_usage) if mem_usage else 0
        print(f"Max memory usage: {max_memory:.2f} MB")
        queue.put(max_memory)
    except psutil.NoSuchProcess:
        print("Process terminated before memory monitoring completed")
        queue.put(0)
    except Exception as e:
        print(f"Memory monitoring failed: {e}")
        queue.put(0)

def monitor_cpu_usage(process, queue, interval=0.005):
    """
    监控子进程及其子进程的 CPU 使用率和 CPU 执行时间
    """
    if not process:
        queue.put({'max': 0, 'avg': 0, 'samples': [], 'cpu_time': 0})
        return
    
    try:
        ps_process = psutil.Process(process.pid)
    except psutil.NoSuchProcess:
        print("Process terminated before CPU monitoring started")
        queue.put({'max': 0, 'avg': 0, 'samples': [], 'cpu_time': 0})
        return
    
    cpu_usages = []
    initial_cpu_time = 0
    try:
        processes = [ps_process] + ps_process.children(recursive=True)
        for proc in processes:
            try:
                cpu_times = proc.cpu_times()
                initial_cpu_time += cpu_times.user + cpu_times.system
            except psutil.NoSuchProcess:
                continue
    except Exception as e:
        print(f"Initial CPU time measurement failed: {e}")
        queue.put({'max': 0, 'avg': 0, 'samples': [], 'cpu_time': 0})
        return
    
    try:
        while ps_process.is_running() and ps_process.status() == psutil.STATUS_RUNNING:
            total_usage = 0
            processes = [ps_process] + ps_process.children(recursive=True)
            for proc in processes:
                try:
                    usage = proc.cpu_percent(interval=interval if total_usage == 0 else 0)
                    total_usage += usage
                except psutil.NoSuchProcess:
                    continue
            cpu_usages.append(total_usage)
            if len(cpu_usages) > 1000:
                break
    except psutil.NoSuchProcess:
        print("Process terminated during CPU monitoring")
    except Exception as e:
        print(f"CPU monitoring failed: {e}")
    
    final_cpu_time = 0
    try:
        processes = [ps_process] + ps_process.children(recursive=True)
        for proc in processes:
            try:
                cpu_times = proc.cpu_times()
                final_cpu_time += cpu_times.user + cpu_times.system
            except psutil.NoSuchProcess:
                continue
    except Exception as e:
        print(f"Final CPU time measurement failed: {e}")
    
    cpu_time = final_cpu_time - initial_cpu_time if final_cpu_time >= initial_cpu_time else 0
    
    if not cpu_usages:
        print(f"CPU usage not captured, CPU time: {cpu_time:.2f}s")
        queue.put({'max': 0, 'avg': 0, 'samples': [], 'cpu_time': cpu_time})
        return
    
    max_cpu = max(cpu_usages)
    avg_cpu = sum(cpu_usages) / len(cpu_usages)
    print(f"CPU usage: max={max_cpu:.2f}%, avg={avg_cpu:.2f}%, cpu_time={cpu_time:.2f}s")
    
    queue.put({
        'max': max_cpu,
        'avg': avg_cpu,
        'samples': cpu_usages,
        'cpu_time': cpu_time
    })

def process_test_cases(test_cases, script_dir, commit_hash, index):
    """
    运行指定 commit 的受影响 test case
    test_cases: 测试用例名称和编号的集合，格式为 (test_case, test_number)
    script_dir: 测试脚本目录
    commit_hash: 当前 commit
    index: 用于输出文件命名的索引
    返回：监控结果列表
    """
    results = []
    script_dir = Path(script_dir)
    
    for test_case, test_number in sorted(test_cases, key=lambda x: x[1]):
        # 根据编号生成测试文件名，例如 unittest1.py
        test_file = script_dir / f"unittest{test_number}.py"
        if not test_file.exists():
            print(f"Test file {test_file} not found for test case {test_case}, skipping")
            results.append({
                'commit_hash': commit_hash,
                'test_case': test_case,
                'test_number': test_number,
                'max_memory_mb': 0,
                'max_cpu_percent': 0,
                'avg_cpu_percent': 0,
                'cpu_time_seconds': 0,
                'run_time_seconds': 0,
                'return_code': -1  # 文件不存在时返回 -1
            })
            continue
        
        print(f"\n>>> Running & monitoring: {test_file.name} ({test_case}) for commit {commit_hash}")
        start_time = time.time()
        
        process, stdout, stderr, returncode = run_python_script(test_file)
        if process is None:
            print(f"Skipping {test_file.name} due to execution failure")
            results.append({
                'commit_hash': commit_hash,
                'test_case': test_case,
                'test_number': test_number,
                'max_memory_mb': 0,
                'max_cpu_percent': 0,
                'avg_cpu_percent': 0,
                'cpu_time_seconds': 0,
                'run_time_seconds': time.time() - start_time,
                'return_code': -1  # 执行失败时返回 -1
            })
            continue
        
        # 启动监控线程
        memory_queue = Queue()
        cpu_queue = Queue()
        memory_thread = threading.Thread(target=monitor_memory_usage, args=(process, memory_queue, 0.005))
        cpu_thread = threading.Thread(target=monitor_cpu_usage, args=(process, cpu_queue, 0.005))
        
        memory_thread.start()
        cpu_thread.start()
        
        # 等待子进程完成
        try:
            stdout, stderr = process.communicate(timeout=timeout_seconds)
            returncode = process.returncode
        except subprocess.TimeoutExpired:
            print(f"Script {test_file.name} timed out after {timeout_seconds} seconds")
            process.kill()
            stdout, stderr = process.communicate()
            returncode = -1
        
        # 等待监控线程完成
        memory_thread.join()
        cpu_thread.join()
        
        max_memory = memory_queue.get()
        cpu_stats = cpu_queue.get()
        
        run_time = time.time() - start_time
        
        if stdout:
            print(f"Stdout preview: {stdout[:200]}...")
        if stderr:
            print(f"Stderr: {stderr}")
        print(f"Return code: {returncode}")
        
        print(f">>> Done: Max memory = {max_memory:.2f} MB, "
              f"Max CPU = {cpu_stats['max']:.2f}%, Avg CPU = {cpu_stats['avg']:.2f}%, "
              f"CPU time = {cpu_stats['cpu_time']:.2f}s, Run time = {run_time:.2f}s")
        
        results.append({
            'commit_hash': commit_hash,
            'test_case': test_case,
            'test_number': test_number,
            'max_memory_mb': max_memory,
            'max_cpu_percent': cpu_stats['max'],
            'avg_cpu_percent': cpu_stats['avg'],
            'cpu_time_seconds': cpu_stats['cpu_time'],
            'run_time_seconds': run_time,
            'return_code': returncode  # 添加返回码
        })
    
    return results

def save_results_to_csv(results, csv_filepath):
    """
    将结果保存到 CSV 文件
    """
    csv_filepath = Path(csv_filepath)
    csv_filepath.parent.mkdir(parents=True, exist_ok=True)
    
    try:
        with csv_filepath.open('w', encoding='utf-8', newline='') as csvfile:
            writer = csv.DictWriter(csvfile, fieldnames=[
                'commit_hash', 'test_case', 'test_number', 'max_memory_mb', 'max_cpu_percent',
                'avg_cpu_percent', 'cpu_time_seconds', 'run_time_seconds', 'return_code'  # 添加返回码列
            ])
            writer.writeheader()
            for result in results:
                writer.writerow({
                    'commit_hash': result['commit_hash'],
                    'test_case': result['test_case'],
                    'test_number': result['test_number'],
                    'max_memory_mb': f"{result['max_memory_mb']:.2f}",
                    'max_cpu_percent': f"{result['max_cpu_percent']:.2f}",
                    'avg_cpu_percent': f"{result['avg_cpu_percent']:.2f}",
                    'cpu_time_seconds': f"{result['cpu_time_seconds']:.2f}",
                    'run_time_seconds': f"{result['run_time_seconds']:.2f}",
                    'return_code': result['return_code']  # 添加返回码
                })
        print(f"Results saved to {csv_filepath}")
    except Exception as e:
        print(f"Failed to save CSV: {e}")

# === Main Config ===
script_dir = '/perfJIT/test'  # 单元测试脚本目录
data_dir = '/perfJIT/data'    # 数据目录
mysql_repo = '/mysql-server'  # MySQL 仓库路径
mysql_build_dir = '/mysql'  # 构建目录
timeout_seconds = 7500  # 每个脚本的超时时间（秒）

# === Main Loop ===
n = 1
all_results = []
for version in versions:
    if n < 101:  # 跳过前100个版本
        n += 1
        continue
    if n > 150:  # 在第150个版本后停止
        break
    version = version.strip()
    print(f"\n========== Processing Commit: {version} ({n}) ==========")
    
    # 检查是否有受影响的 test case
    test_cases = commit_to_test_numbers.get(version, set())
    if not test_cases:
        print(f"No affected test cases for commit {version}, skipping")
        n += 1
        continue
    
    # Git checkout
    os.chdir(mysql_repo)
    checkout_command = ["git", "checkout", version]
    try:
        subprocess.run(checkout_command, check=True)
        print("Git checkout 成功.")
    except subprocess.CalledProcessError as e:
        print("Git checkout 失败:", e)
        n += 1
        continue
    
    # 构建目录准备
    build_path = os.path.join(mysql_build_dir, f'mysql-build2')
    if os.path.exists(build_path):
        shutil.rmtree(build_path)
    os.makedirs(build_path)
    os.chdir(build_path)
    
    # 构建 MySQL
    cmake_command = [
        "cmake", "-S", mysql_repo,
        "-B", ".", "-DCMAKE_C_FLAGS=-pg",
        "-DCMAKE_CXX_FLAGS=-pg",
        "-DWITH_GROUP_REPLICATION=ON",
        "-DDOWNLOAD_BOOST=1",
        f"-DWITH_BOOST=/boost_1_73_0"
    ]
    
    try:
        subprocess.run(cmake_command, check=True)
        print("CMake 构建成功.")
    except subprocess.CalledProcessError as e:
        print("CMake 失败:", e)
        n += 1
        continue
    
    nproc = os.cpu_count() or 8  # 如果 os.cpu_count() 返回 None，使用默认值 8

    # 定义 make 命令
    make_command = [
        "make", f"-j{nproc}"  # 分割为命令和参数
    ]
    try:
        subprocess.run(make_command, check=True)
        print("Make 编译成功.")
    except subprocess.CalledProcessError as e:
        print("Make 编译失败:", e)
        n += 1
        continue
    
    # 运行受影响的 test case
    results = process_test_cases(test_cases, script_dir, version, n)
    all_results.extend(results)
    
    # 保存结果
    csv_output = os.path.join(data_dir, f'mysql_test_cpu_mem{n}.csv')
    save_results_to_csv(results, csv_output)
    
    n += 1

# 保存所有结果到总文件
if all_results:
    total_csv = os.path.join(data_dir, 'mysql_test_cpu_mem_total.csv')
    save_results_to_csv(all_results, total_csv)
