"""
MySQL-specific service manager implementation.
Provides MySQL service startup, shutdown, and health checking.
"""
import os
import sys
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
    if _COVERAGE_DIR not in sys.path:
        sys.path.insert(0, _COVERAGE_DIR)
    if _MYSQL_DIR not in sys.path:
        sys.path.insert(0, _MYSQL_DIR)
    from service_manager import ServiceManager
    from config import get_mysql_paths


def create_service_manager(
    install_dir: Path,
    password: str = "mysql",
    gcov_prefix: Optional[str] = None,
    gcov_prefix_strip: int = 2
) -> ServiceManager:
    """
    Create a ServiceManager configured for this project.
    
    Args:
        install_dir: MySQL installation directory
        password: MySQL root password
        gcov_prefix: GCOV prefix path for coverage data
        gcov_prefix_strip: Number of path components to strip from GCOV paths
        
    Returns:
        ServiceManager instance configured for MySQL
    """
    import subprocess
    
    install_dir = Path(install_dir)
    mysql_paths = get_mysql_paths()
    socket_path = mysql_paths['socket_path']
    mysql_port = mysql_paths['port']
    
    # Ensure data directory is initialized before starting service
    data_dir = install_dir / 'data'
    mysqld_path = install_dir / 'runtime_output_directory' / 'mysqld'
    if not mysqld_path.exists():
        mysqld_path = install_dir / 'bin' / 'mysqld'
    
    if not data_dir.exists() or not any(data_dir.iterdir()):
        print(f"  - Initializing MySQL data directory: {data_dir}")
        try:
            init_cmd = [
                str(mysqld_path),
                '--initialize-insecure',
                f'--datadir={data_dir}',
                f'--basedir={install_dir}'
            ]
            result = subprocess.run(init_cmd, capture_output=True, text=True, timeout=60)
            if result.returncode != 0:
                print(f"  - Warning: Data directory initialization returned code {result.returncode}")
                print(f"  - Error: {result.stderr[:500]}")
            else:
                print(f"  - ✅ Data directory initialized successfully")
        except Exception as e:
            print(f"  - ⚠️  Warning: Failed to initialize data directory: {e}")
    
    config = {
        'executable_path': mysqld_path,
        'admin_path': install_dir / 'bin' / 'mysqladmin',
        'data_dir': data_dir,
        'socket_path': socket_path,
        'startup_command': [
            str(mysqld_path),
            f'--basedir={install_dir}',
            f'--datadir={data_dir}',
            '--user=root',
            f'--socket={socket_path}',
            f'--port={mysql_port}',  # From config
            '--performance_schema=ON',
            '--max_connections=20000',
            '--skip-grant-tables',  # Allow connections without password for testing
            '--skip-networking'  # Only use socket, avoid port conflicts
        ],
        'shutdown_command': [
            str(install_dir / 'bin' / 'mysqladmin'),
            '-u', 'root',
            f'--socket={socket_path}',
            'shutdown'
        ] if password else [
            str(install_dir / 'bin' / 'mysqladmin'),
            '-u', 'root',
            f'--socket={socket_path}',
            '--skip-password',
            'shutdown'
        ],
        'health_check_command': [
            str(install_dir / 'bin' / 'mysqladmin'),
            '-u', 'root',
            f'--socket={socket_path}',
            'ping'
        ] if password else [
            str(install_dir / 'bin' / 'mysqladmin'),
            '-u', 'root',
            f'--socket={socket_path}',
            '--skip-password',
            'ping'
        ],
        'health_check_condition': lambda stdout, stderr: 'mysqld is alive' in stdout or 'alive' in stdout.lower(),
        'process_name': 'mysqld',
        'startup_timeout': 90,  # Will be overridden by config
        'shutdown_timeout': 120,  # Will be overridden by config
        'env_vars': {'MYSQL_PWD': password} if password else {},
        'gcov_prefix': gcov_prefix,
        'gcov_prefix_strip': gcov_prefix_strip
    }
    return ServiceManager(config)

