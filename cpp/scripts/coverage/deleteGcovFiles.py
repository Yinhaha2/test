import os
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[3]))

from cpp.scripts.Constant import mysql_test_dir

def delete_gcov_files(directory):
    """
    删除指定目录下的所有 .gcda 和 .gcov 文件。
    
    Args:
        directory: 要清理的目录路径
    """
    if not os.path.exists(directory):
        print(f"Warning: Directory does not exist: {directory}")
        return
    
    for root, dirs, files in os.walk(directory):
        for file in files:
            if file.endswith(".gcda") or file.endswith(".gcov"):
                file_path = os.path.join(root, file)
                try:
                    os.remove(file_path)
                    #print(f"Deleted: {file_path}")
                except OSError as e:
                    print(f"Warning: Could not delete {file_path}: {e}")


# 移除模块级别的执行代码 - 函数应该只在被调用时执行，而不是在导入时
# delete_gcov_files(mysql_test_dir)