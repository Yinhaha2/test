import json
import os
import sys
import subprocess
import time
import shutil
import psutil
import glob
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[3]))

from cpp.scripts.coverage.generateGcovFiles import generate_gcov_files
from cpp.scripts.coverage.extractFunctionsCoverage import extract_functions_coverage
from cpp.scripts.coverage.deleteGcovFiles import delete_gcov_files
from cpp.scripts.Constant import data_dir, mysql_test_dir

store_file = os.path.join(data_dir, 'mysql_shutdown_execution.json')  # data_dir is already a string from Constant


MYSQL_ROOT_PASSWORD = "mysql"

def clear_runtime_coverage_data(root_dir):
    """清理 .gcda 文件并检查 .gcno 文件。"""
    print(f"🧹 清理旧的 .gcda 文件于: {root_dir}")
    gcno_files = []
    gcda_files = []
    for dirpath, _, filenames in os.walk(root_dir):
        for fname in filenames:
            if fname.endswith('.gcda'):
                gcda_files.append(os.path.join(dirpath, fname))
                try:
                    os.remove(os.path.join(dirpath, fname))
                    print(f"  - 删除 .gcda 文件: {fname}")
                except OSError as e:
                    print(f"  - 警告: 无法删除 .gcda 文件 {fname}: {e}")
            elif fname.endswith('.gcno'):
                gcno_files.append(os.path.join(dirpath, fname))
    print(f"  - 找到 {len(gcno_files)} 个 .gcno 文件")
    print(f"  - 删除 {len(gcda_files)} 个 .gcda 文件")
    if not gcno_files:
        print(f"  - 错误: 未找到 .gcno 文件，请检查编译过程")
    return gcno_files

def trigger_server_shutdown(mysql_test_dir, password):
    """通过 mysqladmin 优雅关闭 mysqld，并强制终止残留进程。"""
    print("🔌 尝试优雅关闭 mysqld...")
    mysqladmin_path = os.path.join(mysql_test_dir, 'bin', 'mysqladmin')
    cmd = [mysqladmin_path, '-u', 'root', '--socket=/tmp/mysql.sock', 'shutdown']
    env = os.environ.copy()
    env['GCOV_PREFIX'] = mysql_test_dir
    env['GCOV_PREFIX_STRIP'] = '2'
    if password:
        env['MYSQL_PWD'] = password  # 使用环境变量传递密码
    try:
        subprocess.run(cmd, check=True, capture_output=True, text=True, env=env, timeout=30)
        print("  - mysqld 关闭成功。")
    except subprocess.CalledProcessError as e:
        if "Can't connect" in e.stderr or "failed" in e.stderr:
            print("  - mysqld 已处于关闭状态。")
        else:
            print(f"  - 警告: mysqladmin shutdown 失败: {e.stderr}")
    except subprocess.TimeoutExpired:
        print("  - 警告: mysqladmin shutdown 超时")
    
    # 强制终止残留 mysqld 进程
    for proc in psutil.process_iter(['pid', 'name']):
        if 'mysqld' in proc.info['name']:
            print(f"  - 强制终止 mysqld 进程，PID: {proc.pid}")
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except psutil.TimeoutExpired:
                proc.kill()

