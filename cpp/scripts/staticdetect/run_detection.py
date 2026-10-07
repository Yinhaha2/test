#!/usr/bin/env python3
"""
perfJIT静态检测运行脚本
根据commit.txt中的每个commit_hash值进行版本转换、文件复制、静态检测和结果处理
"""
import os
import sys
import subprocess
import shutil
import json
import csv
import argparse
from pathlib import Path

# 添加项目路径
sys.path.append(str(Path(__file__).resolve().parents[3]))

from cpp.scripts.staticdetect.detect.detectmain import main as detect_main


# 从Constant导入路径常量
from cpp.scripts.Constant import (
    _PERFJIT_ROOT,
    STATICDETECT_REPO_PATH as REPO_PATH, 
    STATICDETECT_TARGET_DIR as TARGET_DIR, 
    STATICDETECT_RESULT_DIR as RESULT_DIR, 
    STATICDETECT_COMMIT_LIST_FILE as COMMIT_LIST_FILE, 
    STATICDETECT_CSV_OUTPUT_FILE as CSV_OUTPUT_FILE, 
    STATICDETECT_DETECTION_RESULTS_FILE as detection_results_file,
    STATICDETECT_STATICMETRIC_DIR as staticmetric_dir,
    STATICDETECT_CALL_GRAPH_FILE as call_graph_file, 
    STATICDETECT_FUNCTION_POSITIONS_FILE as function_positions_file
)

def run_command(command, cwd=None, check=True, timeout=None, verbose=False):
    """运行命令并返回结果"""
    command_str = [str(item) for item in command]
    if verbose:
        print(f"  - 运行命令: {' '.join(command_str)}")
    try:
        result = subprocess.run(
            command_str,
            check=check,
            capture_output=True,
            text=True,
            cwd=cwd,
            timeout=timeout
        )
        return result
    except subprocess.CalledProcessError as e:
        print(f"  - 错误: 命令执行失败，返回码 {e.returncode}")
        print(f"  - 错误输出: {e.stderr}")
        return None
    except subprocess.TimeoutExpired as e:
        print(f"  - 错误: 命令超时 ({timeout}s)")
        return None
    except FileNotFoundError:
        print(f"  - 错误: 命令或程序 '{command[0]}' 未找到")
        return None

def get_changed_files(commit_hash, repo_path):
    """
    获取指定提交的变更文件列表
    
    :param commit_hash: 提交哈希
    :param repo_path: 仓库路径
    :return: 变更文件列表
    """
    result = run_command(
        ["git", "show", "--name-only", "--pretty=format:", commit_hash],
        cwd=repo_path,
        check=False
    )
    
    if not result or result.returncode != 0:
        return []
    
    changed_files = [line.strip() for line in result.stdout.split('\n') if line.strip()]
    c_cpp_files = [f for f in changed_files if f.endswith(('.c', '.cc', '.cpp'))]
    
    return c_cpp_files

def copy_files_to_target(commit_hash, repo_path, changed_files):
    """
    将变更文件复制到target目录
    
    :param commit_hash: 提交哈希
    :param repo_path: 仓库路径
    :param changed_files: 变更文件列表
    :return: 是否成功
    """
    # 确保target目录存在并清空
    if os.path.exists(TARGET_DIR):
        for file in os.listdir(TARGET_DIR):
            file_path = os.path.join(TARGET_DIR, file)
            if os.path.isfile(file_path):
                os.remove(file_path)
    else:
        os.makedirs(TARGET_DIR)
    
    # 在批量模式下，同样需要清理中间文件和结果文件
    clean_intermediate_files()
    
    copied_count = 0
    for file_path in changed_files:
        source_file = os.path.join(repo_path, file_path)
        target_file = os.path.join(TARGET_DIR, os.path.basename(file_path))
        
        if os.path.exists(source_file):
            shutil.copy2(source_file, target_file)
            copied_count += 1
    
    return copied_count > 0


def clean_intermediate_files():
    """
    清空所有中间文件和结果文件（除了CSV文件）
    可在批量模式和独立模式下复用
    """
    # 清空detection_results.jsonl (already imported from Constant as detection_results_file)
    if os.path.exists(detection_results_file):
        os.remove(detection_results_file)
    
    # 清空staticmetric目录中的中间文件
    if os.path.exists(staticmetric_dir):
        for filename in os.listdir(staticmetric_dir):
            file_path = os.path.join(staticmetric_dir, filename)
            if os.path.isfile(file_path):
                # 保留CSV文件，删除其他中间文件（如call_graph.txt, function_positions.jsonl等）
                if not filename.endswith('.csv'):
                    try:
                        os.remove(file_path)
                    except Exception:
                        pass
    
    # 清空调用图相关文件
    for file_path in [call_graph_file, function_positions_file]:
        if os.path.exists(file_path):
            try:
                os.remove(file_path)
            except Exception:
                pass

