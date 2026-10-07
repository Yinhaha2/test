import os
import sys
import json
import shutil
from pydriller import Repository
import traceback # 用于打印完整的错误堆栈
from pathlib import Path

# 添加项目路径
sys.path.append(str(Path(__file__).resolve().parents[3]))

# 从Constant导入路径常量
from cpp.scripts.Constant import (
    STATICDETECT_TARGET_DIR, 
    CODE_CHANGE_FILE,
)

# 定义数据存储目录，相对于脚本执行位置
# 建议根据实际情况修改为绝对路径或确保脚本在正确的上下文中运行
# data_dir = '../../../data/'

# 使用Constant.py中的静态检测目标目录
staticdetect_target_dir = STATICDETECT_TARGET_DIR


def find_code_change(
        repo_path=None,
        from_commit=None,
        target_branch=None,
        output_file_path=CODE_CHANGE_FILE,
        copy_files_for_static_detection=True,
        num_commits=None):
    """
    查找仓库中每个提交的代码变更。
    可以筛选特定分支，并从特定提交开始，分析到该分支的最新提交。
    可选择将变更的文件复制到静态检测目录。

    :param repo_path: 项目仓库的路径
    :param from_commit: 起始提交的哈希值 (此提交及之后更新的提交将被分析) (可选)
    :param change_store_file: 保存变更信息的文件名 (可选)
    :param target_branch: 要分析的目标分支名 (例如 'origin/8.0') (可选)
    :param copy_files_for_static_detection: 是否将变更文件复制到静态检测目录 (默认True)
    :param num_commits: 最多分析的提交数量，从最新提交往前数 (可选，默认分析全部)
    """
    changes = []  # 用于记录所有符合条件的提交的修改信息
    changed_files_set = set()  # 用于记录所有变更的文件路径，避免重复

    # 准备 PyDriller Repository 的参数
    repo_args = {
        "path_to_repo": repo_path,
        "only_modifications_with_file_types": ['.c', '.cc', '.cpp'] # 只关心 C/C++ 源文件
    }

    if target_branch:
        print(f"指定分析分支: {target_branch}")
        repo_args["only_in_branch"] = target_branch
    else:
        print("未指定特定分支，将分析仓库中符合条件的所有提交。")

    if from_commit:
        print(f"将从提交 {from_commit} (包含此提交) 开始分析，到分支的最新提交。")
        # PyDriller 的 from_commit 参数行为：
        # traverse_commits() 将遍历从分支头部（或指定范围的最新提交）
        # 一直到（并包括）此 from_commit 的提交。
        repo_args["from_commit"] = from_commit

    repo_args['order'] = 'reverse'  # 从最新提交开始遍历，避免全量加载

    # 初始化 Repository 对象
    try:
        repo = Repository(**repo_args)
    except Exception as e:
        print(f"初始化 Repository 时发生错误: {e}")
        traceback.print_exc()
        return

    if num_commits is not None:
        print(f"将分析最新的 {num_commits} 个提交（倒序遍历）。")
    print(f"开始遍历提交...")
    processed_commit_count = 0
    traversed_count = 0
    try:
        for commit in repo.traverse_commits():
            if num_commits is not None and processed_commit_count >= num_commits:
                break
            traversed_count += 1
            print(f"正在处理提交: {commit.hash}")

            commit_changes = [] # 存储当前提交内的具体文件和函数变更

            # 获取父提交的哈希值 (取第一个父提交)
            parent_hash = "" # 默认值
            if commit.parents: # 检查是否有父提交
                first_parent_obj = commit.parents[0]
                if isinstance(first_parent_obj, str):
                    # PyDriller 在某些情况下（如使用 from_commit 参数）会返回字符串哈希而不是 Commit 对象
                    # 这是正常情况，直接使用字符串作为父哈希
                    parent_hash = first_parent_obj
                elif hasattr(first_parent_obj, 'hash'):
                    # 正常情况，first_parent_obj 是一个 Commit 对象
                    parent_hash = first_parent_obj.hash
                else:
                    # 未知类型，记录错误
                    print(f"  错误: 对于提交 {commit.hash}, 其父提交 commit.parents[0] 类型未知: {type(first_parent_obj)}. 父哈希将为空。")
            # else: commit 没有父提交 (例如初始提交)，parent_hash 保持为 ""


            for modify in commit.modified_files:
                         # 忽略非 C/C++ 源文件
                if not (modify.filename.endswith('.c') or 
                        modify.filename.endswith('.cc') or 
                        modify.filename.endswith('.cpp')):
                    continue
                # 忽略文件名中包含 "Test" 或 "test" (不区分大小写) 的文件
                if "Test" in modify.filename or "test" in modify.filename.lower():
                    continue

                # 获取修改信息
                change_file_name = modify.filename
                # 优先使用 new_path, 其次 old_path, 以防文件被重命名或删除
                change_file_path = modify.new_path if modify.new_path else modify.old_path if modify.old_path else ""
                
                # 记录变更的文件路径，用于后续复制到静态检测目录
                if change_file_path:
                    changed_files_set.add(change_file_path)
                
                changed_methods = modify.changed_methods

                # 确保 changed_methods 不是 None (例如，对于二进制文件或无法解析方法的文件)
                if changed_methods is None:
                    # print(f"  文件 {change_file_name} 在提交 {commit.hash} 中没有可识别的方法变更。")
                    continue

                # 记录每个被修改的方法
                for change_method in changed_methods:
                    if change_method is None: # 理论上不应发生，但以防万一
                        continue
                    
                    method_start_line = str(change_method.start_line)
                    method_end_line = str(change_method.end_line)
                    method_name = change_method.name
                    commit_changes.append({
                        'change_file_path': change_file_path,
                        'change_file_name': change_file_name,
                        'function_name': method_name,
                        'function_start_line': method_start_line,
                        'function_end_line': method_end_line
                    })
            
            # 只有当这个提交确实有我们关心的代码变更时才记录
            if commit_changes:
                processed_commit_count += 1
                changes.append({
                    'commit_hash': commit.hash,
                    'parent_commit': parent_hash, # 存储父提交的哈希
                    'commit_changes': commit_changes
                })
            else:
                print(f"  提交 {commit.hash} 在筛选后没有相关的C/C++函数/方法变更。")

    except Exception as e:
        print(f"遍历提交或处理文件时发生错误: {e}")
        traceback.print_exc()

    print(f"总共处理了 {traversed_count} 个提交。")
    print(f"找到了 {len(changes)} 个包含相关代码变更的提交。")
    print(f"发现了 {len(changed_files_set)} 个变更的文件。")

    # 将变更的文件复制到静态检测目录
    if copy_files_for_static_detection and changed_files_set:
        copy_files_to_static_detection(repo_path, changed_files_set)

    # 将修改信息保存到文件
    if os.path.exists(output_file_path):
        print(f"警告: 输出文件已存在，将被覆盖: {output_file_path}")
    
    try:
        with open(output_file_path, 'w', encoding='utf-8') as f:
            json.dump(changes, f, indent=2, ensure_ascii=False) # indent美化输出, ensure_ascii处理中文
        print(f"代码变更信息已保存到: {output_file_path}")
    except IOError as e_io:
        print(f"写入文件 {output_file_path} 失败: {e_io}")
    except Exception as e_json:
        print(f"序列化为JSON或写入文件时发生未知错误: {e_json}")
        traceback.print_exc()


