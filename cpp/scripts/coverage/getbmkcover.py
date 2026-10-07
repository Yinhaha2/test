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

store_file = os.path.join(data_dir, 'bmk_test_execution.json')

shutdown_file = os.path.join(data_dir, 'mysql_shutdown_execution.json')
shutdown_functions = set()
if os.path.exists(shutdown_file):
    with open(shutdown_file, 'r') as f:
        shutdown_json = json.load(f)
        # shutdown_json 可能是单一测试对象，也可能是列表；统一展开
        for item in shutdown_json if isinstance(shutdown_json, list) else [shutdown_json]:
            for fn in item.get('function_execution', []):
                shutdown_functions.add((
                    fn['function_name'],
                    fn['file_path'],
                    str(fn['start_line']),
                    str(fn['end_line'])
                ))
else:
    print(f"⚠️  未找到 {shutdown_file}，将不会执行筛减。")

# 读取测试脚本路径
with open(os.path.join(data_dir, 'bmk.txt'), 'r') as txt_file:
    test_cases = [line.strip() for line in txt_file if line.strip()]

users = "2"  # 增加并发
duration = "30"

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


# 主执行逻辑
test_execution = []

for test_case in test_cases:
    test_name = os.path.splitext(os.path.basename(test_case))[0]
    print(f"\n{'='*50}\n🚀 开始执行测试: {test_name}\n{'='*50}")

    # 阶段 1: 清理
    print("🧹 清理 .gcov 文件...")
    delete_gcov_files(directory=mysql_test_dir)
    trigger_server_shutdown(mysql_test_dir, MYSQL_ROOT_PASSWORD)
    

    # 阶段 2: 启动 mysqld
    mysqld_proc = start_mysqld_and_wait(mysql_test_dir, MYSQL_ROOT_PASSWORD)
    if not mysqld_proc:
        print("  - 跳过测试: mysqld 启动失败")
        continue

    # 阶段 3: 运行 sysbench 测试
    os.chdir(mysql_test_dir)
    env = os.environ.copy()
    env['GCOV_PREFIX'] = mysql_test_dir
    env['GCOV_PREFIX_STRIP'] = '2'
    clear_runtime_coverage_data(mysql_test_dir)
    print(f"  - 运行脚本: bash {test_case} {users} {duration}")
    
    try:
        full_test_case = os.path.join("/BMK/sb_exec/", test_case)
        if not os.path.exists(full_test_case):
            print(f"  - 错误: 测试脚本不存在: {full_test_case}")
            trigger_server_shutdown(mysql_test_dir, MYSQL_ROOT_PASSWORD)
            continue
        print(f"  - 执行命令: bash {full_test_case} {users} {duration}")
        result = subprocess.run(
            ['bash', full_test_case, users, duration],
            check=False,  # 不抛出异常，允许检查输出
            capture_output=True,
            text=True,
            env=dict(os.environ, MYSQL_PWD=MYSQL_ROOT_PASSWORD)
        )
        if result.returncode != 0:
            print(f"  - 测试失败: sysbench 返回非零退出码 {result.returncode}")
            print(f"  - 错误输出: {result.stderr}")
            trigger_server_shutdown(mysql_test_dir, MYSQL_ROOT_PASSWORD)
            delete_gcov_files(directory=mysql_test_dir)
            continue
        # 检查标准输出和标准错误中是否都包含错误信息
        if "FATAL" in result.stderr or "FATAL" in result.stdout or "ERROR" in result.stderr or "ERROR" in result.stdout:
            print(f"  - 测试失败: sysbench 输出包含错误")
            print(f"  - 错误输出: {result.stderr}")
            print(f"  - 标准输出: {result.stdout}") # 同时打印 stdout 方便调试
            trigger_server_shutdown(mysql_test_dir, MYSQL_ROOT_PASSWORD)
            delete_gcov_files(directory=mysql_test_dir)
            continue
        print("  - 测试运行成功")
        print(f"  - sysbench 输出: {result.stdout}")
    except subprocess.SubprocessError as e:
        print(f"  - 测试失败: 子进程错误: {str(e)}")
        trigger_server_shutdown(mysql_test_dir, MYSQL_ROOT_PASSWORD)
        delete_gcov_files(directory=mysql_test_dir)
        continue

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
        continue

    # 阶段 6: 生成覆盖率
    print("📈 生成 .gcov 文件...")
    generate_gcov_files(item_dir=mysql_test_dir)

    print("🔍 提取函数覆盖率...")
    extract_functions_coverage(
        filename=os.path.join(data_dir, 'mysql_functions.json'),
        function_store_file=os.path.join(data_dir, 'mysql_functions_coverage.json')
    )


    # ===========================================================
    # 阶段 8: 解析覆盖率并剔除 mysqld-shutdown 函数
    # ===========================================================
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

        # 把当前测试用例真正被执行且覆盖率大于 0 的函数放入列表
        seen = set()
        for row in json_data:
            if row.get('function_coverage') and row['function_coverage'] != '0.00%':
                key = (row['function_name'], row['file_path'],
                       str(row['start_line']), str(row['end_line']))
                if key not in seen:
                    seen.add(key)
                    function_execution_list.append({
                        'test_case': test_case,
                        'function_name': row['function_name'],
                        'file_path': row['file_path'],
                        'start_line': row['start_line'],
                        'end_line': row['end_line']
                    })

        print(f"  - 捕获 {len(function_execution_list)} 个被覆盖的函数（未筛减）")

    if shutdown_functions:
        before = len(function_execution_list)
        function_execution_list = [
            fn for fn in function_execution_list
            if (fn['function_name'], fn['file_path'],
                str(fn['start_line']), str(fn['end_line'])) not in shutdown_functions
        ]
        print(f"  - 剔除与 mysqld 关闭相关函数 {before - len(function_execution_list)} 个，剩余 {len(function_execution_list)} 个")

    # ---------- 记录结果（只保存筛减后的列表） ----------
    test_execution.append({
        'test_case': test_case,
        'function_execution': function_execution_list
    })





# 保存结果
with open(store_file, 'w') as f:
    json.dump(test_execution, f, indent=2)

print(f"\n🎉 所有测试执行完毕！结果已保存到 {store_file}")
