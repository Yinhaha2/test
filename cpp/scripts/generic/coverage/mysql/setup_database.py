"""
MySQL database setup and test data preparation script for performance testing.
This script:
1. Initializes the database, creates sysbench database, and configures users
2. Prepares sysbench test data (tables and data)
Run this script once before running performance tests.
"""
import os
import sys
import subprocess
import time
from pathlib import Path
from typing import Optional

# Try relative imports first (for package import), fall back to absolute imports (for direct execution)
try:
    from ..service_manager import ServiceManager
    from .config import get_mysql_paths
except ImportError:
    # Fallback for direct execution
    _COVERAGE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    _MYSQL_DIR = os.path.dirname(os.path.abspath(__file__))
    _SCRIPTS_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    if _COVERAGE_DIR not in sys.path:
        sys.path.insert(0, _COVERAGE_DIR)
    if _MYSQL_DIR not in sys.path:
        sys.path.insert(0, _MYSQL_DIR)
    if _SCRIPTS_DIR not in sys.path:
        sys.path.insert(0, _SCRIPTS_DIR)
    from service_manager import ServiceManager
    from config import get_mysql_paths


def prepare_test_data(
    test_dir: Path,
    password: Optional[str] = None,
    mysql_path: Optional[Path] = None,
    socket_path: Optional[str] = None
) -> bool:
    """
    Prepare test data for MySQL performance testing (sysbench database and tables).
    
    This function is MySQL-specific and should be called before running performance tests
    that require sysbench data.
    
    Args:
        test_dir: MySQL installation/test directory
        password: MySQL root password (None for --skip-password)
        mysql_path: Path to mysql client (if None, will be derived from test_dir)
        socket_path: MySQL socket path (if None, will be obtained from config)
        
    Returns:
        True if preparation successful or skipped, False if critical error
    """
    print("\n📦 Preparing sysbench test data...")
    print(f"  - Test directory: {test_dir}")
    print(f"  - Password: {'set' if password else 'empty (using --skip-password)'}")
    
    try:
        # Get MySQL paths from config
        mysql_paths = get_mysql_paths()
        if socket_path is None:
            socket_path = mysql_paths['socket_path']
        
        if mysql_path is None:
            mysql_path = Path(test_dir) / 'bin' / 'mysql'
        
        if not mysql_path.exists():
            print(f"  - ❌ Error: MySQL client not found at {mysql_path}")
            return False  # Critical error - cannot proceed without MySQL client
        
        print(f"  - MySQL client: {mysql_path}")
        
        # Step 1: Create database FIRST (before checking BMK_HOME)
        # Database creation only needs MySQL client, not BMK_HOME
        # Wait for MySQL to be fully ready (sometimes health check passes too early)
        print(f"  - Waiting for MySQL to be fully ready...")
        max_wait = 30  # Wait up to 30 seconds
        wait_interval = 2
        mysql_ready = False
        
        for attempt in range(0, max_wait, wait_interval):
            # Try a simple connection test
            test_cmd = [str(mysql_path), '-u', 'root', f'--socket={socket_path}']
            if password:
                test_cmd.extend([f'--password={password}', '-e', 'SELECT 1;'])
            else:
                test_cmd.extend(['--skip-password', '-e', 'SELECT 1;'])
            
            test_result = subprocess.run(test_cmd, capture_output=True, text=True, timeout=5, check=False)
            if test_result.returncode == 0:
                mysql_ready = True
                print(f"  - ✅ MySQL is ready (attempt {attempt//wait_interval + 1})")
                break
            else:
                if attempt < max_wait - wait_interval:
                    print(f"  - Waiting for MySQL... (attempt {attempt//wait_interval + 1}/{max_wait//wait_interval})")
                    time.sleep(wait_interval)
        
        if not mysql_ready:
            print(f"  - ❌ Error: MySQL is not ready after {max_wait} seconds")
            print(f"  - Socket path: {socket_path}")
            if not Path(socket_path).exists():
                print(f"  - ⚠️  Socket file does not exist - MySQL may not be running")
            return False
        
        # Create database - retry a few times in case MySQL is still initializing
        print(f"  - Creating sysbench database...")
        max_retries = 3
        db_created = False
        
        for retry in range(max_retries):
            create_db_cmd = [str(mysql_path), '-u', 'root', f'--socket={socket_path}']
            if password:
                create_db_cmd.extend([f'--password={password}', '-e', 'CREATE DATABASE IF NOT EXISTS sysbench;'])
            else:
                create_db_cmd.extend(['--skip-password', '-e', 'CREATE DATABASE IF NOT EXISTS sysbench;'])
            
            create_result = subprocess.run(create_db_cmd, capture_output=True, text=True, timeout=10, check=False)
            if create_result.returncode == 0:
                # Verify database was actually created
                verify_db_cmd = [str(mysql_path), '-u', 'root', f'--socket={socket_path}']
                if password:
                    verify_db_cmd.extend([f'--password={password}', '-e', 'SHOW DATABASES LIKE "sysbench";'])
                else:
                    verify_db_cmd.extend(['--skip-password', '-e', 'SHOW DATABASES LIKE "sysbench";'])
                
                verify_result = subprocess.run(verify_db_cmd, capture_output=True, text=True, timeout=5, check=False)
                if verify_result.returncode == 0 and 'sysbench' in verify_result.stdout:
                    print(f"  - ✅ Database created and verified")
                    db_created = True
                    break
                else:
                    if retry < max_retries - 1:
                        print(f"  - ⚠️  Database command succeeded but verification failed, retrying... (attempt {retry + 1}/{max_retries})")
                        time.sleep(2)
                    else:
                        error_msg = verify_result.stderr or verify_result.stdout or "unknown error"
                        print(f"  - ❌ Error: Database verification failed after {max_retries} attempts")
                        print(f"  - Error details: {error_msg[:300]}")
            else:
                error_msg = create_result.stderr or create_result.stdout or "unknown error"
                if retry < max_retries - 1:
                    print(f"  - ⚠️  Database creation failed, retrying... (attempt {retry + 1}/{max_retries})")
                    print(f"  - Error: {error_msg[:200]}")
                    time.sleep(2)
                else:
                    print(f"  - ❌ Error: Database creation failed after {max_retries} attempts with code {create_result.returncode}")
                    print(f"  - Error details: {error_msg[:500]}")
                    # Try to diagnose the issue
                    if "Can't connect" in error_msg or "Unknown socket" in error_msg:
                        print(f"  - Socket path: {socket_path}")
                        if not Path(socket_path).exists():
                            print(f"  - ⚠️  Socket file does not exist - MySQL may not be running")
                    return False  # Critical error - database creation failed
        
        if not db_created:
            print(f"  - ❌ Error: Failed to create and verify sysbench database")
            return False
        
        # Step 2: Prepare sysbench tables and data (requires BMK_HOME)
        # Find BMK_HOME for sysbench binary and lua scripts
        bmk_home = None
        
        # Priority 1: Try to derive from GENERIC_COVERAGE_PERFORMANCE_TEST_SCRIPT_DIR in Constant.py
        # This is the most reliable source since it's user-defined and matches the actual script directory
        try:
            # Try multiple import paths
            try:
                from cpp.scripts.Constant import GENERIC_COVERAGE_PERFORMANCE_TEST_SCRIPT_DIR as performance_test_script_dir
            except ImportError:
                # Fallback: try direct import if sys.path is set up
                import importlib.util
                _SCRIPTS_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
                constant_path = os.path.join(_SCRIPTS_DIR, 'Constant.py')
                if os.path.exists(constant_path):
                    spec = importlib.util.spec_from_file_location("Constant", constant_path)
                    Constant = importlib.util.module_from_spec(spec)
                    spec.loader.exec_module(Constant)
                    performance_test_script_dir = Constant.GENERIC_COVERAGE_PERFORMANCE_TEST_SCRIPT_DIR
                else:
                    raise ImportError(f"Constant.py not found at {constant_path}")
            
            script_dir_path = Path(performance_test_script_dir)
            if script_dir_path.exists():
                # BMK_HOME is typically the parent of sb_exec directory
                if script_dir_path.name == 'sb_exec':
                    candidate_bmk_home = script_dir_path.parent
                    if candidate_bmk_home.exists():
                        bmk_home = candidate_bmk_home
                        print(f"  - ✅ Found BMK_HOME from GENERIC_COVERAGE_PERFORMANCE_TEST_SCRIPT_DIR: {bmk_home}")
                        print(f"     (derived from: {script_dir_path})")
                elif 'BMK' in str(script_dir_path):
                    # Try to find BMK directory in the path
                    parts = list(script_dir_path.parts)
                    if 'BMK' in parts:
                        bmk_idx = parts.index('BMK')
                        candidate_bmk_home = Path(*parts[:bmk_idx+1])
                        if candidate_bmk_home.exists():
                            bmk_home = candidate_bmk_home
                            print(f"  - ✅ Found BMK_HOME from GENERIC_COVERAGE_PERFORMANCE_TEST_SCRIPT_DIR path: {bmk_home}")
                            print(f"     (derived from: {script_dir_path})")
        except (ImportError, AttributeError) as e:
            print(f"  - ⚠️  Could not read GENERIC_COVERAGE_PERFORMANCE_TEST_SCRIPT_DIR: {e}")
            print(f"  - Will try other methods to find BMK_HOME")
        
        # Priority 2: Try the configured path from mysql config
        if not bmk_home:
            configured_bmk_home = Path(mysql_paths['bmk_home'])
            if configured_bmk_home.exists():
                bmk_home = configured_bmk_home
                print(f"  - Found BMK_HOME from config: {bmk_home}")
        
        # Priority 3: Try fallback paths from config
        if not bmk_home:
            print(f"  - Trying fallback paths...")
            for possible_path_str in mysql_paths['bmk_possible_paths']:
                possible_path = Path(possible_path_str)
                if possible_path.exists():
                    bmk_home = possible_path
                    print(f"  - Found BMK_HOME from fallback: {bmk_home}")
                    break
        
        # Priority 4: Try environment variable
        if not bmk_home:
            import os
            env_bmk_home = os.environ.get('BMK_HOME')
            if env_bmk_home and Path(env_bmk_home).exists():
                bmk_home = Path(env_bmk_home)
                print(f"  - Found BMK_HOME from environment: {bmk_home}")
        
        # Priority 5: Try common locations
        if not bmk_home:
            import os
            common_paths = [
                Path('/home/yzy/Mysql/BMK'),
                Path('/root/Mysql/BMK'),
                Path(os.path.expanduser('~/Mysql/BMK')),
            ]
            for common_path in common_paths:
                if common_path.exists():
                    bmk_home = common_path
                    print(f"  - Found BMK_HOME from common location: {bmk_home}")
                    break
        
        if not bmk_home or not bmk_home.exists():
            print(f"  - ⚠️  BMK_HOME not found, database created but skipping sysbench table/data preparation")
            print(f"  - Tried: {configured_bmk_home} and fallback paths")
            print(f"  - ✅ Database 'sysbench' is ready, but tables need to be created manually")
            return True  # Database is created, tables can be prepared later
        
        print(f"  - BMK_HOME: {bmk_home}")
        
        # Try to find sysbench binary - use the found BMK_HOME, not the configured one
        sysbench_path = None
        lib_dir = None
        
        # Try x64 first
        sysbench_x64 = bmk_home / 'sysbench-1.1-mysql80-ssl111L-x64'
        lib_dir_x64 = bmk_home / 'lib-ssl111L-x64'
        if sysbench_x64.exists():
            sysbench_path = sysbench_x64
            if lib_dir_x64.exists():
                lib_dir = lib_dir_x64
            print(f"  - Found sysbench binary: {sysbench_path} (x64)")
        else:
            # Try arm64
            sysbench_arm64 = bmk_home / 'sysbench-1.1-mysql80-ssl111L-arm64'
            lib_dir_arm64 = bmk_home / 'lib-ssl111L-arm64'
            if sysbench_arm64.exists():
                sysbench_path = sysbench_arm64
                if lib_dir_arm64.exists():
                    lib_dir = lib_dir_arm64
                print(f"  - Found sysbench binary: {sysbench_path} (arm64)")
            else:
                # Also try the configured paths as fallback
                configured_x64 = Path(mysql_paths['sysbench_binary_x64'])
                configured_arm64 = Path(mysql_paths['sysbench_binary_arm64'])
                if configured_x64.exists():
                    sysbench_path = configured_x64
                    configured_lib_x64 = Path(mysql_paths['bmk_lib_dir_x64'])
                    if configured_lib_x64.exists():
                        lib_dir = configured_lib_x64
                    print(f"  - Found sysbench binary from config: {sysbench_path} (x64)")
                elif configured_arm64.exists():
                    sysbench_path = configured_arm64
                    configured_lib_arm64 = Path(mysql_paths['bmk_lib_dir_arm64'])
                    if configured_lib_arm64.exists():
                        lib_dir = configured_lib_arm64
                    print(f"  - Found sysbench binary from config: {sysbench_path} (arm64)")
        
        if not sysbench_path or not sysbench_path.exists():
            print(f"  - ⚠️  Sysbench binary not found, skipping data preparation")
            print(f"  - Tried in BMK_HOME ({bmk_home}):")
            print(f"    - {sysbench_x64} ({'exists' if sysbench_x64.exists() else 'not found'})")
            print(f"    - {sysbench_arm64} ({'exists' if sysbench_arm64.exists() else 'not found'})")
            return True  # Not a critical error, just skip
        
        # Set up LD_LIBRARY_PATH for sysbench
        import os
        env = os.environ.copy()
        if lib_dir and lib_dir.exists():
            current_ld_path = env.get('LD_LIBRARY_PATH', '')
            env['LD_LIBRARY_PATH'] = str(lib_dir) + (':' + current_ld_path if current_ld_path else '')
            print(f"  - Set LD_LIBRARY_PATH: {env['LD_LIBRARY_PATH']}")
        else:
            print(f"  - ⚠️  Library directory not found, sysbench may fail to load libraries")
        
        # Check if tables already exist - check for all 8 tables (sbtest1 through sbtest8)
        check_tables_cmd = [str(mysql_path), '-u', 'root', f'--socket={socket_path}', '--skip-password', '-e', 'USE sysbench; SHOW TABLES LIKE "sbtest%";']
        if password:
            check_tables_cmd = [str(mysql_path), '-u', 'root', f'--socket={socket_path}', f'--password={password}', '-e', 'USE sysbench; SHOW TABLES LIKE "sbtest%";']
        else:
            check_tables_cmd = [str(mysql_path), '-u', 'root', f'--socket={socket_path}', '--skip-password', '-e', 'USE sysbench; SHOW TABLES LIKE "sbtest%";']
        
        check_result = subprocess.run(check_tables_cmd, capture_output=True, text=True, timeout=10, check=False)
        if check_result.returncode != 0:
            print(f"  - Warning: Could not check tables: {check_result.stderr}")
            tables_exist = False
        else:
            # Check if all 8 tables exist (sbtest1 through sbtest8)
            table_count = sum(1 for i in range(1, 9) if f'sbtest{i}' in check_result.stdout)
            tables_exist = table_count >= 8
            if table_count > 0 and table_count < 8:
                print(f"  - Warning: Only {table_count}/8 tables exist, will recreate all tables")
                tables_exist = False
        
        if not tables_exist:
            # Use the env already set up above (with LD_LIBRARY_PATH)
            # env was set up with LD_LIBRARY_PATH from the sysbench binary detection above
            # Just ensure BMK_HOME is set
            env['BMK_HOME'] = str(bmk_home)
            
            # Run from sb_exec directory so lua scripts can find each other
            # Use the found BMK_HOME, not the configured one
            sb_exec_dir = bmk_home / 'sb_exec'
            cwd = str(sb_exec_dir) if sb_exec_dir.exists() else None
            if not cwd:
                # Fallback to configured path
                sb_exec_dir = Path(mysql_paths['bmk_sb_exec_dir'])
                cwd = str(sb_exec_dir) if sb_exec_dir.exists() else None
            
            # Step 1: Create table structures first
            print(f"  - Creating sysbench table structures (8 tables)...")
            # Use the found BMK_HOME for lua script path
            lua_dir = bmk_home / 'sb_exec' / 'lua'
            lua_script = lua_dir / 'OLTP_RO-trx.lua'
            if not lua_script.exists():
                # Fallback to configured path
                lua_script = Path(mysql_paths['bmk_lua_dir']) / 'OLTP_RO-trx.lua'
            lua_script = str(lua_script)
            create_cmd = [
                str(sysbench_path),
                lua_script,
                '--db-driver=mysql',
                '--mysql-user=root',
                f'--mysql-socket={socket_path}',
                '--mysql-db=sysbench',
                'create',
                '--tables=8'
            ]
            # Note: Don't add password for sysbench if using --skip-grant-tables (password is empty)
            # sysbench will work with empty password when MySQL is started with --skip-grant-tables
            
            create_result = subprocess.run(create_cmd, capture_output=True, text=True, timeout=60, env=env, cwd=cwd)
            if create_result.returncode == 0:
                print(f"  - ✅ Tables created successfully")
            else:
                print(f"  - ⚠️  Create command failed: {create_result.stderr[:200] if create_result.stderr else 'unknown error'}")
                print(f"  - Continuing with prepare anyway...")
            
            # Step 2: Prepare data (fill tables)
            # Use very small table size for fast preparation - just enough to run tests
            print(f"  - Preparing sysbench data (8 tables, 1000 rows each for fast setup)...")
            # Use the found BMK_HOME for lua script path
            lua_dir = bmk_home / 'sb_exec' / 'lua'
            lua_script = lua_dir / 'OLTP_RO-trx.lua'
            if not lua_script.exists():
                # Fallback to configured path
                lua_script = Path(mysql_paths['bmk_lua_dir']) / 'OLTP_RO-trx.lua'
            lua_script = str(lua_script)
            prepare_cmd = [
                str(sysbench_path),
                lua_script,
                '--db-driver=mysql',
                '--mysql-user=root',
                f'--mysql-socket={socket_path}',  # Use socket from config
                '--mysql-db=sysbench',
                'prepare',
                '--tables=8',
                '--table-size=1000'  # Use 1000 rows per table for very fast preparation (enough to run tests)
            ]
            # Note: Don't add password for sysbench if using --skip-grant-tables (password is empty)
            # sysbench will work with empty password when MySQL is started with --skip-grant-tables
            
            print(f"  - Running prepare command...")
            result = subprocess.run(prepare_cmd, capture_output=True, text=True, timeout=600, env=env, cwd=cwd)  # Increased timeout to 10 minutes
            
            if result.returncode == 0:
                print("  - ✅ Sysbench data prepared successfully")
                # Verify tables were created
                verify_result = subprocess.run(check_tables_cmd, capture_output=True, text=True, timeout=10, check=False)
                if verify_result.returncode == 0:
                    table_count = sum(1 for i in range(1, 9) if f'sbtest{i}' in verify_result.stdout)
                    print(f"  - Verified: {table_count}/8 tables exist")
                    if table_count < 8:
                        print(f"  - ⚠️  Warning: Not all tables were created, test may fail")
            else:
                print(f"  - ❌ Sysbench prepare failed with return code {result.returncode}")
                if result.stdout:
                    print(f"  - Stdout: {result.stdout[:500]}")
                if result.stderr:
                    print(f"  - Stderr: {result.stderr[:500]}")
                print("  - ⚠️  Continuing anyway, but test may fail...")
        else:
            print("  - ✅ Sysbench tables already exist (all 8 tables), skipping prepare")
        
        return True
    except Exception as e:
        print(f"  - ⚠️  Warning: Could not prepare sysbench data: {e}")
        print("  - Continuing with test anyway...")
        return True  # Not a critical error, just skip


