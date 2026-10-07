import json, os, subprocess
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[3]))

from cpp.scripts.coverage.generateGcovFiles import generate_gcov_files
from cpp.scripts.coverage.extractFunctionsCoverage import extract_functions_coverage
from cpp.scripts.coverage.deleteGcovFiles import delete_gcov_files
from cpp.scripts.coverage.getFunctions import  generate_functions_files
from cpp.scripts.Constant import data_dir, mysql_repo, mysql_test_dir

store_file = os.path.join(data_dir, 'test_execution.json')
# 读取TXT文件中的内容
with open(os.path.join(data_dir, 'mysql_test.txt'), 'r') as txt_file:
    test_cases = txt_file.readlines()
generate_functions_files(item_dir =mysql_repo,functions_store_file ='mysql_functions.json')
# 处理读取到的内容，将其转换为列表（或其他数据结构，根据需要）
test_cases_list = [test_case.split()[-1] for test_case in test_cases]
# print(test_cases_list)
test_execution = []
for test_case in test_cases_list:
    function_execution_set = set()
    function_execution_list = []
    os.chdir(mysql_test_dir)
    for i in range(1):
        ctest_command = "ctest -R " + test_case
        try:
            result = subprocess.run(ctest_command, shell=True, check=True)
            # 输出CTest的执行结果
            if result.returncode == 0:
                print("CTest测试运行成功.")
            else:
                print(f"CTest测试运行失败. 返回代码: {result.returncode}")
        except Exception as e:
            print(f"发生错误: {e}")
    generate_gcov_files(item_dir=mysql_test_dir)
    extract_functions_coverage(filename=os.path.join(data_dir, 'mysql_functions.json'),
                               function_store_file='mysql_functions_coverage.json')
    delete_gcov_files(directory=mysql_test_dir)
    with open(os.path.join(data_dir, 'mysql_functions_coverage.json'), 'r') as f:
        json_data = json.load(f)

    for data in json_data:
        if str(data["function_coverage"]) != "0.00%":
            function_execution_set.add((data["function_name"], data["file_path"],
                                        data["start_line"],
                                        data["end_line"]))
    for item in function_execution_set:
        function_execution_list.append({"test_case": test_case,"function_name": item[0], "file_path": item[1],
                                        "start_line": item[2],
                                        "end_line": item[3]})
    test_execution.append({"test_case": test_case, "function_execution": function_execution_list})

with open(os.path.join(data_dir, store_file), 'w') as f:
    json.dump(test_execution, f)
