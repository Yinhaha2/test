"""
MySQL-specific configuration for coverage collection.
Users can customize test parameters and paths here.
"""
import os
from pathlib import Path
from typing import Dict, Any, List


# ========== USER CONFIGURATION: MySQL Paths ==========
# Users should customize these paths according to their environment

# MySQL socket path
MYSQL_SOCKET_PATH = os.path.join(os.sep, 'tmp', 'mysql.sock')  # Default: /tmp/mysql.sock

# MySQL port for benchmark tests
MYSQL_PORT = 5400  # Default port for benchmark tests

# BMK_HOME directory - where sysbench and benchmark tools are located
# Users should set this to their BMK installation directory
# Can be overridden via BMK_HOME environment variable
_MYSQL_BASE_DIR = os.environ.get('MYSQL_BASE_DIR', os.path.join(os.path.expanduser('~'), 'Mysql'))
_BMK_BASE_DIR = os.environ.get('BMK_BASE_DIR', _MYSQL_BASE_DIR)

MYSQL_BMK_HOME = Path(os.environ.get('BMK_HOME', os.path.join(_BMK_BASE_DIR, 'BMK')))

# Possible BMK_HOME locations (fallback if MYSQL_BMK_HOME doesn't exist)
MYSQL_BMK_POSSIBLE_PATHS = [
    Path(os.path.join(os.sep, 'BMK')),
    Path(os.path.join(_BMK_BASE_DIR, 'BMK')),
    Path(os.path.join(os.path.expanduser('~'), 'Mysql', 'BMK')),
    Path(os.path.join(os.sep, 'root', 'BMK')),
]

# BMK subdirectories
MYSQL_BMK_SB_EXEC_DIR = MYSQL_BMK_HOME / 'sb_exec'  # Sysbench execution directory
MYSQL_BMK_LUA_DIR = MYSQL_BMK_HOME / 'sb_exec' / 'lua'  # Lua scripts directory
MYSQL_BMK_LIB_DIR_X64 = MYSQL_BMK_HOME / 'lib-ssl111L-x64'  # Library directory for x64
MYSQL_BMK_LIB_DIR_ARM64 = MYSQL_BMK_HOME / 'lib-ssl111L-arm64'  # Library directory for arm64

# Sysbench binary paths
MYSQL_SYSBENCH_BINARY_X64 = MYSQL_BMK_HOME / 'sysbench-1.1-mysql80-ssl111L-x64'
MYSQL_SYSBENCH_BINARY_ARM64 = MYSQL_BMK_HOME / 'sysbench-1.1-mysql80-ssl111L-arm64'


def get_mysql_paths() -> Dict[str, Any]:
    """
    Get MySQL-specific paths configuration.
    Users can customize these paths in this function or via environment variables.
    
    Returns:
        Dictionary containing MySQL path configurations:
        - socket_path: MySQL socket path
        - port: MySQL port
        - bmk_home: BMK home directory
        - bmk_possible_paths: List of possible BMK home paths (fallback)
        - bmk_sb_exec_dir: Sysbench execution directory
        - bmk_lua_dir: Lua scripts directory
        - bmk_lib_dir_x64: Library directory for x64
        - bmk_lib_dir_arm64: Library directory for arm64
        - sysbench_binary_x64: Sysbench binary path for x64
        - sysbench_binary_arm64: Sysbench binary path for arm64
    """
    # Try to find BMK_HOME from environment or possible paths
    bmk_home = os.environ.get('BMK_HOME', None)
    if not bmk_home:
        if MYSQL_BMK_HOME.exists():
            bmk_home = str(MYSQL_BMK_HOME)
        else:
            # Try fallback paths
            for possible_path in MYSQL_BMK_POSSIBLE_PATHS:
                # Check if we have permission to access the path before checking existence
                try:
                    if possible_path.exists() and os.access(possible_path, os.R_OK | os.X_OK):
                        bmk_home = str(possible_path)
                        break
                except (PermissionError, OSError) as e:
                    # Skip paths we don't have permission to access
                    print(f"Warning: Permission denied for path {possible_path}: {e}")
                    continue
    
    bmk_home_path = Path(bmk_home) if bmk_home else MYSQL_BMK_HOME
    
    return {
        'socket_path': MYSQL_SOCKET_PATH,
        'port': MYSQL_PORT,
        'bmk_home': str(bmk_home_path),
        'bmk_possible_paths': [str(p) for p in MYSQL_BMK_POSSIBLE_PATHS],
        'bmk_sb_exec_dir': str(bmk_home_path / 'sb_exec'),
        'bmk_lua_dir': str(bmk_home_path / 'sb_exec' / 'lua'),
        'bmk_lib_dir_x64': str(bmk_home_path / 'lib-ssl111L-x64'),
        'bmk_lib_dir_arm64': str(bmk_home_path / 'lib-ssl111L-arm64'),
        'sysbench_binary_x64': str(bmk_home_path / 'sysbench-1.1-mysql80-ssl111L-x64'),
        'sysbench_binary_arm64': str(bmk_home_path / 'sysbench-1.1-mysql80-ssl111L-arm64'),
    }


def get_test_params() -> Dict[str, Any]:
    """
    Get test parameters.
    Users should customize these values according to their needs.
    
    Returns:
        Dictionary containing test parameters:
        - users: Number of concurrent users
        - duration: Test duration in seconds
        - max_tests: Maximum number of test cases to run (for quick testing)
    """
    return {
        'users': '1',  # Number of concurrent users
        'duration': '30',  # Test duration in seconds (short for testing)
        'max_tests': 1,  # Only run 1 test case for quick testing
    }


def get_service_config() -> Dict[str, Any]:
    """
    Get service configuration.
    Users should customize these values according to their environment.
    
    Returns:
        Dictionary containing service configuration:
        - password: MySQL root password
        - gcov_prefix_strip: Number of path components to strip from GCOV paths
        - startup_timeout: Timeout for service startup (seconds)
        - shutdown_timeout: Timeout for service shutdown (seconds)
    """
    return {
        'password': '',  # MySQL root password (empty for --initialize-insecure)
        'gcov_prefix_strip': 2,  # GCOV path strip count
        'startup_timeout': 90,  # Service startup timeout (increased for first-time initialization)
        'shutdown_timeout': 120,  # Service shutdown timeout
    }


def get_execution_config() -> Dict[str, Any]:
    """
    Get execution configuration.
    Users should customize these values according to their needs.
    
    Returns:
        Dictionary containing execution configuration:
        - max_commits: Maximum number of commits to process (None for all commits)
    """
    return {
        'max_commits': 2,  # Maximum number of commits to process (set to None to process all)
    }