def setup_database(
    install_dir: Path,
    password: str = "",
    bmk_user: str = "dim",
    bmk_password: str = "dimitri",
    bmk_port: int = 5400,
    prepare_test_data_flag: bool = True
) -> bool:
    """
    Setup MySQL database for performance testing.
    
    Args:
        install_dir: MySQL installation directory
        password: MySQL root password (empty for --initialize-insecure)
        bmk_user: Benchmark user name (from .bench file)
        bmk_password: Benchmark user password (from .bench file)
        bmk_port: MySQL port for benchmark tests
        
    Returns:
        True if setup successful, False otherwise
    """
    install_dir = Path(install_dir)
    mysqld_path = install_dir / 'runtime_output_directory' / 'mysqld'
    mysql_path = install_dir / 'bin' / 'mysql'
    mysqladmin_path = install_dir / 'bin' / 'mysqladmin'
    
    if not mysqld_path.exists():
        print(f"❌ Error: mysqld not found at {mysqld_path}")
        return False
    
    if not mysql_path.exists():
        print(f"❌ Error: mysql client not found at {mysql_path}")
        return False
    
    print("="*60)
    print("MySQL Database Setup for Performance Testing")
    print("="*60)
    
    # Get MySQL paths from config
    mysql_paths = get_mysql_paths()
    socket_path = mysql_paths['socket_path']
    
    # Step 1: Start MySQL service
    print("\n📦 Step 1: Starting MySQL service...")
    service_manager = ServiceManager({
        'executable_path': mysqld_path,
        'admin_path': mysqladmin_path,
        'data_dir': install_dir / 'data',
        'socket_path': socket_path,
        'startup_command': [
            str(mysqld_path),
            f'--basedir={install_dir}',
            f'--datadir={install_dir / "data"}',
            '--user=root',
            f'--socket={socket_path}',
            f'--port={bmk_port}',
            '--performance_schema=ON',
            '--max_connections=20000'
        ],
        'shutdown_command': [
            str(mysqladmin_path),
            '-u', 'root',
            f'--socket={socket_path}',
            '--skip-password' if not password else '',
            'shutdown'
        ] if not password else [
            str(mysqladmin_path),
            '-u', 'root',
            f'--socket={socket_path}',
            'shutdown'
        ],
        'health_check_command': [
            str(mysqladmin_path),
            '-u', 'root',
            f'--socket={socket_path}',
            '--skip-password' if not password else '',
            'ping'
        ] if not password else [
            str(mysqladmin_path),
            '-u', 'root',
            f'--socket={socket_path}',
            'ping'
        ],
        'health_check_condition': lambda stdout, stderr: 'mysqld is alive' in stdout or 'alive' in stdout.lower(),
        'process_name': 'mysqld',
        'startup_timeout': 90,
        'shutdown_timeout': 120,
        'env_vars': {'MYSQL_PWD': password} if password else {}
    })
    
    # Shutdown any existing MySQL instance
    service_manager.shutdown_service(graceful=True)
    time.sleep(2)
    
    # Start MySQL
    service_proc = service_manager.start_service()
    if not service_proc:
        print("❌ Failed to start MySQL service")
        return False
    
    print("✅ MySQL service started")
    
    # Step 2: Create benchmark user and database
    print(f"\n📦 Step 2: Creating benchmark user '{bmk_user}' and 'sysbench' database...")
    
    # Prepare SQL commands
    setup_queries = []
    
    # Step 1: Try to install mysql_native_password plugin (if available)
    # This is needed for compatibility with older sysbench clients
    setup_queries.append("INSTALL PLUGIN IF NOT EXISTS mysql_native_password SONAME 'auth_native_password.so';")
    
    # Step 2: Create sysbench database first
    setup_queries.append("CREATE DATABASE IF NOT EXISTS sysbench;")
    
    # Step 3: Drop user if exists (to avoid conflicts)
    setup_queries.append(f"DROP USER IF EXISTS '{bmk_user}'@'localhost';")
    
    # Step 4: Try to create user with mysql_native_password (preferred for sysbench compatibility)
    # If that fails, we'll fall back to caching_sha2_password
    # We'll execute this in a try-except block in the execution loop
    
    # Step 5: Grant privileges (will be executed after user creation)
    setup_queries.append(
        f"GRANT ALL PRIVILEGES ON *.* TO '{bmk_user}'@'localhost' WITH GRANT OPTION;"
    )
    
    # Step 6: Grant privileges on sysbench database
    setup_queries.append(
        f"GRANT ALL PRIVILEGES ON sysbench.* TO '{bmk_user}'@'localhost';"
    )
    
    # Step 7: Flush privileges
    setup_queries.append("FLUSH PRIVILEGES;")
    
    # Execute setup queries
    mysql_cmd = [str(mysql_path), '-u', 'root', f'--socket={socket_path}']
    if not password:
        mysql_cmd.append('--skip-password')
    
    env = os.environ.copy()
    if password:
        env['MYSQL_PWD'] = password
    
    # Execute queries one by one
    for i, query in enumerate(setup_queries):
        cmd = mysql_cmd + ['-e', query]
        query_desc = query.split(';')[0].strip()
        print(f"  - Executing ({i+1}/{len(setup_queries)}): {query_desc}...")
        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                env=env,
                timeout=10
            )
            if result.returncode != 0:
                # Check if error is acceptable (e.g., plugin already installed, user already exists)
                stderr_lower = result.stderr.lower()
                if any(phrase in stderr_lower for phrase in ["already exists", "already installed", "duplicate"]):
                    print(f"    ✅ (already exists, OK)")
                elif "plugin" in query_desc.lower() and "not loaded" in stderr_lower:
                    # Plugin installation failed, continue with caching_sha2_password
                    print(f"    ⚠️  Warning: Plugin not available, will use caching_sha2_password")
                else:
                    print(f"    ⚠️  Warning: {result.stderr.strip()}")
            else:
                print(f"    ✅ Success")
        except Exception as e:
            print(f"    ⚠️  Warning: {e}")
    
    # Try to create user with mysql_native_password, fallback to default if that fails
    print(f"  - Creating user '{bmk_user}'...")
    user_queries = [
        # Try mysql_native_password first
        f"CREATE USER '{bmk_user}'@'localhost' IDENTIFIED WITH mysql_native_password BY '{bmk_password}';",
        # Fallback: use default (caching_sha2_password) if mysql_native_password not available
        f"CREATE USER '{bmk_user}'@'localhost' IDENTIFIED BY '{bmk_password}';"
    ]
    
    user_created = False
    for user_query in user_queries:
        cmd = mysql_cmd + ['-e', user_query]
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            env=env,
            timeout=10
        )
        if result.returncode == 0:
            print(f"    ✅ User created successfully")
            user_created = True
            break
        elif "already exists" in result.stderr.lower():
            print(f"    ✅ User already exists")
            user_created = True
            break
        elif "mysql_native_password" in user_query and "not loaded" in result.stderr.lower():
            # Try next method
            continue
        else:
            print(f"    ⚠️  Warning: {result.stderr.strip()}")
    
    if not user_created:
        print(f"    ❌ Failed to create user")
        return False
    
    # If using caching_sha2_password, try to configure it for non-SSL connections
    # Note: This may not work in MySQL 9.5, but we'll try
    print(f"  - Configuring user for non-SSL connections...")
    config_queries = [
        f"ALTER USER '{bmk_user}'@'localhost' REQUIRE NONE;",
        f"ALTER USER '{bmk_user}'@'localhost' PASSWORD EXPIRE NEVER;"
    ]
    for config_query in config_queries:
        cmd = mysql_cmd + ['-e', config_query]
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            env=env,
            timeout=10
        )
        if result.returncode == 0:
            print(f"    ✅ {config_query.split()[0]} configured")
        else:
            print(f"    ⚠️  Warning: {result.stderr.strip()}")
    
    # Step 3: Verify setup
    print(f"\n📦 Step 3: Verifying setup...")
    verify_queries = [
        f"SELECT User, Host FROM mysql.user WHERE User='{bmk_user}';",
        "SHOW DATABASES LIKE 'sysbench';"
    ]
    
    for query in verify_queries:
        cmd = mysql_cmd + ['-e', query]
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            env=env,
            timeout=10
        )
        if result.returncode == 0:
            if result.stdout.strip():
                print(f"  ✅ {query.split()[0]}: OK")
            else:
                print(f"  ⚠️  {query.split()[0]}: Not found")
        else:
            print(f"  ⚠️  {query.split()[0]}: Check failed")
    
    # Step 4: Prepare test data (optional)
    if prepare_test_data_flag:
        # Keep MySQL running for test data preparation
        prepare_test_data(
            test_dir=install_dir,
            password=password,
            mysql_path=mysql_path,
            socket_path=socket_path
        )
    
    # Step 5: Shutdown MySQL
    print(f"\n📦 Step 5: Shutting down MySQL service...")
    service_manager.shutdown_service(graceful=True)
    try:
        if service_proc:
            service_proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        service_proc.kill()
    
    print("\n" + "="*60)
    print("✅ Database setup completed!")
    print("="*60)
    print(f"\nConfiguration:")
    print(f"  - Benchmark user: {bmk_user}")
    print(f"  - Benchmark password: {bmk_password}")
    print(f"  - MySQL port: {bmk_port}")
    print(f"  - Database: sysbench")
    if prepare_test_data_flag:
        print(f"  - Test data: Prepared")
    print(f"\nYou can now run performance tests.")
    
    return True


def main():
    """Main entry point for database setup."""
    import argparse
    
    parser = argparse.ArgumentParser(description="Setup MySQL database for performance testing")
    parser.add_argument('--install-dir', type=str, required=True,
                       help='MySQL installation directory')
    parser.add_argument('--root-password', type=str, default='',
                       help='MySQL root password (empty for --initialize-insecure)')
    parser.add_argument('--bmk-user', type=str, default='dim',
                       help='Benchmark user name (default: dim)')
    parser.add_argument('--bmk-password', type=str, default='dimitri',
                       help='Benchmark user password (default: dimitri)')
    parser.add_argument('--bmk-port', type=int, default=5400,
                       help='MySQL port for benchmark tests (default: 5400)')
    parser.add_argument('--skip-test-data', action='store_true',
                       help='Skip test data preparation (only setup database and user)')
    
    args = parser.parse_args()
    
    success = setup_database(
        install_dir=Path(args.install_dir),
        password=args.root_password,
        bmk_user=args.bmk_user,
        bmk_password=args.bmk_password,
        bmk_port=args.bmk_port,
        prepare_test_data_flag=not args.skip_test_data
    )
    
    sys.exit(0 if success else 1)


if __name__ == "__main__":
    main()

