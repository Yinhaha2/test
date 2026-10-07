import os
import sys
import json
from pathlib import Path
from typing import Optional

sys.path.append(str(Path(__file__).resolve().parents[3]))

# 不再在模块级别导入 mysql_test_dir，改为从函数参数传入
# from cpp.scripts.Constant import mysql_test_dir, data_dir


def find_file(root_dir, target_file_name):  # 在给定文件目录下找gcov文件并返回文件路径
    for dirpath, dirnames, filenames in os.walk(root_dir):
        for filename in filenames:
            if filename == target_file_name:
                return os.path.join(dirpath, filename)
    return None


def extract_functions_coverage(
    filename=None, 
    function_store_file=None, 
    test_dir=None,
    data_dir=None
):
    """
    提取函数覆盖率数据。
    
    Args:
        filename: 函数定义 JSON 文件路径
        function_store_file: 输出覆盖率 JSON 文件名（将保存在 data_dir 中）
        test_dir: 测试目录路径（包含 .gcov 文件）
        data_dir: 数据目录路径（用于保存输出文件）
    """
    # 读取JSON数据
    with open(filename, 'r') as f:
        json_data = json.load(f)

    # 如果没有提供 test_dir，尝试从 Constant 获取（向后兼容）
    if test_dir is None:
        try:
            from cpp.scripts.Constant import GENERIC_COVERAGE_TEST_DIR
            test_dir = str(GENERIC_COVERAGE_TEST_DIR)
        except ImportError:
            try:
                from cpp.scripts.Constant import mysql_test_dir
                test_dir = mysql_test_dir
            except ImportError:
                raise ValueError("test_dir must be provided or available in Constant.py")
    
    # 如果没有提供 data_dir，尝试从 Constant 获取（向后兼容）
    if data_dir is None:
        try:
            from cpp.scripts.Constant import GENERIC_COVERAGE_DATA_DIR
            data_dir = str(GENERIC_COVERAGE_DATA_DIR)
        except ImportError:
            try:
                from cpp.scripts.Constant import data_dir as _data_dir
                data_dir = str(_data_dir)
            except ImportError:
                data_dir = os.path.dirname(filename)  # 默认使用 filename 所在目录

    functions = []
    # for line in json_data.strip().split('\n'):
    for data in json_data:
        function_coverage = 0.0
        n = 0
        exec_lines = 0  # 函数实际执行行数
        total_lines = 0  # 函数总共行数
        function_name = data['function_name']  # 函数名
        file_path = data['file_path']  # 文件路径
        start_line = data['start_line']  # 起始行
        end_line = data['end_line']  # 结束行
        gcov_file_name = file_path.split("/")[-1] + ".gcov"  # 要找的gcov文件名
        #print(file_path)
        # 使用传入的 test_dir 而不是硬编码的 mysql_test_dir
        gcov_file_path = find_file(os.path.join(test_dir, file_path.split("/")[0]),
                                   gcov_file_name)
        if gcov_file_path!=None:
            try:
                with open(os.path.join(gcov_file_path), 'r', errors='ignore') as gcov_file:
                    resultlines = gcov_file.readlines()
                    found_one = True  # 设计一个标志，如果找到起始行则开始计数
                    for resultline in resultlines:
                        if (len(resultline.split(":"))) >= 2:
                            if resultline.split(":")[1].strip() == str(start_line):
                                found_one = False
                            if found_one:
                                continue
                            if resultline.split(":")[0] != "        -":
                                total_lines += 1
                            if resultline.split(":")[0] != "    #####" and resultline.split(":")[0] != "        -":
                                exec_lines += 1
                            if resultline.split(":")[1].strip() == str(end_line):
                                break
                    if total_lines != 0:
                        function_coverage = exec_lines / total_lines * 100  # 计算函数覆盖率
            except FileNotFoundError:
                n = n + 1
                # print(file_path + "对应的gcov文件不存在")
            if "{:.2f}%".format(function_coverage) !="0.00%":
                functions.append({"function_name": function_name, "file_path": file_path, "start_line": str(start_line),
                                "end_line": str(end_line), "function_coverage": "{:.2f}%".format(function_coverage)})
    if function_store_file:
        with open(os.path.join(data_dir, function_store_file), 'w') as f:
            json.dump(functions, f)
    
    return functions

# 移除模块级别的执行代码 - 函数应该只在被调用时执行，而不是在导入时
# extract_functions_coverage(filename=os.path.join(data_dir, 'mysql_functions.json'),
#                                function_store_file='mysql_functions_coverage.json')
