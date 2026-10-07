import os
import sys
import subprocess
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[3]))

from cpp.scripts.Constant import mysql_test_dir

def generate_gcov_files(item_dir):
    """
    生成 GCOV 覆盖率文件。
    
    Args:
        item_dir: 包含 .gcda 文件的目录路径
    """
    if not os.path.exists(item_dir):
        print(f"Warning: Directory does not exist: {item_dir}")
        return
    
    original_cwd = os.getcwd()
    try:
        # 切换到指定目录
        os.chdir(item_dir)

        # 遍历目录下的所有子目录
        for root, dirs, files in os.walk(item_dir):
            # 遍历子目录中的文件
            for file in files:
                # 检查文件扩展名是否为.gcda
                if file.endswith('.gcda'):
                    # 构建文件的完整路径
                    file_path = os.path.join(root, file)
                    os.chdir(root)
                    # 执行gcov命令生成gcov文件
                    subprocess.run(
                                ['gcov', file], # 在当前目录，可以直接用文件名
                                stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL
                            )
    finally:
        # 恢复原始工作目录
        os.chdir(original_cwd)

# 移除模块级别的执行代码 - 函数应该只在被调用时执行，而不是在导入时
# generate_gcov_files(mysql_test_dir)
