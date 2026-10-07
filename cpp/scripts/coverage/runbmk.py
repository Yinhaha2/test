import os
import sys
import subprocess
import shutil
import json
import time
import psutil
import csv
import re
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[3]))

from cpp.scripts.Constant import data_dir, mysql_test_dir, mysql_repo, mysql_build_dir

# --- Configuration Constants ---
MYSQL_ROOT_PASSWORD = "mysql"
USERS = "2"
DURATION = "30"
SCRIPT_DIR = Path("/BMK/sb_exec/")
data_dir = Path(data_dir)
mysql_test_dir, mysql_repo, mysql_build_dir = Path(mysql_test_dir), Path(mysql_repo), Path(mysql_build_dir)

# Define file paths
SQL_PERFORMANCE_CSV = data_dir / 'sql_performance_40.csv'
COMMIT_LIST_FILE = data_dir / 'bmk_commit.txt'
COVERAGE_FILE = data_dir / 'bmk_test_covered_code_changes.json'

# --- Helper Functions ---
def run_command(command, env=None, cwd=None, check=True, timeout=None):
    """Run a command with error handling and logging."""
    command_str = [str(item) for item in command]
    print(f"  - Running command: {' '.join(command_str)}")
    try:
        result = subprocess.run(
            command_str,
            check=check,
            capture_output=True,
            text=True,
            env=env or os.environ,
            cwd=cwd,
            timeout=timeout
        )
        return result
    except subprocess.CalledProcessError as e:
        print(f"  - Error: Command failed with return code {e.returncode}")
        print(f"  - Stdout: {e.stdout}")
        print(f"  - Stderr: {e.stderr}")
        return None
    except subprocess.TimeoutExpired as e:
        print(f"  - Error: Command timed out after {timeout}s")
        print(f"  - Stdout: {e.stdout.decode('utf-8') if e.stdout else 'None'}")
        print(f"  - Stderr: {e.stderr.decode('utf-8') if e.stderr else 'None'}")
        raise  # Re-raise to allow caller to handle timeout
    except FileNotFoundError:
        print(f"  - Error: Command or program '{command[0]}' not found.")
        return None

def parse_sql_stats(stats_text, test_case):
    """Parse performance statistics from sysbench output."""
    stats = {'test_case': test_case}
    patterns = {
        'throughput': r'Throughput:\s*events/s \(eps\):\s*([\d.]+)\s*time elapsed:\s*([\d.]+)s\s*total number of events:\s*(\d+)',
        'latency': r'Latency \(ms\):\s*min:\s*([\d.]+)\s*avg:\s*([\d.]+)\s*max:\s*([\d.]+)\s*95th percentile:\s*([\d.]+)\s*sum:\s*([\d.]+)',
        'fairness': r'Threads fairness:\s*events \(avg/stddev\):\s*([\d.]+)/([\d.]+)\s*execution time \(avg/stddev\):\s*([\d.]+)/([\d.]+)'
    }
    
    throughput_match = re.search(patterns['throughput'], stats_text, re.MULTILINE)
    if throughput_match:
        stats.update({
            'events_per_sec': float(throughput_match.group(1)),
            'time_elapsed': float(throughput_match.group(2)),
            'total_events': int(throughput_match.group(3))
        })

    latency_match = re.search(patterns['latency'], stats_text, re.MULTILINE)
    if latency_match:
        stats.update({
            'latency_min': float(latency_match.group(1)),
            'latency_avg': float(latency_match.group(2)),
            'latency_max': float(latency_match.group(3)),
            'latency_95th_percentile': float(latency_match.group(4)),
            'latency_sum': float(latency_match.group(5))
        })

    fairness_match = re.search(patterns['fairness'], stats_text, re.MULTILINE)
    if fairness_match:
        stats.update({
            'events_avg': float(fairness_match.group(1)),
            'events_stddev': float(fairness_match.group(2)),
            'execution_time_avg': float(fairness_match.group(3)),
            'execution_time_stddev': float(fairness_match.group(4))
        })
        
    if len(stats) == 1:  # Only test_case, parsing failed
        print(f"  - Warning: No statistics parsed from sysbench output.")
    return stats

