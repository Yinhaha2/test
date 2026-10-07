"""
Generic service management interface for coverage collection.
Abstracts service startup, shutdown, and health checking.
"""
import os
import subprocess
import time
import psutil
from pathlib import Path
from typing import Optional, Callable, Dict, Any


class ServiceManager:
    """
    Generic service manager that can be configured for different services.
    """
    
    def __init__(self, config: Dict[str, Any]):
        """
        Initialize service manager with configuration.
        
        Args:
            config: Dictionary containing:
                - executable_path: Path to service executable
                - admin_path: Path to admin/control tool (optional)
                - data_dir: Path to service data directory
                - socket_path: Path to service socket (optional)
                - startup_command: Command to start service (list of strings)
                - shutdown_command: Command to shutdown service (list of strings)
                - health_check_command: Command to check if service is ready (list of strings)
                - health_check_condition: Function that takes stdout/stderr and returns bool
                - process_name: Name of the process to look for when force killing
                - startup_timeout: Seconds to wait for service to be ready
                - shutdown_timeout: Seconds to wait for graceful shutdown
                - env_vars: Dictionary of environment variables to set
        """
        self.config = config
        self.process: Optional[subprocess.Popen] = None
        
    def start_service(self) -> Optional[subprocess.Popen]:
        """
        Start the service and wait for it to become ready.
        
        Returns:
            Popen process object if successful, None otherwise
        """
        executable_path = Path(self.config.get('executable_path', ''))
        if not executable_path.exists():
            print(f"  - Error: Service executable not found: {executable_path}")
            return None
        
        startup_cmd = self.config.get('startup_command', [])
        if not startup_cmd:
            print("  - Error: No startup command configured")
            return None
        
        env = os.environ.copy()
        env.update(self.config.get('env_vars', {}))
        
        # Add GCOV configuration if needed
        if 'gcov_prefix' in self.config:
            env['GCOV_PREFIX'] = str(self.config['gcov_prefix'])
        if 'gcov_prefix_strip' in self.config:
            env['GCOV_PREFIX_STRIP'] = str(self.config['gcov_prefix_strip'])
        
        try:
            print(f"  - Starting service: {' '.join(str(c) for c in startup_cmd)}")
            # Redirect stderr to log file for debugging
            # Log file name is project-specific and should be configured in project module
            log_filename = self.config.get('log_file', 'service_error.log')
            log_file = Path(self.config.get('data_dir', Path.cwd())) / log_filename
            log_file.parent.mkdir(parents=True, exist_ok=True)
            with open(log_file, 'a') as log:
                self.process = subprocess.Popen(
                    [str(c) for c in startup_cmd],
                    env=env,
                    stdout=log,
                    stderr=subprocess.STDOUT
                )
            print(f"  - Service process started, PID: {self.process.pid}")
            print(f"  - Log file: {log_file}")
        except (subprocess.SubprocessError, FileNotFoundError) as e:
            print(f"  - Error: Failed to start service: {e}")
            return None
        
        # Wait for service to be ready
        if self._wait_for_ready():
            return self.process
        else:
            if self.process:
                self.process.kill()
            return None
    
    def _wait_for_ready(self) -> bool:
        """Wait for service to become ready using health check."""
        health_check_cmd = self.config.get('health_check_command')
        health_check_condition = self.config.get('health_check_condition')
        timeout = self.config.get('startup_timeout', 30)
        
        if not health_check_cmd:
            # No health check configured, just wait a bit
            time.sleep(2)
            return True
        
        env = os.environ.copy()
        env.update(self.config.get('env_vars', {}))
        
        # First, wait a bit for the process to start
        time.sleep(3)
        
        for i in range(timeout):
            try:
                result = subprocess.run(
                    [str(c) for c in health_check_cmd],
                    capture_output=True,
                    text=True,
                    env=env,
                    timeout=5
                )
                
                # Debug: print health check result occasionally
                if i % 10 == 0 and i > 0:
                    print(f"  - Health check attempt {i+1}/{timeout}: returncode={result.returncode}")
                
                if health_check_condition:
                    if health_check_condition(result.stdout, result.stderr):
                        print(f"  - Service is ready after {i+1} seconds.")
                        return True
                elif result.returncode == 0:
                    print(f"  - Service is ready after {i+1} seconds.")
                    return True
            except (subprocess.TimeoutExpired, subprocess.CalledProcessError) as e:
                if i % 10 == 0 and i > 0:
                    print(f"  - Health check attempt {i+1}/{timeout}: {type(e).__name__}")
                pass
            except Exception as e:
                if i % 10 == 0 and i > 0:
                    print(f"  - Health check attempt {i+1}/{timeout}: {type(e).__name__}: {e}")
            
            time.sleep(1)
        
        # Final check - maybe service is ready but health check failed
        print(f"  - Error: Service failed to become ready within {timeout} seconds.")
        print(f"  - Last health check command: {' '.join(str(c) for c in health_check_cmd)}")
        
        # Print last lines of error log for debugging
        # Log file name is project-specific and should be configured in project module
        log_filename = self.config.get('log_file', 'service_error.log')
        log_file = Path(self.config.get('data_dir', Path.cwd())) / log_filename
        if log_file.exists():
            try:
                with open(log_file, 'r') as f:
                    lines = f.readlines()
                    if lines:
                        print(f"  - Last 10 lines from error log ({log_file}):")
                        for line in lines[-10:]:
                            print(f"    {line.rstrip()}")
            except Exception:
                pass
        
        return False
    
    def shutdown_service(self, graceful: bool = True) -> bool:
        """
        Shutdown the service gracefully, fallback to force kill.
        
        Args:
            graceful: Whether to attempt graceful shutdown first
            
        Returns:
            True if shutdown successful, False otherwise
        """
        if not self.process:
            # Try to find and kill by process name
            return self._force_kill_by_name()
        
        if graceful:
            shutdown_cmd = self.config.get('shutdown_command')
            if shutdown_cmd:
                print("  - Attempting graceful shutdown...")
                env = os.environ.copy()
                env.update(self.config.get('env_vars', {}))
                
                try:
                    result = subprocess.run(
                        [str(c) for c in shutdown_cmd],
                        capture_output=True,
                        text=True,
                        env=env,
                        timeout=self.config.get('shutdown_timeout', 120)
                    )
                    if result.returncode == 0:
                        print("  - Service shut down successfully.")
                        time.sleep(1)
                        try:
                            self.process.wait(timeout=10)
                        except subprocess.TimeoutExpired:
                            pass
                        self.process = None
                        return True
                except (subprocess.TimeoutExpired, subprocess.CalledProcessError) as e:
                    print(f"  - Warning: Graceful shutdown failed: {e}")
        
        # Force kill
        return self._force_kill()
    
    def _force_kill(self) -> bool:
        """Force kill the service process."""
        if self.process:
            try:
                print(f"  - Force killing service process (PID: {self.process.pid})...")
                self.process.terminate()
                self.process.wait(timeout=5)
                self.process = None
                print("  - Process terminated.")
                return True
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process = None
                return True
            except psutil.NoSuchProcess:
                self.process = None
                return True
        
        return self._force_kill_by_name()
    
    def _force_kill_by_name(self) -> bool:
        """Force kill service by process name."""
        process_name = self.config.get('process_name', '')
        if not process_name:
            return False
        
        killed = False
        for proc in psutil.process_iter(['pid', 'name']):
            if process_name.lower() in proc.info['name'].lower():
                try:
                    p = psutil.Process(proc.info['pid'])
                    print(f"  - Found lingering {process_name} process (PID: {p.pid}), force killing...")
                    p.terminate()
                    p.wait(timeout=5)
                    killed = True
                except (psutil.NoSuchProcess, psutil.TimeoutExpired):
                    try:
                        p.kill()
                        killed = True
                    except psutil.NoSuchProcess:
                        pass
        
        return killed


# Note: Project-specific service manager creation functions are in project-specific modules
# Import them from there if needed:
# from .mysql import create_mysql_service_manager as create_project_service_manager

