import os
import subprocess
import psutil
from memory_profiler import memory_usage
import csv
import time
from pathlib import Path
import threading
from queue import Queue

def run_python_script(filepath, timeout=60):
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
    process: 子进程对象
    queue: 用于存储结果的队列
    interval: 采样间隔（秒）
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
    process: 子进程对象
    queue: 用于存储结果的队列
    interval: 采样间隔（秒）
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
        # 获取主进程和所有子进程的初始 CPU 时间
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
            if len(cpu_usages) > 1000:  # 防止采样过多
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

def process_directory(directory):
    """
    处理目录中的 unittest*.py 文件
    directory: 脚本目录
    返回：监控结果列表
    """
    results = []
    directory = Path(directory)
    for filepath in sorted(directory.glob("unittest*.py")):
        print(f"\n>>> Running & monitoring: {filepath.name}")
        start_time = time.time()
        
        process, stdout, stderr, returncode = run_python_script(filepath)
        if process is None:
            print(f"Skipping {filepath.name} due to execution failure")
            results.append({
                'test_case': filepath.name,
                'max_memory_mb': 0,
                'max_cpu_percent': 0,
                'avg_cpu_percent': 0,
                'cpu_time_seconds': 0,
                'run_time_seconds': time.time() - start_time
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
            print(f"Script {filepath.name} timed out after {timeout_seconds} seconds")
            process.kill()
            stdout, stderr = process.communicate()
            returncode = -1
        
        # 等待监控线程完成
        memory_thread.join()
        cpu_thread.join()
        
        max_memory = memory_queue.get()
        cpu_stats = cpu_queue.get()
        
        # 计算运行时间（壁钟时间）
        run_time = time.time() - start_time
        
        # 记录输出和错误（仅控制台）
        if stdout:
            print(f"Stdout preview: {stdout[:200]}...")
        if stderr:
            print(f"Stderr: {stderr}")
        print(f"Return code: {returncode}")
        
        print(f">>> Done: Max memory = {max_memory:.2f} MB, "
              f"Max CPU = {cpu_stats['max']:.2f}%, Avg CPU = {cpu_stats['avg']:.2f}%, "
              f"CPU time = {cpu_stats['cpu_time']:.2f}s, Run time = {run_time:.2f}s")
        
        results.append({
            'test_case': filepath.name,
            'max_memory_mb': max_memory,
            'max_cpu_percent': cpu_stats['max'],
            'avg_cpu_percent': cpu_stats['avg'],
            'cpu_time_seconds': cpu_stats['cpu_time'],
            'run_time_seconds': run_time
        })
    
    return results

def save_results_to_csv(results, csv_filepath):
    """
    将结果保存到 CSV 文件
    results: 监控结果列表
    csv_filepath: CSV 文件路径
    """
    csv_filepath = Path(csv_filepath)
    csv_filepath.parent.mkdir(parents=True, exist_ok=True)
    
    try:
        with csv_filepath.open('w', encoding='utf-8', newline='') as csvfile:
            writer = csv.DictWriter(csvfile, fieldnames=[
                'test_case', 'max_memory_mb', 'max_cpu_percent', 'avg_cpu_percent',
                'cpu_time_seconds', 'run_time_seconds'
            ])
            writer.writeheader()
            for result in results:
                writer.writerow({
                    'test_case': result['test_case'],
                    'max_memory_mb': f"{result['max_memory_mb']:.2f}",
                    'max_cpu_percent': f"{result['max_cpu_percent']:.2f}",
                    'avg_cpu_percent': f"{result['avg_cpu_percent']:.2f}",
                    'cpu_time_seconds': f"{result['cpu_time_seconds']:.2f}",
                    'run_time_seconds': f"{result['run_time_seconds']:.2f}"
                })
        print(f"Results saved to {csv_filepath}")
    except Exception as e:
        print(f"Failed to save CSV: {e}")

# === Main Config ===
import sys
from pathlib import Path
sys.path.append(str(Path(__file__).resolve().parents[3]))
from cpp.scripts.Constant import monitor_script_dir as script_dir, monitor_csv_output as csv_output
timeout_seconds = 1200  # 每个脚本的超时时间（秒）

# === Run and Save ===
if __name__ == "__main__":
    results = process_directory(script_dir)
    save_results_to_csv(results, csv_output)