def trigger_server_shutdown(mysql_install_dir, password):
    """Attempt to gracefully shut down mysqld, fallback to force kill."""
    print("🔌 Attempting to shut down mysqld...")
    mysqladmin_path = mysql_install_dir / 'bin' / 'mysqladmin'
    if not mysqladmin_path.exists():
        print(f"  - Warning: mysqladmin not found at {mysqladmin_path}, cannot gracefully shut down.")
    else:
        cmd = [mysqladmin_path, '-u', 'root', '--socket=/tmp/mysql.sock', 'shutdown']
        env = os.environ.copy()
        if password:
            env['MYSQL_PWD'] = password
        
        result = run_command(cmd, env=env, check=False, timeout=120)
        if result and result.returncode == 0:
            print("  - mysqld shut down successfully.")
            time.sleep(1)  # Wait for process to fully exit
        elif result and ("Can't connect" in result.stderr or "failed" in result.stderr):
            print("  - mysqld appears to be already stopped.")
        else:
            print("  - Warning: mysqladmin shutdown command failed, attempting force kill.")

    # Check and force kill any remaining mysqld processes
    for proc in psutil.process_iter(['pid', 'name']):
        if 'mysqld' in proc.info['name']:
            try:
                p = psutil.Process(proc.info['pid'])
                print(f"  - Found lingering mysqld process (PID: {p.pid}), force killing...")
                p.terminate()
                p.wait(timeout=5)
            except psutil.NoSuchProcess:
                continue
            except psutil.TimeoutExpired:
                print(f"  - Warning: Terminate timed out, force killing process (PID: {p.pid}).")
                p.kill()
            print("  - Process terminated.")

def start_mysqld_and_wait(mysql_install_dir, password):
    """Start mysqld and wait for it to become ready."""
    print(" Starting mysqld...")
    mysqld_path = mysql_install_dir / 'runtime_output_directory' / 'mysqld'
    if not mysqld_path.exists():
        print(f"  - Error: mysqld executable not found: {mysqld_path}")
        return None

    cmd = [
        mysqld_path,
        f"--basedir={mysql_install_dir}",
        f"--datadir={mysql_install_dir / 'data'}",
        "--user=root",
        "--socket=/tmp/mysql.sock",
        "--performance_schema=ON",
        "--max_connections=20000"
    ]
    
    try:
        mysqld_process = subprocess.Popen([str(c) for c in cmd])
        print(f"  - mysqld process started, PID: {mysqld_process.pid}")
    except (subprocess.SubprocessError, FileNotFoundError) as e:
        print(f"  - Error: Failed to start mysqld: {e}")
        return None

    # Check if mysqld is ready using mysqladmin ping
    mysqladmin_path = mysql_install_dir / 'bin' / 'mysqladmin'
    cmd_ping = [mysqladmin_path, '-u', 'root', '--socket=/tmp/mysql.sock', 'ping']
    env = os.environ.copy()
    if password:
        env['MYSQL_PWD'] = password

    for i in range(30):  # Wait up to 30 seconds
        time.sleep(1)
        result = run_command(cmd_ping, env=env, check=False)
        if result and "mysqld is alive" in result.stdout:
            print(f"  - mysqld is ready after {i+1} seconds.")
            return mysqld_process

    print("  - Error: mysqld failed to become ready within 30 seconds.")
    mysqld_process.kill()
    return None