def run_static_detection(min_loop_depth=2, threads=None):
    """
    运行静态检测
    
    :param min_loop_depth: 最小循环嵌套深度（默认: 2）
    :param threads: 并行处理的线程数（默认: None，自动检测CPU核心数）
    :return: 是否成功
    """
    print(f"  - 运行静态检测...")
    if threads is not None:
        print(f"  - 配置: 最小循环深度={min_loop_depth}, 线程数={threads}")
    else:
        print(f"  - 配置: 最小循环深度={min_loop_depth}, 线程数=自动")
    
    # 检查target目录是否有文件
    if not os.path.exists(TARGET_DIR) or not os.listdir(TARGET_DIR):
        return False
    
    # 切换到项目根目录
    original_dir = os.getcwd()
    project_root = staticmetric_dir
    os.chdir(project_root)
    
    try:
        # 构建参数列表
        detect_args = ['--min-loop-depth', str(min_loop_depth)]
        if threads is not None:
            detect_args.extend(['--threads', str(threads)])
        
        # 运行检测（传递参数）
        detect_main(detect_args)
        return True
    except Exception:
        return False
    finally:
        os.chdir(original_dir)

def process_detection_results(commit_hash):
    """
    处理检测结果并生成CSV
    
    :param commit_hash: 提交哈希
    :return: (memory_files_count, call_cycle_count)
    """
    # detection_file already imported from Constant as detection_results_file
    if not os.path.exists(detection_results_file):
        return 0, 0
    
    # 统计信息
    memory_files = set()  # 包含访存语句的文件
    call_cycle_count = 0  # 调用链成环的数量
    
    # 读取检测结果
    with open(detection_results_file, 'r', encoding='utf-8') as f:
        for line in f:
            try:
                data = json.loads(line)
                rule = data['rule']
                file = data['file']
                
                if rule == 'function_call_cycle':
                    call_cycle_count += 1
                elif rule == 'loop_memory_access':
                    memory_files.add(file)
            except json.JSONDecodeError:
                continue
    
    return len(memory_files), call_cycle_count

def save_to_csv(commit_hash, memory_files_count, call_cycle_count):
    """
    保存结果到CSV文件（累加模式）
    
    :param commit_hash: 提交哈希
    :param memory_files_count: 当前提交的访存文件数量
    :param call_cycle_count: 当前提交的调用环数量
    """
    # 确保result目录存在
    os.makedirs(RESULT_DIR, exist_ok=True)
    
    # 检查文件是否存在
    file_exists = os.path.exists(CSV_OUTPUT_FILE)
    
    # 读取上一行的累加值（如果有）
    prev_mem_access = 0
    prev_call_cycle = 0
    
    if file_exists:
        try:
            with open(CSV_OUTPUT_FILE, 'r', encoding='utf-8') as f:
                reader = csv.reader(f)
                # 跳过表头
                next(reader, None)
                # 读取最后一行（上一行的累加值）
                rows = list(reader)
                if rows:
                    last_row = rows[-1]
                    if len(last_row) >= 3:
                        try:
                            prev_mem_access = int(last_row[1])
                            prev_call_cycle = int(last_row[2])
                        except (ValueError, IndexError):
                            # 如果解析失败，使用默认值 0
                            prev_mem_access = 0
                            prev_call_cycle = 0
        except Exception:
            # 读取失败，从头开始累加
            prev_mem_access = 0
            prev_call_cycle = 0
    
    # 计算累加值（只增不减）
    cumulative_mem_access = max(prev_mem_access, prev_mem_access + memory_files_count)
    cumulative_call_cycle = max(prev_call_cycle, prev_call_cycle + call_cycle_count)
    
    # 追加写入新行
    with open(CSV_OUTPUT_FILE, 'a', newline='', encoding='utf-8') as csvfile:
        writer = csv.writer(csvfile)
        
        # 如果文件不存在，写入表头
        if not file_exists:
            writer.writerow(['commit_hash', 'mem_access_num', 'call_cycle_num'])
        
        # 写入累加后的数据行
        writer.writerow([commit_hash, cumulative_mem_access, cumulative_call_cycle])
    
    # 不输出详细保存信息，只保留进度信息

