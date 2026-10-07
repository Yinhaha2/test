"""
MySQL-specific test runner implementation.
Provides sysbench test runner for MySQL performance testing.
"""
import os
import sys
import re
import subprocess
import tempfile
import shutil
from typing import Dict, Any, Optional
from pathlib import Path

# Try relative imports first (for package import), fall back to absolute imports (for direct execution)
try:
    from ..performance_test import PerformanceTestRunner
    from .config import get_mysql_paths
except ImportError:
    # Fallback for direct execution
    _COVERAGE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    _MYSQL_DIR = os.path.dirname(os.path.abspath(__file__))
    if _COVERAGE_DIR not in sys.path:
        sys.path.insert(0, _COVERAGE_DIR)
    if _MYSQL_DIR not in sys.path:
        sys.path.insert(0, _MYSQL_DIR)
    from performance_test import PerformanceTestRunner
    from config import get_mysql_paths


def parse_sysbench_output(stdout: str, stderr: str, test_case: str) -> Dict[str, Any]:
    """
    Parse sysbench performance test output.
    
    Args:
        stdout: Standard output from sysbench
        stderr: Standard error from sysbench
        test_case: Test case name
        
    Returns:
        Dictionary containing parsed performance metrics
    """
    stats = {'test_case': test_case}
    patterns = {
        'throughput': r'Throughput:\s*events/s \(eps\):\s*([\d.]+)\s*time elapsed:\s*([\d.]+)s\s*total number of events:\s*(\d+)',
        'latency': r'Latency \(ms\):\s*min:\s*([\d.]+)\s*avg:\s*([\d.]+)\s*max:\s*([\d.]+)\s*95th percentile:\s*([\d.]+)\s*sum:\s*([\d.]+)',
        'fairness': r'Threads fairness:\s*events \(avg/stddev\):\s*([\d.]+)/([\d.]+)\s*execution time \(avg/stddev\):\s*([\d.]+)/([\d.]+)'
    }
    
    text = stdout + stderr
    
    # Debug: print a sample of the text to help diagnose parsing issues
    if not text.strip():
        print(f"  - Warning: Test output is empty")
        return stats
    
    # Try more flexible patterns - sysbench output format may vary
    # Pattern 1: Standard format with "events/s (eps)"
    throughput_match = re.search(patterns['throughput'], text, re.MULTILINE | re.DOTALL)
    if not throughput_match:
        # Pattern 2: Alternative format without "(eps)"
        alt_throughput_pattern = r'Throughput:\s*events/s:\s*([\d.]+)\s*time elapsed:\s*([\d.]+)s\s*total number of events:\s*(\d+)'
        throughput_match = re.search(alt_throughput_pattern, text, re.MULTILINE | re.DOTALL)
    if not throughput_match:
        # Pattern 3: Even more flexible - just look for numbers after "events/s"
        flexible_throughput_pattern = r'events/s[:\s]+([\d.]+).*?time elapsed[:\s]+([\d.]+)s.*?total number of events[:\s]+(\d+)'
        throughput_match = re.search(flexible_throughput_pattern, text, re.MULTILINE | re.DOTALL | re.IGNORECASE)
    
    if throughput_match:
        try:
            stats.update({
                'events_per_sec': float(throughput_match.group(1)),
                'time_elapsed': float(throughput_match.group(2)),
                'total_events': int(throughput_match.group(3))
            })
            print(f"  - Parsed throughput: {stats['events_per_sec']} events/s")
        except (ValueError, IndexError) as e:
            print(f"  - Warning: Failed to parse throughput values: {e}")
    else:
        print(f"  - Warning: Could not find throughput pattern in output")
        # Debug: show what we're looking for
        if 'Throughput' in text or 'events/s' in text:
            print(f"  - Debug: Found 'Throughput' or 'events/s' in output, but pattern didn't match")
            # Try to extract the actual line containing throughput info
            for line in text.split('\n'):
                if 'Throughput' in line or 'events/s' in line:
                    print(f"  - Debug: Found line: {line.strip()}")
                    break
    
    latency_match = re.search(patterns['latency'], text, re.MULTILINE | re.DOTALL)
    if not latency_match:
        # Try alternative latency pattern
        alt_latency_pattern = r'Latency \(ms\):\s*min:\s*([\d.]+)\s*avg:\s*([\d.]+)\s*max:\s*([\d.]+)\s*95th percentile:\s*([\d.]+)\s*sum:\s*([\d.]+)'
        latency_match = re.search(alt_latency_pattern, text, re.MULTILINE | re.DOTALL)
    
    if latency_match:
        try:
            stats.update({
                'latency_min': float(latency_match.group(1)),
                'latency_avg': float(latency_match.group(2)),
                'latency_max': float(latency_match.group(3)),
                'latency_95th_percentile': float(latency_match.group(4)),
                'latency_sum': float(latency_match.group(5))
            })
            print(f"  - Parsed latency: avg={stats['latency_avg']}ms")
        except (ValueError, IndexError) as e:
            print(f"  - Warning: Failed to parse latency values: {e}")
    else:
        print(f"  - Warning: Could not find latency pattern in output")
    
    fairness_match = re.search(patterns['fairness'], text, re.MULTILINE | re.DOTALL)
    if fairness_match:
        try:
            stats.update({
                'events_avg': float(fairness_match.group(1)),
                'events_stddev': float(fairness_match.group(2)),
                'execution_time_avg': float(fairness_match.group(3)),
                'execution_time_stddev': float(fairness_match.group(4))
            })
            print(f"  - Parsed fairness metrics")
        except (ValueError, IndexError) as e:
            print(f"  - Warning: Failed to parse fairness values: {e}")
    else:
        print(f"  - Warning: Could not find fairness pattern in output")
    
    if len(stats) == 1:  # Only test_case, parsing failed
        print(f"  - ❌ Warning: No statistics parsed from test output.")
        print(f"  - Debug: Output contains {len(text)} characters")
        # Show a sample of the output to help diagnose
        if len(text) > 0:
            sample_start = text.find('Throughput') if 'Throughput' in text else 0
            if sample_start == 0:
                # Try to find other keywords
                for keyword in ['events/s', 'Latency', 'Threads fairness', 'SQL statistics']:
                    sample_start = text.find(keyword)
                    if sample_start >= 0:
                        break
            sample = text[max(0, sample_start-100):min(len(text), sample_start+1000)]
            print(f"  - Debug: Sample output:\n{sample}")
            
            # Also show first and last 200 chars if output is long
            if len(text) > 1000:
                print(f"  - Debug: First 200 chars: {text[:200]}")
                print(f"  - Debug: Last 200 chars: {text[-200:]}")
        else:
            print(f"  - Debug: Output is completely empty - test may not have produced any output")
    
    return stats


