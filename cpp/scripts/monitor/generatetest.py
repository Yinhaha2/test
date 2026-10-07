import os
import sys

# 添加scripts目录到路径，以便从根目录导入Constant
_SCRIPTS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _SCRIPTS_DIR)

from cpp.scripts.Constant import monitor_data_dir as data_dir, monitor_mysql_test_dir as mysql_test_dir, monitor_output_script_dir as output_script_dir

# 确保输出目录存在
os.makedirs(output_script_dir, exist_ok=True)

# 读取测试用例列表
with open(os.path.join(data_dir, 'mysql_test.txt'), 'r') as f:
    test_cases = [line.strip().split()[-1] for line in f.readlines()]

# 生成对应的脚本
for i, test_case in enumerate(test_cases, start=1):
    script_name = f"unittest{i}.py"
    script_path = os.path.join(output_script_dir, script_name)
    
    with open(script_path, 'w') as script_file:
        script_file.write(f"""# {script_name}
import os
import sys
import subprocess

# 添加scripts目录到路径，以便从根目录导入Constant
_SCRIPTS_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, _SCRIPTS_DIR)

from cpp.scripts.Constant import monitor_mysql_test_dir as mysql_test_dir

test_case = "{test_case}"

os.chdir(mysql_test_dir)
for run_id in range(1, 6):
    print(f"--- Run {{run_id}}/5 ---")
    result = subprocess.run(f"ctest -R {{test_case}}", shell=True)
""")
    print(f"已生成脚本: {script_path}")