def process_commit(commit_hash, repo_path, min_loop_depth=2, threads=None):
    """
    处理单个提交的完整流程

    :param commit_hash: 提交哈希
    :param repo_path: 源代码仓库路径
    :param min_loop_depth: 最小循环嵌套深度（默认: 2）
    :param threads: 并行处理的线程数（默认: None，自动检测CPU核心数）
    :return: 是否成功
    """
    # 1. 切换到指定提交
    # 先清理工作区，避免本地更改导致 checkout 失败
    reset_result = run_command(["git", "reset", "--hard", "HEAD"], cwd=repo_path, check=False)
    if not reset_result or reset_result.returncode != 0:
        # 如果 reset 失败，尝试更温和的方式
        run_command(["git", "stash", "push", "-m", "auto-stash-before-checkout"], cwd=repo_path, check=False)
        run_command(["git", "clean", "-fd"], cwd=repo_path, check=False)

    # 执行 checkout（使用 -f 强制，以防还有残留更改）
    result = run_command(["git", "checkout", "-f", commit_hash], cwd=repo_path, check=False)

    # 如果 checkout 失败，尝试更激进的方式
    if not result or result.returncode != 0:
        if result and result.stderr:
            error_msg = result.stderr.lower()

            # 如果是权限问题，尝试使用临时分支
            if "permission denied" in error_msg or "unable to unlink" in error_msg:
                temp_branch = f"temp-checkout-{commit_hash[:8]}"
                branch_result = run_command(
                    ["git", "checkout", "-B", temp_branch, commit_hash],
                    cwd=repo_path,
                    check=False
                )

                if not branch_result or branch_result.returncode != 0:
                    return False
                # 清理临时分支（可选）
                run_command(["git", "branch", "-D", temp_branch], cwd=repo_path, check=False)
            else:
                return False
        else:
            return False

    # 2. 获取变更文件
    changed_files = get_changed_files(commit_hash, repo_path)
    if not changed_files:
        return False

    # 3. 复制文件到target目录
    if not copy_files_to_target(commit_hash, repo_path, changed_files):
        return False

    # 4. 运行静态检测
    if not run_static_detection(min_loop_depth=min_loop_depth, threads=threads):
        return False

    # 5. 处理检测结果
    memory_files_count, call_cycle_count = process_detection_results(commit_hash)

    # 6. 保存到CSV
    save_to_csv(commit_hash, memory_files_count, call_cycle_count)

    return True

def main():
    """
    主函数
    """
    # 解析命令行参数
    parser = argparse.ArgumentParser(
        description='perfJIT静态检测批量处理脚本',
        formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        '--min-loop-depth',
        type=int,
        default=2,
        choices=[1, 2, 3, 4, 5, 6, 7, 8, 9, 10],
        help='最小循环嵌套深度 (默认: 2 = 双重循环及以上)'
    )
    parser.add_argument(
        '--threads',
        type=int,
        default=None,
        help='并行处理的线程数 (默认: 自动检测CPU核心数，设为1则禁用多线程)'
    )
    parser.add_argument(
        '--limit',
        type=int,
        default=None,
        metavar='N',
        help='只处理前 N 个提交 (默认: 处理所有提交)'
    )
    parser.add_argument(
        '--repo',
        default=str(REPO_PATH),
        help=f'源代码仓库路径 (默认: {REPO_PATH.relative_to(_PERFJIT_ROOT)})'
    )
    args = parser.parse_args()

    # 检查模式：如果源代码仓库和提交列表都存在，走原来的批量处理流程
    repo_exists = os.path.exists(args.repo)
    commit_list_exists = os.path.exists(COMMIT_LIST_FILE)

    if repo_exists and commit_list_exists:
        # 批量模式（基于源代码仓库与提交列表）
        # 读取提交列表
        with open(COMMIT_LIST_FILE, 'r') as f:
            all_commits = [line.strip() for line in f if line.strip()]
        
        # 根据 limit 参数限制处理的提交数量
        if args.limit is not None and args.limit > 0:
            commits = all_commits[:args.limit]
        else:
            commits = all_commits
        
        print(f"开始处理 {len(commits)} 个提交...")
        
        # 处理每个提交
        success_count = 0
        for i, commit_hash in enumerate(commits, 1):
            print(f"[{i}/{len(commits)}] 处理提交: {commit_hash[:12]}...", end=' ', flush=True)
            if process_commit(commit_hash, args.repo, min_loop_depth=args.min_loop_depth, threads=args.threads):
                success_count += 1
                print("✓")
            else:
                print("✗")
        
        print(f"\n完成: 成功处理 {success_count}/{len(commits)} 个提交")
        print(f"结果文件: {CSV_OUTPUT_FILE}")
    else:
        # 独立模式：与源代码仓库解耦，直接对当前target目录中的文件进行检测
        print("源代码仓库或提交列表不存在，启用独立检测模式（直接使用target目录当前内容）")
        
        # 检查target目录
        if not os.path.exists(TARGET_DIR) or not os.listdir(TARGET_DIR):
            print(f"错误: target目录不存在或为空: {TARGET_DIR}")
            return
        
        # 清理中间文件
        clean_intermediate_files()
        
        # 运行静态检测
        if not run_static_detection(min_loop_depth=args.min_loop_depth, threads=args.threads):
            print("错误: 静态检测失败")
            return
        
        # 处理检测结果并保存到CSV，使用一个固定的“手动”提交ID
        manual_commit_id = "MANUAL_TARGET"
        memory_files_count, call_cycle_count = process_detection_results(manual_commit_id)
        save_to_csv(manual_commit_id, memory_files_count, call_cycle_count)
        
        print(f"检测完成: 访存文件数={memory_files_count}, 调用环数={call_cycle_count}")
        print(f"结果文件: {CSV_OUTPUT_FILE}")

if __name__ == '__main__':
    main()