def create_test_runner(
    script_dir: str,
    password: Optional[str] = None
) -> PerformanceTestRunner:
    """
    Create a PerformanceTestRunner configured for this project's performance testing.
    
    Args:
        script_dir: Directory containing sysbench test scripts
        password: MySQL root password (for MYSQL_PWD environment variable)
        
    Returns:
        PerformanceTestRunner instance configured for sysbench
    """
    # Get MySQL paths from config
    mysql_paths = get_mysql_paths()
    socket_path = mysql_paths['socket_path']  # Get configured socket path
    mysql_port = mysql_paths['port']
    
    # Set BMK_HOME - try from script_dir first, then from config
    script_path = Path(script_dir)
    if script_path.name == 'sb_exec':
        bmk_home = str(script_path.parent)
    elif 'BMK' in str(script_path):
        bmk_home = str(script_path.parent)
    else:
        # Use from config
        bmk_home = mysql_paths['bmk_home']
    
    env_vars = {}
    if password:
        env_vars['MYSQL_PWD'] = password
    env_vars['BMK_HOME'] = bmk_home
    
    # Set socket and port environment variables to override .bench file settings
    # Test scripts source .bench which has hardcoded socket=/apps/mysql8/data/mysql.sock
    # We need to override this by setting environment variables that will be used after .bench is sourced
    # Note: bash variables set in environment before script execution can override assignments in sourced files
    # by using ${variable:-default} syntax, but since .bench uses direct assignment, we need to override it
    # The test scripts use $socket variable, so we set it as an environment variable
    # However, .bench will override it. So we'll need to modify the test script execution or create a wrapper.
    # For now, let's set the environment variable - test scripts that source .bench may override it,
    # but we can also pass it explicitly in the command if needed
    env_vars['socket'] = socket_path  # Set socket environment variable for test scripts
    env_vars['port'] = str(mysql_port)  # Set port environment variable
    
    # Set LD_LIBRARY_PATH for sysbench (needs MySQL client libraries) from config
    lib_dir_x64 = Path(mysql_paths['bmk_lib_dir_x64'])
    lib_dir_arm64 = Path(mysql_paths['bmk_lib_dir_arm64'])
    
    lib_dir = None
    if lib_dir_x64.exists():
        lib_dir = lib_dir_x64
    elif lib_dir_arm64.exists():
        lib_dir = lib_dir_arm64
    
    if lib_dir and lib_dir.exists():
        current_ld_path = os.environ.get('LD_LIBRARY_PATH', '')
        env_vars['LD_LIBRARY_PATH'] = str(lib_dir) + (':' + current_ld_path if current_ld_path else '')
    
    # Create a custom command template that overrides socket after .bench is sourced
    # The test scripts source .bench which has hardcoded socket=/apps/mysql8/data/mysql.sock
    # Solution: Create a temporary wrapper script that sources .bench, overrides socket, then
    # executes the test script but skips its "source .bench" line
    def create_test_command(test_path, users, duration):
        """Create a command that wraps the test script to override socket path."""
        bench_file = script_path / '.bench'
        
        # Create a temporary wrapper script that properly handles socket override
        # Instead of modifying the test script, create a wrapper that:
        # 1. Sources .bench to get all variables (including sb11_MAX, sb11, etc.)
        # 2. Overrides socket and port
        # 3. Executes the test script in the same shell context
        wrapper_fd, wrapper_path = tempfile.mkstemp(suffix='.sh', dir=script_dir, text=True)
        try:
            # Read the test script to inject it into the wrapper
            with open(test_path, 'r') as f:
                test_script_lines = f.readlines()
            
            # Find and skip the "source .bench" line (we'll source it in wrapper header)
            modified_lines = []
            for line in test_script_lines:
                # Match lines like: . $BMK_HOME/.bench (with or without spaces)
                # Also match: source $BMK_HOME/.bench
                if re.match(r'^\s*(\.|source)\s+\$BMK_HOME/\.bench', line):
                    # Skip this line - we already sourced .bench in wrapper header
                    modified_lines.append(f'# Skipped by wrapper: {line.rstrip()}\n')
                else:
                    modified_lines.append(line)
            
            wrapper_content = f"""#!/bin/bash
# Temporary wrapper script to override socket path
# Source .bench to get all variables first
source {bench_file}
# Override socket and port with configured values
export socket={socket_path}
export port={mysql_port}
# Now execute the modified test script
{''.join(modified_lines)}
"""
            os.write(wrapper_fd, wrapper_content.encode('utf-8'))
            os.close(wrapper_fd)
            os.chmod(wrapper_path, 0o755)
            
            # Return command to execute wrapper script
            return ['bash', wrapper_path, users, duration]
        except Exception as e:
            try:
                os.close(wrapper_fd)
            except:
                pass
            try:
                os.unlink(wrapper_path)
            except:
                pass
            raise e
    
    config = {
        'test_script_dir': script_dir,
        'test_command_template': None,  # We'll use custom command function instead
        'create_command': create_test_command,  # Custom command creation function
        'output_parser': parse_sysbench_output,
        'error_indicators': ['FATAL', 'ERROR'],
        'success_indicators': ['Throughput:', 'events/s'],  # MySQL/sysbench-specific success indicators
        'env_vars': env_vars,
        # Ensure BMK_HOME is set for test scripts that source .bench
        'cwd': script_dir  # Run from script directory so .bench can be found
    }
    
    # Create a custom test runner that uses the wrapper command
    class MySQLTestRunner(PerformanceTestRunner):
        def run_test(self, test_script, test_params=None, timeout=None):
            """Override run_test to use custom command creation."""
            test_script_dir = Path(self.config.get('test_script_dir', ''))
            test_path = test_script_dir / test_script
            
            if not test_path.exists():
                # Try as absolute path
                test_path = Path(test_script)
                if not test_path.exists():
                    print(f"  - Error: Test script not found: {test_script}")
                    return None
            
            # Get test parameters
            if test_params is None:
                test_params = {}
            users = test_params.get('users', '1')
            duration = test_params.get('duration', '30')
            
            # Use custom command creation if available
            create_cmd = self.config.get('create_command')
            if create_cmd:
                command = create_cmd(str(test_path), users, duration)
            else:
                # Fallback to default command template
                command_template = self.config.get('test_command_template', ['bash', '{script}'])
                command = []
                for item in command_template:
                    if item == '{script}':
                        command.append(str(test_path))
                    elif item.startswith('{') and item.endswith('}'):
                        param_name = item[1:-1]
                        if param_name in test_params:
                            command.append(str(test_params[param_name]))
                        else:
                            command.append(item)
                    else:
                        command.append(str(item))
            
            env = os.environ.copy()
            env.update(self.config.get('env_vars', {}))
            cwd = self.config.get('cwd', None)
            
            print(f"  - Running test: {' '.join(command)}")
            if cwd:
                print(f"  - Working directory: {cwd}")
            try:
                result = subprocess.run(
                    command,
                    capture_output=True,
                    text=True,
                    env=env,
                    cwd=cwd,
                    timeout=timeout,
                    check=False
                )
                # Cleanup temporary modified script if it was created
                if len(command) > 0 and command[0] == 'bash' and len(command) > 1:
                    script_path_to_clean = command[1]
                    if 'tmp' in str(script_path_to_clean) and script_path_to_clean.endswith('.sh'):
                        try:
                            if Path(script_path_to_clean).exists():
                                os.unlink(script_path_to_clean)
                        except Exception:
                            pass  # Ignore cleanup errors
                return result
            except subprocess.TimeoutExpired as e:
                print(f"  - Error: Test timed out after {timeout}s")
                return None
            except Exception as e:
                print(f"  - Error: Test execution failed: {e}")
                return None
    
    return MySQLTestRunner(config)