def copy_files_to_static_detection(repo_path, changed_files_set):
    """
    将变更的文件复制到静态检测目录
    
    :param repo_path: Git仓库路径
    :param changed_files_set: 变更文件路径集合
    """
    print(f"\n开始复制变更文件到静态检测目录...")
    
    # 确保静态检测目标目录存在
    if not os.path.exists(staticdetect_target_dir):
        try:
            os.makedirs(staticdetect_target_dir)
            print(f"已创建静态检测目标目录: {staticdetect_target_dir}")
        except OSError as e:
            print(f"创建静态检测目标目录失败: {e}")
            return
    
    # 清空目标目录（可选，根据需要决定是否保留之前的文件）
    try:
        for file in os.listdir(staticdetect_target_dir):
            file_path = os.path.join(staticdetect_target_dir, file)
            if os.path.isfile(file_path):
                os.remove(file_path)
        print(f"已清空静态检测目标目录")
    except Exception as e:
        print(f"清空目标目录时发生错误: {e}")
    
    copied_count = 0
    failed_count = 0
    
    for file_path in changed_files_set:
        if not file_path:
            continue
            
        # 构造源文件的完整路径
        source_file = os.path.join(repo_path, file_path)
        
        # 构造目标文件的路径（保持相对路径结构）
        target_file = os.path.join(staticdetect_target_dir, os.path.basename(file_path))
        
        try:
            # 检查源文件是否存在
            if os.path.exists(source_file):
                # 复制文件
                shutil.copy2(source_file, target_file)
                copied_count += 1
                print(f"  已复制: {file_path} -> {target_file}")
            else:
                print(f"  警告: 源文件不存在: {source_file}")
                failed_count += 1
        except Exception as e:
            print(f"  错误: 复制文件失败 {file_path}: {e}")
            failed_count += 1
    
    print(f"文件复制完成: 成功 {copied_count} 个，失败 {failed_count} 个")
    print(f"静态检测文件已准备就绪，位于: {staticdetect_target_dir}")


def run_static_detection():
    """
    运行静态检测
    """
    print(f"\n开始运行静态检测...")
    
    # 切换到静态检测目录
    staticdetect_dir = os.path.join(os.path.dirname(__file__), '../staticdetect')
    
    if not os.path.exists(staticdetect_dir):
        print(f"错误: 静态检测目录不存在: {staticdetect_dir}")
        return
    
    # 检查是否有文件需要检测
    target_dir = os.path.join(staticdetect_dir, 'target')
    if not os.path.exists(target_dir) or not os.listdir(target_dir):
        print(f"警告: 静态检测目标目录为空，跳过检测")
        return
    
    try:
        # 切换到静态检测目录并运行检测
        original_dir = os.getcwd()
        os.chdir(staticdetect_dir)
        
        # 运行静态检测
        import subprocess
        result = subprocess.run(['python', 'run_detection.py'], 
                              capture_output=True, text=True)
        
        if result.returncode == 0:
            print(f"静态检测完成成功")
            print(f"检测结果保存在: {os.path.join(staticdetect_dir, 'result/detection_results.jsonl')}")
        else:
            print(f"静态检测失败: {result.stderr}")
            
    except Exception as e:
        print(f"运行静态检测时发生错误: {e}")
        traceback.print_exc()
    finally:
        # 恢复原始工作目录
        os.chdir(original_dir)


def run(repo_path, from_commit, target_branch):
    # 第一步：分析代码变更
    find_code_change(
        repo_path=repo_path,
        from_commit=from_commit,
        target_branch=target_branch,
        copy_files_for_static_detection=True  # 启用文件复制功能
    )
    # 第二步：运行静态检测
    run_static_detection()


# 修改主函数调用，整合静态检测流程
if __name__ == "__main__":
    print("这是一个模块文件，请通过导入后调用相应函数使用。")