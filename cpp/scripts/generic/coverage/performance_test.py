"""
Generic performance test interface for coverage collection.
Abstracts performance test execution and result parsing.
"""
import os
import subprocess
import re
import csv
from pathlib import Path
from typing import Dict, List, Optional, Callable, Any


class PerformanceTestRunner:
    """
    Generic performance test runner that can be configured for different test frameworks.
    """
    
    def __init__(self, config: Dict[str, Any]):
        """
        Initialize performance test runner with configuration.
        
        Args:
            config: Dictionary containing:
                - test_script_dir: Directory containing test scripts
                - test_command_template: Template for running tests (e.g., ['bash', '{script}', '{users}', '{duration}'])
                - output_parser: Function that parses test output and returns dict of metrics
                - error_indicators: List of strings that indicate test failure
                - env_vars: Dictionary of environment variables to set
        """
        self.config = config
    
    def run_test(
        self,
        test_script: str,
        test_params: Optional[Dict[str, Any]] = None,
        timeout: Optional[int] = None
    ) -> Optional[subprocess.CompletedProcess]:
        """
        Run a performance test script.
        
        Args:
            test_script: Name or path of the test script
            test_params: Dictionary of parameters to pass to the test (e.g., {'users': '2', 'duration': '30'})
            timeout: Timeout in seconds (None for no timeout)
            
        Returns:
            CompletedProcess if successful, None otherwise
        """
        test_script_dir = Path(self.config.get('test_script_dir', ''))
        test_path = test_script_dir / test_script
        
        if not test_path.exists():
            # Try as absolute path
            test_path = Path(test_script)
            if not test_path.exists():
                print(f"  - Error: Test script not found: {test_script}")
                return None
        
        command_template = self.config.get('test_command_template', ['bash', '{script}'])
        command = []
        for item in command_template:
            if item == '{script}':
                command.append(str(test_path))
            elif item.startswith('{') and item.endswith('}'):
                param_name = item[1:-1]
                if test_params and param_name in test_params:
                    command.append(str(test_params[param_name]))
                else:
                    command.append(item)  # Keep placeholder if not provided
            else:
                command.append(str(item))
        
        env = os.environ.copy()
        env.update(self.config.get('env_vars', {}))
        
        # Get working directory from config (for scripts that need to source .bench)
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
            return result
        except subprocess.TimeoutExpired as e:
            print(f"  - Error: Test timed out after {timeout}s")
            return None
        except Exception as e:
            print(f"  - Error: Test execution failed: {e}")
            return None
    
    def parse_output(self, result: subprocess.CompletedProcess, test_case: str) -> Dict[str, Any]:
        """
        Parse performance test output using configured parser.
        
        Args:
            result: CompletedProcess from test execution
            test_case: Name of the test case
            
        Returns:
            Dictionary of parsed metrics
        """
        parser = self.config.get('output_parser')
        if parser:
            return parser(result.stdout, result.stderr, test_case)
        else:
            # Default: return basic info
            return {
                'test_case': test_case,
                'returncode': result.returncode,
                'stdout': result.stdout[:1000],  # First 1000 chars
                'stderr': result.stderr[:1000]
            }
    
    def is_successful(self, result: Optional[subprocess.CompletedProcess]) -> bool:
        """
        Check if test execution was successful.
        
        Args:
            result: CompletedProcess from test execution
            
        Returns:
            True if successful, False otherwise
        """
        if not result:
            return False
        
        if result.returncode != 0:
            return False
        
        error_indicators = self.config.get('error_indicators', ['FATAL', 'ERROR'])
        success_indicators = self.config.get('success_indicators', [])  # Optional: list of strings that indicate success
        output = result.stdout + result.stderr
        
        # Check for error indicators
        for indicator in error_indicators:
            if indicator in output:
                return False
        
        # Check for success indicators if configured (project-specific)
        # This allows projects to specify what indicates a successful test run
        if success_indicators:
            for indicator in success_indicators:
                if indicator in output:
                    return True
        
        # If no success indicators configured, assume success if no errors found
        return True


# Note: Project-specific test runner creation functions are in project-specific modules
# Import them from there if needed:
# from .mysql import create_mysql_test_runner as create_project_test_runner


def save_performance_results(
    results: List[Dict[str, Any]],
    output_file: Path,
    columns: Optional[List[str]] = None
):
    """
    Save performance test results to CSV file.
    
    Args:
        results: List of dictionaries containing performance metrics
        output_file: Path to output CSV file
        columns: List of column names (if None, uses all keys from first result)
    """
    if not results:
        print("  - Warning: No results to save.")
        return
    
    if columns is None:
        columns = list(results[0].keys())
    
    is_first_write = not output_file.exists()
    
    try:
        with open(output_file, 'a', newline='') as f:
            writer = csv.DictWriter(f, fieldnames=columns)
            if is_first_write:
                writer.writeheader()
            for result in results:
                writer.writerow({k: v for k, v in result.items() if k in columns})
        print(f"  - Performance data saved to {output_file}")
    except IOError as e:
        print(f"  - Error: Failed to write to CSV file: {e}")