def prepare_database(mysql_install_dir, password):
    """Initialize database, set password, and create sysbench database."""
    print("  Preparing database environment...")
    datadir = mysql_install_dir / 'data'
    mysqld_path = mysql_install_dir / 'runtime_output_directory' / 'mysqld'
    mysql_path = mysql_install_dir / 'bin' / 'mysql'

    if datadir.exists():
        print("  - Data directory exists, cleaning up...")
        shutil.rmtree(datadir)
    datadir.mkdir()

    # 1. Initialize database
    print("  - Step 1/4: Initializing database...")
    init_cmd = [mysqld_path, '--initialize-insecure', f'--basedir={mysql_install_dir}', f'--datadir={datadir}', '--user=root']
    if not run_command(init_cmd):
        return False
    
    # 2. Start mysqld
    print("  - Step 2/4: Starting mysqld for configuration...")
    mysqld_proc = start_mysqld_and_wait(mysql_install_dir, None)  # No password initially
    if not mysqld_proc:
        return False

    # 3. Set password and create database
    print("  - Step 3/4: Setting root password and creating sysbench database...")
    setup_queries = (
        f"ALTER USER 'root'@'localhost' IDENTIFIED BY '{password}'; "
        f"ALTER USER 'root'@'localhost' IDENTIFIED WITH mysql_native_password BY '{password}'; "
        "CREATE DATABASE IF NOT EXISTS sysbench; "
        "FLUSH PRIVILEGES;"
    )
    setup_cmd = [mysql_path, '-u', 'root', '--socket=/tmp/mysql.sock', '-e', setup_queries]
    if not run_command(setup_cmd):
        trigger_server_shutdown(mysql_install_dir, None)
        return False

    # 4. Shut down mysqld
    print("  - Step 4/4: Shutting down mysqld, preparation complete.")
    trigger_server_shutdown(mysql_install_dir, password)
    try:
        mysqld_proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        print("  - Warning: mysqld did not terminate in time, forcing kill.")
        mysqld_proc.kill()
        
    return True

def run_sysbench_prepare(mysql_install_dir, password):
    """Run sysbench prepare scripts to populate data with a 5-minute timeout per script."""
    print(" Running sysbench data population scripts...")
    # Start mysqld for sysbench
    mysqld_proc = start_mysqld_and_wait(mysql_install_dir, password)
    if not mysqld_proc:
        return False

    success = True
    env = os.environ.copy()
    env['MYSQL_PWD'] = password
    
    # Run prepare scripts
    prepare_scripts = [
        "/BMK/sb_exec/sb11-Prepare_10M_8tab-InnoDB.sh"
    ]
    for script in prepare_scripts:
        if not Path(script).exists():
            print(f"  - Warning: Prepare script {script} not found, skipping.")
            continue
        
        try:
            # Run script with a 5-minute (300 seconds) timeout
            result = run_command(['bash', script, "32"], env=env, check=False, timeout=300)
            if result and result.returncode == 0:
                print(f"  - Script {script} completed successfully.")
            else:
                print(f"  - Error: Script {script} returned non-zero exit code.")
                success = False
                break
        except subprocess.TimeoutExpired as e:
            print(f"  - Warning: Script {script} timed out after 5 minutes, considered successful.")
            print(f"    - Stdout: {e.stdout.decode('utf-8') if e.stdout else 'None'}")
            print(f"    - Stderr: {e.stderr.decode('utf-8') if e.stderr else 'None'}")
            # Timeout is considered successful, continue to next script

    # Clean up lingering database connections
    print("  - Cleaning up lingering database connections...")
    try:
        mysqladmin_path = mysql_install_dir / 'bin' / 'mysqladmin'
        cmd_processlist = [mysqladmin_path, '-u', 'root', '--socket=/tmp/mysql.sock', 'processlist']
        cmd_kill = [mysqladmin_path, '-u', 'root', '--socket=/tmp/mysql.sock', 'kill', 'all']
        run_command(cmd_processlist, env=env, check=False, timeout=10)
        run_command(cmd_kill, env=env, check=False, timeout=10)
    except Exception as e:
        print(f"  - Warning: Failed to clean up connections: {e}")

    # Shut down mysqld
    print("🔌 Attempting to shut down mysqld...")
    try:
        trigger_server_shutdown(mysql_install_dir, password)
    except subprocess.TimeoutExpired as e:
        print(f"  - Warning: mysqladmin shutdown timed out after 60 seconds: {e}")

    try:
        mysqld_proc.wait(timeout=120)  # 增加等待时间
        print("  - mysqld shut down successfully.")
    except subprocess.TimeoutExpired:
        print("  - Warning: mysqld did not terminate in time, forcing kill.")
        mysqld_proc.kill()
        try:
            mysqld_proc.wait(timeout=10)
            print("  - Process terminated.")
        except subprocess.TimeoutExpired:
            print("  - Error: Failed to terminate mysqld process.")
            success = False
    return success

