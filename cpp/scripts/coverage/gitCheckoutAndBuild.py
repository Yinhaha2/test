import os
import sys
import subprocess
import shutil
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[3]))

from cpp.scripts.Constant import data_dir, mysql_build_dir, mysql_repo

# 读取 commit 版本列表
with open(os.path.join(data_dir, 'mysql_commit.txt'), 'r') as version_file:
    versions = version_file.readlines()

def run_python_script(filepath, timeout=14400):
    """
    运行 Python 脚本作为子进程，并读取输出
    返回：子进程对象、stdout、stderr、返回码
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
        try:
            stdout, stderr = process.communicate(timeout=timeout)
            return process, stdout, stderr, process.returncode
        except subprocess.TimeoutExpired:
            process.kill()
            stdout, stderr = process.communicate()
            return process, stdout, stderr, -2  # -2 表示超时终止
    except Exception as e:
        return None, "", str(e), -1

n = 1
for version in versions:
    if n > 50:
        break
    version = version.strip()
    print(f"\n========== Processing Commit: {version} ({n}) ==========")

    os.chdir(mysql_repo)
    checkout_command = ["git", "checkout", version]
    try:
        subprocess.run(checkout_command, check=True)
        print("Git checkout 成功.")
    except subprocess.CalledProcessError as e:
        print("Git checkout 失败:", e)
        continue

    # 构建目录准备
    build_path = os.path.join(mysql_build_dir, 'mysql-build2')
    if os.path.exists(build_path):
        shutil.rmtree(build_path)
    os.makedirs(build_path)
    os.chdir(build_path)

    # 构建命令（注意路径变量）
    cmake_command = [
        "cmake", "-S", mysql_repo,
        "-B", ".", "-DCMAKE_C_FLAGS=-pg",
        "-DCMAKE_CXX_FLAGS=-pg",
        "-DWITH_GROUP_REPLICATION=ON",
        "-DDOWNLOAD_BOOST=1",
        f"-DWITH_BOOST=/boost_1_73_0"
    ]

    try:
        subprocess.run(cmake_command, check=True)
        print("CMake 构建成功.")
    except subprocess.CalledProcessError as e:
        print("CMake 失败:", e)
        continue

    # 编译 MySQL
    make_command = ["make", "-j8"]
    try:
        subprocess.run(make_command, check=True)
        print("Make 编译成功.")
    except subprocess.CalledProcessError as e:
        print("Make 编译失败:", e)
        continue

    # 运行监控脚本
    process, _, _, _ = run_python_script('/perfJIT/src/python/monitor/perfsys.py', timeout=14400)
    if process:
        process.wait()
        print("监控脚本执行完成。")
    else:
        print("监控脚本启动失败。")

    # 重命名输出文件
    original_csv = os.path.join(data_dir, 'mysql_test_cpu_mem.csv')
    renamed_csv = os.path.join(data_dir, f'mysql_test_cpu_mem{n}.csv')
    if os.path.exists(original_csv):
        shutil.move(original_csv, renamed_csv)
        print(f"重命名：{original_csv} → {renamed_csv}")
    else:
        print(f"监控结果 {original_csv} 不存在，跳过。")

    n += 1