def start_mysqld_and_wait(mysql_test_dir, password):
    """启动 mysqld 并等待就绪。"""
    print("🚀 启动 mysqld...")
    mysqld_path = os.path.join(mysql_test_dir, 'runtime_output_directory', 'mysqld')
    if not os.path.exists(mysqld_path):
        print(f"  - 错误: mysqld 可执行文件未找到: {mysqld_path}")
        return None
    
    cmd = [
        mysqld_path,
        f"--basedir={mysql_test_dir}",
        f"--datadir={os.path.join(mysql_test_dir, 'data')}",
        "--user=root",
        "--socket=/tmp/mysql.sock",
        "--performance_schema=ON",
        "--max_connections=20000"
    ]
    
    env = os.environ.copy()
    env['GCOV_PREFIX'] = mysql_test_dir
    env['GCOV_PREFIX_STRIP'] = '2'
    if password:
        env['MYSQL_PWD'] = password
    
    try:
        mysqld_process = subprocess.Popen(cmd, env=env)
        print(f"  - mysqld 启动，PID: {mysqld_process.pid}")
    except subprocess.SubprocessError as e:
        print(f"  - 错误: mysqld 启动失败: {e}")
        return None

    # 等待 mysqld 就绪
    mysqladmin_path = os.path.join(mysql_test_dir, 'bin', 'mysqladmin')
    cmd_ping = [mysqladmin_path, '-u', 'root', '--socket=/tmp/mysql.sock', 'ping']
    
    for i in range(30):
        try:
            result = subprocess.run(cmd_ping, check=True, capture_output=True, text=True, env=env)
            if "mysqld is alive" in result.stdout:
                print(f"  - mysqld 在 {i+1} 秒后就绪")
                return mysqld_process
        except subprocess.CalledProcessError:
            time.sleep(1)
    
    print("  - 错误: mysqld 在30秒内未就绪")
    mysqld_process.kill()
    return None



test_execution = []
test_case = "mysql_shutdown"
    # 阶段 1: 清理
trigger_server_shutdown(mysql_test_dir, MYSQL_ROOT_PASSWORD)
    

    # 阶段 2: 启动 mysqld
mysqld_proc = start_mysqld_and_wait(mysql_test_dir, MYSQL_ROOT_PASSWORD)
if not mysqld_proc:
    print("  - 跳过测试: mysqld 启动失败")


clear_runtime_coverage_data(mysql_test_dir)
    

    # 阶段 4: 关闭 mysqld
trigger_server_shutdown(mysql_test_dir, MYSQL_ROOT_PASSWORD)
try:
    mysqld_proc.wait(timeout=10)
except subprocess.TimeoutExpired:
    print("  - 警告: mysqld 未及时终止，强制结束")
    mysqld_proc.kill()

    # 阶段 5: 检查 .gcda 文件
gcda_files = glob.glob(os.path.join(mysql_test_dir, '**', '*.gcda'), recursive=True)
print(f"  - 找到 {len(gcda_files)} 个 .gcda 文件")
if not gcda_files:
    print("  - 错误: 未生成 .gcda 文件，跳过覆盖率收集")

    # 阶段 6: 生成覆盖率
print("📈 生成 .gcov 文件...")
generate_gcov_files(item_dir=mysql_test_dir)

print("🔍 提取函数覆盖率...")
extract_functions_coverage(
    filename=os.path.join(data_dir, 'mysql_functions.json'),
    function_store_file=os.path.join(data_dir, 'mysql_functions_coverage.json')
)


    # 阶段 8: 解析覆盖率
function_execution_set = set()
function_execution_list = []
coverage_path = os.path.join(data_dir, 'mysql_functions_coverage.json')
    
if not os.path.exists(coverage_path):
    print(f"  - 警告: 未找到覆盖率文件: {coverage_path}")
else:
    with open(coverage_path, 'r') as f:
        try:
                json_data = json.load(f)
        except json.JSONDecodeError:
            print(f"  - 警告: 无法解析 {coverage_path}")
            json_data = []
        
    for data in json_data:
        if data.get('function_coverage') and data['function_coverage'] != '0.00%':
            function_execution_set.add(
                (data['function_name'], data['file_path'], data['start_line'], data['end_line'])
            )
        
    for fn_name, path, start, end in function_execution_set:
        function_execution_list.append({
                'test_case': test_case,
                'function_name': fn_name,
                'file_path': path,
                'start_line': start,
                'end_line': end
        })
    print(f"  - 捕获 {len(function_execution_list)} 个被覆盖的函数")

test_execution.append({
    'test_case': test_case,
    'function_execution': function_execution_list
})

# 阶段 9: 清理 .gcov 文件
print("🧹 清理 .gcov 文件...")
delete_gcov_files(directory=mysql_test_dir)

# 保存结果
with open(store_file, 'w') as f:
    json.dump(test_execution, f, indent=2)