def process_test_cases(affected_tests, mysql_install_dir, commit_hash):
    """Run affected test cases and collect performance data."""
    sql_csv_columns = [
        'commit_hash', 'test_case', 'events_per_sec', 'time_elapsed', 'total_events',
        'latency_min', 'latency_avg', 'latency_max', 'latency_95th_percentile', 'latency_sum',
        'events_avg', 'events_stddev', 'execution_time_avg', 'execution_time_stddev'
    ]
    is_first_sql_write = not SQL_PERFORMANCE_CSV.exists()

    for test_name, test_path in affected_tests:
        print(f"\n{'-'*20} Running test: {test_name} {'-'*20}")
        
        # 1. Ensure mysqld is shut down
        trigger_server_shutdown(mysql_install_dir, MYSQL_ROOT_PASSWORD)

        # 2. Start mysqld
        mysqld_proc = start_mysqld_and_wait(mysql_install_dir, MYSQL_ROOT_PASSWORD)
        if not mysqld_proc:
            print(f"  - Skipping test {test_name}: mysqld failed to start.")
            continue

        # 3. Run sysbench test
        full_test_path = SCRIPT_DIR / test_path
        print(f"  - Running script: bash {full_test_path} {USERS} {DURATION}")
        
        if not full_test_path.exists():
            print(f"  - Error: Test script not found: {full_test_path}")
            trigger_server_shutdown(mysql_install_dir, MYSQL_ROOT_PASSWORD)
            continue
            
        env = os.environ.copy()
        env['MYSQL_PWD'] = MYSQL_ROOT_PASSWORD
        
        result = run_command(['bash', str(full_test_path), USERS, DURATION], env=env, check=False)

        # 4. Shut down mysqld
        trigger_server_shutdown(mysql_install_dir, MYSQL_ROOT_PASSWORD)
        try:
            mysqld_proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            print("  - Warning: mysqld did not terminate in time, forcing kill.")
            mysqld_proc.kill()

        # 5. Analyze and save results
        if not result or result.returncode != 0 or "FATAL" in result.stdout or "FATAL" in result.stderr:
            print(f"  - Test failed: sysbench returned non-zero exit code or contains FATAL errors.")
            continue
        
        print("  - Test executed successfully, parsing output...")
        stats = parse_sql_stats(result.stdout, test_name)
        stats['commit_hash'] = commit_hash
        
        # Write to CSV
        try:
            with open(SQL_PERFORMANCE_CSV, 'a', newline='') as f:
                writer = csv.DictWriter(f, fieldnames=sql_csv_columns)
                if is_first_sql_write:
                    writer.writeheader()
                    is_first_sql_write = False
                writer.writerow({k: v for k, v in stats.items() if k in sql_csv_columns})
            print(f"  - Performance data appended to {SQL_PERFORMANCE_CSV}")
        except IOError as e:
            print(f"  - Error: Failed to write to CSV file: {e}")

