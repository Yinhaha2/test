"""
MySQL-specific build implementation.
Provides MySQL project building and environment preparation.
"""
import os
import sys
import subprocess
import shutil
import tarfile
from pathlib import Path
from typing import Optional, List, Callable

sys.path.append(str(Path(__file__).resolve().parents[5]))

# Import Constant - try different paths
from cpp.scripts.Constant import (
    GENERIC_COVERAGE_BUILD_COMMANDS as build_commands
)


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
        return None
    except FileNotFoundError:
        print(f"  - Error: Command or program '{command[0]}' not found.")
        return None


def build_project(
    repo_path: Path,
    build_dir: Path,
    commit_hash: str,
    build_config: Optional[dict] = None
) -> bool:
    """
    Build project for a specific commit.
    
    Args:
        repo_path: Path to MySQL source repository
        build_dir: Path to build directory
        commit_hash: Git commit hash to build
        build_config: Optional build configuration dictionary
        
    Returns:
        True if build successful, False otherwise
    """
    # Checkout commit
    if not run_command(["git", "checkout", commit_hash], cwd=repo_path):
        return False
    
    # Prepare build directory
    build_path = build_dir / f'build-{commit_hash}'
    
    # Check if build already exists and is complete - skip build to save time
    mysqld_bin = build_path / 'bin' / 'mysqld'
    mysqld_runtime = build_path / 'runtime_output_directory' / 'mysqld'
    if build_path.exists() and (mysqld_bin.exists() or mysqld_runtime.exists()):
        print(f"  - ⚠️  Build directory already exists: {build_path}")
        print(f"  - ⚠️  Skipping build to save time (mysqld found)")
        print(f"  - ⚠️  If you need to rebuild, delete the directory first")
        return True
    elif build_path.exists():
        print(f"  - Cleaning incomplete build directory: {build_path}")
        shutil.rmtree(build_path)
    
    build_path.mkdir(parents=True)
    
    # Get build commands from config or use defaults
    configure_cmd = build_config.get('configure') if build_config else None
    compile_cmd = build_config.get('compile') if build_config else None
    
    # If no build commands provided, try to use build_commands from Constant
    if not configure_cmd:
        configure_cmd = build_commands.get('configure')
    if not compile_cmd:
        compile_cmd = build_commands.get('compile')
    
    # Default MySQL build commands if not provided
    if not configure_cmd:
        # MySQL cmake configuration
        # Create boost directory for boost archive
        boost_dir = build_path.parent / 'boost'
        boost_dir.mkdir(parents=True, exist_ok=True)
        
        # Use pre-downloaded boost from /home/yzy if available
        pre_downloaded_boost = Path(__file__).resolve().parent / 'lib' / 'boost_1_73_0.tar.gz'
        boost_archive = boost_dir / 'boost_1_73_0.tar.gz'
        
        if pre_downloaded_boost.exists():
            # Verify the pre-downloaded boost archive
            try:
                with tarfile.open(pre_downloaded_boost, 'r:gz') as tar:
                    tar.getmembers()  # This will raise if corrupted
                print(f"  - ✅ Pre-downloaded boost archive is valid: {pre_downloaded_boost}")
                # Copy to boost_dir if not already there or if different
                if not boost_archive.exists() or boost_archive.stat().st_size != pre_downloaded_boost.stat().st_size:
                    print(f"  - Copying boost archive to build directory...")
                    shutil.copy2(pre_downloaded_boost, boost_archive)
                    print(f"  - ✅ Boost archive copied to: {boost_archive}")
                else:
                    print(f"  - ✅ Boost archive already in build directory")
            except (tarfile.TarError, OSError, EOFError) as e:
                print(f"  - ⚠️  Pre-downloaded boost archive is corrupted: {pre_downloaded_boost}")
                print(f"  - Error: {e}")
                print(f"  - Will let CMake download boost instead")
                pre_downloaded_boost = None
        else:
            print(f"  - ⚠️  Pre-downloaded boost not found at: {pre_downloaded_boost}")
            print(f"  - Will let CMake download boost if needed")
            pre_downloaded_boost = None
        
        # Check existing boost archive in build directory if pre-downloaded doesn't exist
        if not pre_downloaded_boost and boost_archive.exists():
            try:
                with tarfile.open(boost_archive, 'r:gz') as tar:
                    tar.getmembers()
                print(f"  - ✅ Existing boost archive is valid: {boost_archive}")
            except (tarfile.TarError, OSError, EOFError) as e:
                print(f"  - ⚠️  Boost archive is corrupted: {boost_archive}")
                print(f"  - Error: {e}")
                print(f"  - Deleting corrupted archive...")
                try:
                    boost_archive.unlink()
                    print(f"  - ✅ Corrupted archive deleted")
                except Exception as del_error:
                    print(f"  - ❌ Failed to delete corrupted archive: {del_error}")
                # Also clean any partially extracted boost directories
                boost_extracted = boost_dir / 'boost_1_73_0'
                if boost_extracted.exists():
                    try:
                        shutil.rmtree(boost_extracted)
                        print(f"  - ✅ Cleaned partially extracted boost directory")
                    except Exception as clean_error:
                        print(f"  - ⚠️  Failed to clean boost directory: {clean_error}")
        
        # Add flags to disable treating warnings as errors for problematic code
        # This allows compilation to succeed despite warnings in third-party code
        extra_c_flags = ' -Wno-error=unused-label -Wno-error=return-type'
        extra_cxx_flags = ' -Wno-error=unused-label -Wno-error=return-type'
        
        # Configure boost - use pre-downloaded if available, otherwise let CMake download
        configure_cmd = [
            'cmake',
            str(repo_path),
            f'-DCMAKE_C_FLAGS={extra_c_flags}',
            f'-DCMAKE_CXX_FLAGS={extra_cxx_flags}',
            '-DCMAKE_BUILD_TYPE=Debug',
            '-DWITH_DEBUG=1',
            '-DWITH_ASAN=0',
            '-DWITH_UBSAN=0',
            '-DWITH_VALGRIND=0',
            '-DCMAKE_INSTALL_PREFIX=' + str(build_path),
            '-DDOWNLOAD_BOOST=1' if not boost_archive.exists() else '-DDOWNLOAD_BOOST=0',  # Disable download if archive exists
            f'-DWITH_BOOST={boost_dir}',
            # '-DWITH_SSL=/usr/lib/ssl',  # Use OpenSSL 1.1.1 from /usr/local
            '-DWITH_UNIT_TESTS=OFF',  # Disable unit tests to avoid compilation errors
        ]
    
    if not compile_cmd:
        # MySQL make compilation
        nproc = os.cpu_count() or 8
        compile_cmd = ['make', '-j', str(nproc)]
    
    # Run configure/build commands
    if configure_cmd:
        # Replace placeholders in command
        configure_cmd = [
            str(c).format(
                repo_path=repo_path,
                build_dir=build_path
            ) if isinstance(c, str) else c
            for c in configure_cmd
        ]
        if not run_command(configure_cmd, cwd=build_path):
            return False
    
    if compile_cmd:
        # Replace placeholders in command
        compile_cmd = [
            str(c).format(
                repo_path=repo_path,
                build_dir=build_path,
                nproc=os.cpu_count() or 8
            ) if isinstance(c, str) else c
            for c in compile_cmd
        ]
        if not run_command(compile_cmd, cwd=build_path, timeout=3600):
            return False
    
    print("  - Build completed successfully.")
    return True


def prepare_environment(
    install_dir: Path,
    password: str = "mysql",
    prepare_commands: Optional[List[List[str]]] = None
) -> bool:
    """
    Prepare service environment (initialize database, populate data, etc.).
    
    Args:
        install_dir: MySQL installation directory
        password: MySQL root password
        prepare_commands: Optional list of commands to run for preparation
        
    Returns:
        True if successful, False otherwise
    """
    install_dir = Path(install_dir)
    
    # Initialize data directory if it doesn't exist
    data_dir = install_dir / 'data'
    if not data_dir.exists():
        print(f"  - Initializing data directory: {data_dir}")
        mysqld = install_dir / 'runtime_output_directory' / 'mysqld'
        if not mysqld.exists():
            mysqld = install_dir / 'bin' / 'mysqld'
        
        if mysqld.exists():
            init_cmd = [str(mysqld), '--initialize-insecure', f'--datadir={data_dir}']
            if not run_command(init_cmd):
                return False
        else:
            print(f"  - Warning: service executable not found, skipping data directory initialization")
    
    # Run custom preparation commands if provided
    if prepare_commands:
        print("  - Running preparation commands...")
        for cmd in prepare_commands:
            if not run_command(cmd, cwd=install_dir):
                return False
    
    return True