# --- Main Execution Logic ---
def main():
    """Main execution function to orchestrate all steps."""
    # Check if required files and directories exist
    if not all([COMMIT_LIST_FILE.exists(), COVERAGE_FILE.exists(), mysql_repo.is_dir()]):
        print("Error: Missing required files or directories. Please check the following paths:")
        print(f" - Commit list: {COMMIT_LIST_FILE}")
        print(f" - Coverage JSON: {COVERAGE_FILE}")
        print(f" - MySQL source repository: {mysql_repo}")
        return

    # Read commit versions
    with open(COMMIT_LIST_FILE, 'r') as f:
        versions = [line.strip() for line in f if line.strip()]
    
    # Read affected test cases
    with open(COVERAGE_FILE, 'r') as f:
        test_coverage_data = json.load(f)

    # Create a mapping from commit hash to test cases
    commit_to_tests_map = {}
    for entry in test_coverage_data:
        commit = entry.get('commit_hash')
        test_script = entry.get('test_case')
        if commit and test_script:
            test_name = Path(test_script).stem
            if commit not in commit_to_tests_map:
                commit_to_tests_map[commit] = set()
            commit_to_tests_map[commit].add((test_name, test_script))

    # Process each version
    for i, version in enumerate(versions[:40], 1):  # Limit to 40 versions
        print(f"\n{'='*25} Processing Commit: {version} ({i}/{len(versions[:40])}) {'='*25}")

        # 1. Find affected test cases
        affected_tests = list(commit_to_tests_map.get(version, []))
        if not affected_tests:
            print(f"  - Info: No test cases found for this commit in {COVERAGE_FILE.name}, skipping.")
            continue

        # 2. Switch Git commit
        if not run_command(["git", "checkout", version], cwd=mysql_repo):
            print(f"  - Git checkout failed, skipping this version.")
            continue
        print("  - Git checkout successful.")

        # 3. Prepare build directory
        build_path = mysql_build_dir / f'mysql-build1'
        if build_path.exists():
            print(f"  - Cleaning old build directory: {build_path}")
            shutil.rmtree(build_path)
        build_path.mkdir(parents=True)
        print(f"  - Created new build directory: {build_path}")

        # 4. Build MySQL (CMake + Make)
        print("  - Starting MySQL build...")
        cmake_command = [
            "cmake", "-S", "/mysql-server", "-B", ".",
            "-DCMAKE_BUILD_TYPE=Debug",
            "-DCMAKE_C_FLAGS=-g -pg -finstrument-functions --coverage -Wno-error=return-type -Wno-error=unused-label",
            "-DCMAKE_CXX_FLAGS=-g -pg -finstrument-functions --coverage -Wno-error=return-type -Wno-error=unused-label",
            "-DWITH_DEBUG=1",
            "-DWITH_GROUP_REPLICATION:BOOL=ON",
            "-DDOWNLOAD_BOOST=1",
            "-DWITH_BOOST=/boost_1_73_0"
        ]
        if not run_command(cmake_command, cwd=build_path):
            print(f"  - CMake configuration failed, skipping this version.")
            continue
        
        nproc = os.cpu_count() or 8
        if not run_command(["make", f"-j{nproc}"], cwd=build_path, timeout=3600):  # 1 hour timeout
            print(f"  - Make compilation failed, skipping this version.")
            continue
        print("  - MySQL built successfully.")

        # 5. Prepare database (initialize and populate data)
        if not prepare_database(build_path, MYSQL_ROOT_PASSWORD):
            print(f"  - Database initialization failed, skipping this version.")
            continue
        
        if not run_sysbench_prepare(build_path, MYSQL_ROOT_PASSWORD):
            print(f"  - Sysbench data population failed, skipping this version.")
            continue
        
        # 6. Run all affected test cases
        process_test_cases(affected_tests, build_path, version)

    print(f"\n All versions processed, performance data saved to {SQL_PERFORMANCE_CSV}")

if __name__ == "__main__":
    mysql_build_dir.mkdir(exist_ok=True)
    main()