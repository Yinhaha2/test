"""
Generic performance data collection script.
Completely decoupled from project-specific logic.
Works with any project by using project-specific implementations.
"""
import os
import json
import subprocess
import shutil
from pathlib import Path
import sys

# Add scripts directory to path for imports
_SCRIPTS_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

# Add coverage directory to path for imports
_COVERAGE_DIR = os.path.dirname(os.path.abspath(__file__))
if _COVERAGE_DIR not in sys.path:
    sys.path.insert(0, _COVERAGE_DIR)

try:
    from service_manager import ServiceManager
    from performance_test import PerformanceTestRunner, save_performance_results
except ImportError:
    from .service_manager import ServiceManager
    from .performance_test import PerformanceTestRunner, save_performance_results

# Import project-specific implementations (user-defined)
# The project module name is read from Constant.PROJECT_MODULE_NAME
import importlib
try:
    from cpp.scripts.Constant import PROJECT_MODULE_NAME
except ImportError:
    import importlib.util
    constant_path = os.path.join(_SCRIPTS_DIR, 'Constant.py')
    if os.path.exists(constant_path):
        spec = importlib.util.spec_from_file_location("Constant", constant_path)
        Constant = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(Constant)
        PROJECT_MODULE_NAME = getattr(Constant, 'PROJECT_MODULE_NAME', None)
    else:
        PROJECT_MODULE_NAME = None  # No default - must be configured in Constant.py

# Dynamically import from the project module specified in Constant.py
if not PROJECT_MODULE_NAME:
    raise ValueError("PROJECT_MODULE_NAME must be set in Constant.py. Please configure your project module name.")

try:
    # Try absolute import first
    project_module = importlib.import_module(PROJECT_MODULE_NAME)
    create_project_service_manager = getattr(project_module, 'create_service_manager')
    create_project_test_runner = getattr(project_module, 'create_test_runner')
    build_project_impl = getattr(project_module, 'build_project')
    prepare_project_environment = getattr(project_module, 'prepare_environment')
    get_service_config = getattr(project_module, 'get_service_config', None)  # Optional
    get_execution_config = getattr(project_module, 'get_execution_config', None)  # Optional
except (ImportError, AttributeError):
    try:
        # Try relative import from coverage directory
        project_module = importlib.import_module(f'.{PROJECT_MODULE_NAME}', package='generic.coverage')
        create_project_service_manager = getattr(project_module, 'create_service_manager')
        create_project_test_runner = getattr(project_module, 'create_test_runner')
        build_project_impl = getattr(project_module, 'build_project')
        prepare_project_environment = getattr(project_module, 'prepare_environment')
        get_service_config = getattr(project_module, 'get_service_config', None)  # Optional
        get_execution_config = getattr(project_module, 'get_execution_config', None)  # Optional
    except (ImportError, AttributeError) as e:
        # Fallback: user needs to provide their own implementations
        def create_project_service_manager(*args, **kwargs):
            raise NotImplementedError(f"Project service manager not available. Please provide project-specific implementation in '{PROJECT_MODULE_NAME}' module. Error: {e}")
        def create_project_test_runner(*args, **kwargs):
            raise NotImplementedError(f"Project test runner not available. Please provide project-specific implementation in '{PROJECT_MODULE_NAME}' module. Error: {e}")
        def build_project_impl(*args, **kwargs):
            raise NotImplementedError(f"Project build not available. Please provide project-specific implementation in '{PROJECT_MODULE_NAME}' module. Error: {e}")
        def prepare_project_environment(*args, **kwargs):
            raise NotImplementedError(f"Project environment preparation not available. Please provide project-specific implementation in '{PROJECT_MODULE_NAME}' module. Error: {e}")
        get_service_config = None
        get_execution_config = None

# Import Constant
from cpp.scripts.Constant import (
    GENERIC_COVERAGE_DATA_DIR as data_dir,
    GENERIC_COVERAGE_REPO_PATH as repo_path,
    GENERIC_COVERAGE_BUILD_DIR as build_dir,
    GENERIC_COVERAGE_TEST_DIR as test_dir,
    GENERIC_COVERAGE_TEST_COVERAGE_FILE as test_coverage_file,
    GENERIC_COVERAGE_PERFORMANCE_CSV_PATH as performance_csv_path,
    GENERIC_COVERAGE_TEST_USERS as test_users,
    GENERIC_COVERAGE_TEST_DURATION as test_duration,
    GENERIC_COVERAGE_TEST_LIST_FILE as test_list_file,
    COMMIT_LIST_FILE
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


def collect_performance_data(
    commits: list,
    test_coverage_data: list,
    service_manager_factory,
    test_runner: PerformanceTestRunner,
    build_project_func=None,
    prepare_environment_func=None,
    test_params: dict = None,
    fallback_test_list: list = None
):
    """
    Generic performance data collection function.
    
    Args:
        commits: List of commit hashes to process
        test_coverage_data: List of test coverage entries (from coverage collection)
        service_manager_factory: Function that creates ServiceManager for a given install_dir
        test_runner: PerformanceTestRunner instance
        build_project_func: Project-specific build function (if None, uses default from project module)
        prepare_environment_func: Project-specific environment preparation function (if None, uses default)
        test_params: Test parameters dictionary (if None, uses default from Constant)
        fallback_test_list: Optional list of test paths to use when no coverage data is available for a commit
        
    Returns:
        List of performance results
    """
    if build_project_func is None:
        build_project_func = build_project_impl
    if prepare_environment_func is None:
        prepare_environment_func = prepare_project_environment
    
    if test_params is None:
        test_params = {
            'users': test_users,
            'duration': test_duration
        }
    
    # Create commit to tests mapping from coverage data
    commit_to_tests_map = {}
    for entry in test_coverage_data:
        commit = entry.get('commit_hash')
        test_script = entry.get('test_case')
        if commit and test_script:
            test_name = Path(test_script).stem
            if commit not in commit_to_tests_map:
                commit_to_tests_map[commit] = set()
            commit_to_tests_map[commit].add((test_name, test_script))
    
    # Use fallback test list if provided (for commits without coverage data)
    fallback_tests = fallback_test_list or []
    if fallback_tests:
        print(f"  - Using fallback test list with {len(fallback_tests)} test case(s)")
    
    all_results = []
    repo_path_obj = Path(repo_path)
    build_dir_path = Path(build_dir)
    
    for i, commit_hash in enumerate(commits, 1):
        print(f"\n{'='*25} Processing Commit: {commit_hash} ({i}/{len(commits)}) {'='*25}")
        
        # Find affected test cases from coverage data
        affected_tests = list(commit_to_tests_map.get(commit_hash, []))
        
        # If no tests found in coverage data, use fallback test list
        if not affected_tests:
            if fallback_tests:
                print(f"  - Info: No test cases found in coverage data for this commit.")
                print(f"  - Using fallback test list ({len(fallback_tests)} tests)")
                # Convert test paths to (test_name, test_path) tuples
                affected_tests = [(Path(test_path).stem, test_path) for test_path in fallback_tests]
            else:
                print(f"  - Warning: No test cases found for this commit and no fallback test list available, skipping.")
                continue
        else:
            print(f"  - Found {len(affected_tests)} test case(s) from coverage data for this commit")
        
        # Build project for this commit (if build function provided)
        if build_project_func:
            print(f"\n🔨 Building project for commit {commit_hash}...")
            if not build_project_func(repo_path_obj, build_dir_path, commit_hash):
                print(f"  ❌ Build failed for commit {commit_hash}, skipping this version.")
                continue
            print(f"  ✅ Build completed for commit {commit_hash}")
        else:
            print(f"  ⚠️  Warning: No build function provided, skipping build step")
        
        build_path = build_dir_path / f'build-{commit_hash}'
        
        # Prepare service environment
        service_manager = service_manager_factory(build_path)
        if prepare_environment_func:
            # Get password from service config if available (project-specific config key)
            # The config key name is project-specific and should be defined in project module
            # Try to get password from service manager's env_vars (project-specific key)
            prep_password = ''
            if hasattr(service_manager, 'config') and 'env_vars' in service_manager.config:
                # Get password from env_vars - the key name is project-specific
                # For MySQL it's 'MYSQL_PWD', for other projects it might be different
                for key in service_manager.config['env_vars']:
                    if 'PWD' in key.upper() or 'PASSWORD' in key.upper():
                        prep_password = service_manager.config['env_vars'][key]
                        break
            if not prep_password and get_service_config:
                service_config = get_service_config()
                prep_password = service_config.get('password', '')
            if not prepare_environment_func(build_path, password=prep_password, prepare_commands=None):
                print(f"  - Service preparation failed, skipping this version.")
                continue
        
        # Run tests
        results = []
        for test_idx, (test_name, test_path) in enumerate(affected_tests, 1):
            print(f"\n{'-'*20} Running test: {test_name} ({test_idx}/{len(affected_tests)}) {'-'*20}")
            
            # Ensure test_path is a Path object
            if isinstance(test_path, str):
                test_path = Path(test_path)
            
            # Verify test path exists
            if not test_path.exists():
                print(f"  - ⚠️  Warning: Test script not found: {test_path}, skipping")
                continue
            
            # Shutdown any existing service instances
            service_manager.shutdown_service(graceful=True)
            # Wait a bit for service to fully shutdown
            import time
            time.sleep(2)
            
            # Start service
            service_proc = service_manager.start_service()
            if not service_proc:
                print(f"  - ⚠️  Warning: Service failed to start for test {test_name}, skipping")
                continue
            
            # Prepare test data if project-specific function is available
            # This is needed for tests that require database tables or other test data
            try:
                # Try to get prepare_test_data from project module
                prepare_test_data_func = getattr(project_module, 'prepare_test_data', None)
                if prepare_test_data_func:
                    # Get password from service manager's env_vars (project-specific key)
                    prep_password = ''
                    if hasattr(service_manager, 'config') and 'env_vars' in service_manager.config:
                        # Get password from env_vars - the key name is project-specific
                        for key in service_manager.config['env_vars']:
                            if 'PWD' in key.upper() or 'PASSWORD' in key.upper():
                                prep_password = service_manager.config['env_vars'][key]
                                break
                    if not prep_password and get_service_config:
                        service_config = get_service_config()
                        prep_password = service_config.get('password', '')
                    print(f"  - Preparing test data...")
                    prepare_test_data_func(test_dir=build_path, password=prep_password)
            except Exception as e:
                print(f"  - ⚠️  Warning: Could not prepare test data: {e}")
                # Continue anyway - test might not need prepared data
            
            # Run test
            result = test_runner.run_test(str(test_path), test_params=test_params)
            
            # Shutdown service
            service_manager.shutdown_service(graceful=True)
            try:
                if service_proc:
                    service_proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                if service_proc:
                    service_proc.kill()
            
            # Parse and save results
            if result:
                is_success = test_runner.is_successful(result)
                print(f"  - Test result: returncode={result.returncode}, successful={is_success}")
                if not is_success:
                    print(f"  - Test failed or returned error indicators")
                    if result.stdout:
                        print(f"  - Stdout preview: {result.stdout[:500]}")
                    if result.stderr:
                        print(f"  - Stderr preview: {result.stderr[:500]}")
                
                if is_success:
                    stats = test_runner.parse_output(result, test_name)
                    stats['commit_hash'] = commit_hash
                    
                    # Check if performance metrics were actually parsed
                    # If only test_case and commit_hash are present, parsing likely failed
                    performance_keys = ['events_per_sec', 'time_elapsed', 'total_events', 
                                      'latency_min', 'latency_avg', 'latency_max']
                    has_performance_data = any(key in stats and stats[key] is not None 
                                             for key in performance_keys)
                    
                    if has_performance_data:
                        results.append(stats)
                        print(f"  ✅ Performance data parsed successfully for {test_name}")
                    else:
                        print(f"  ⚠️  Warning: No performance metrics parsed for {test_name}")
                        print(f"  - Test may have run, but output format doesn't match parser")
                        print(f"  - Return code: {result.returncode}")
                        print(f"  - Output length: {len(result.stdout) if result.stdout else 0} chars stdout, {len(result.stderr) if result.stderr else 0} chars stderr")
                        # Don't save incomplete results
                else:
                    print(f"  - Skipping result parsing due to test failure")
            else:
                print(f"  - ⚠️  Warning: Test result is None - test may not have executed")
        
        # Save results for this commit immediately (incremental save)
        if results:
            all_results.extend(results)
            performance_columns = [
                'commit_hash', 'test_case', 'events_per_sec', 'time_elapsed', 'total_events',
                'latency_min', 'latency_avg', 'latency_max', 'latency_95th_percentile', 'latency_sum',
                'events_avg', 'events_stddev', 'execution_time_avg', 'execution_time_stddev'
            ]
            # Save incrementally - append mode
            save_performance_results(results, performance_csv_path, performance_columns)
            print(f"\n  ✅ Saved {len(results)} result(s) for commit {commit_hash} to {performance_csv_path}")
        else:
            print(f"\n  ⚠️  No results collected for commit {commit_hash}")
        
        print(f"\n  ✅ Completed processing commit {commit_hash} ({i}/{len(commits)})")
    
    # All commits processed - results are already saved incrementally
    if all_results:
        print(f"\n{'='*60}")
        print(f"✅ Performance data collection completed")
        print(f"  - Total commits processed: {len(commits)}")
        print(f"  - Total results collected: {len(all_results)}")
        print(f"  - Results saved to: {performance_csv_path}")
        print(f"{'='*60}")
    else:
        print(f"\n{'='*60}")
        print(f"⚠️  No performance data collected")
        print(f"  - Total commits processed: {len(commits)}")
        print(f"{'='*60}")
    
    return all_results


def entry_point():
    """Entry function for performance data collection."""
    # Read commit list
    commit_list_file = Path(COMMIT_LIST_FILE)
    
    if not commit_list_file.exists():
        print("Error: Missing required file.")
        print(f"  - Commit list: {commit_list_file}")
        print("  - Please create this file with one commit hash per line")
        raise FileNotFoundError(f"Commit list file not found: {commit_list_file}")
    
    with open(commit_list_file, 'r') as f:
        all_commits = [line.strip() for line in f if line.strip()]
    
    if not all_commits:
        print("Warning: No commits found in commit list file.")
        print(f"  - File: {commit_list_file}")
        return []
    
    # Apply commit limit from project-specific configuration
    commits = all_commits
    if get_execution_config:
        try:
            execution_config = get_execution_config()
            max_commits = execution_config.get('max_commits')
            
            original_count = len(all_commits)
            
            # Apply commit limit
            if max_commits is not None and max_commits > 0:
                commits = commits[:max_commits]
                print(f"  - Commit limit applied: Processing {len(commits)}/{original_count} commits (max_commits={max_commits})")
            elif max_commits is None:
                print(f"  - No commit limit: Processing all {len(commits)} commits")
        except Exception as e:
            print(f"  - Error: Could not get execution config, processing all commits: {e}")
            import traceback
            traceback.print_exc()
    else:
        print(f"  - No execution config available: Processing all {len(commits)} commits")
    
    # Try to load coverage data if available (optional)
    test_coverage_data = []
    coverage_file = Path(test_coverage_file)
    if coverage_file.exists():
        try:
            with open(coverage_file, 'r') as f:
                test_coverage_data = json.load(f)
            print(f"  - Loaded {len(test_coverage_data)} test coverage entries from coverage file")
        except Exception as e:
            print(f"  - Warning: Could not load coverage file: {e}")
            test_coverage_data = []
    else:
        print(f"  - Coverage file not found: {coverage_file}")
        print("  - Will use test list file instead")
    
    # Load test list file (required when coverage file is not available)
    fallback_test_list = []
    if test_list_file and Path(test_list_file).exists():
        try:
            with open(test_list_file, 'r') as f:
                all_test_names = [line.strip() for line in f if line.strip() and not line.strip().startswith('#')]
            
            if all_test_names:
                # Get max_tests limit from project-specific configuration
                max_tests = None
                try:
                    # Try to get from project module (already imported)
                    get_test_params_func = getattr(project_module, 'get_test_params', None)
                    if get_test_params_func:
                        test_params = get_test_params_func()
                        max_tests = test_params.get('max_tests')
                        if max_tests is not None:
                            print(f"  - Found max_tests limit: {max_tests}")
                except Exception as e:
                    print(f"  - Warning: Could not get max_tests from config: {e}")
                    pass
                
                # Apply max_tests limit if configured
                if max_tests is not None and max_tests > 0:
                    original_count = len(all_test_names)
                    all_test_names = all_test_names[:max_tests]
                    print(f"  - Test limit applied: Using {len(all_test_names)}/{original_count} test case(s) (max_tests={max_tests})")
                else:
                    print(f"  - No test limit: Using all {len(all_test_names)} test case(s)")
                
                # Convert test names to full paths
                try:
                    from cpp.scripts.Constant import GENERIC_COVERAGE_PERFORMANCE_TEST_SCRIPT_DIR as performance_test_script_dir
                except ImportError:
                    import importlib.util
                    constant_path = os.path.join(_SCRIPTS_DIR, 'Constant.py')
                    spec = importlib.util.spec_from_file_location("Constant", constant_path)
                    Constant = importlib.util.module_from_spec(spec)
                    spec.loader.exec_module(Constant)
                    performance_test_script_dir = Constant.GENERIC_COVERAGE_PERFORMANCE_TEST_SCRIPT_DIR
                
                # Convert to full paths
                script_dir = Path(performance_test_script_dir)
                fallback_test_list = [str(script_dir / test_name) for test_name in all_test_names if (script_dir / test_name).exists()]
                
                if len(fallback_test_list) < len(all_test_names):
                    print(f"  - ⚠️  Warning: Only {len(fallback_test_list)}/{len(all_test_names)} test cases found in script directory")
                
                print(f"  - Loaded {len(fallback_test_list)} test cases from test list file")
            else:
                print(f"  - Warning: Test list file is empty")
        except Exception as e:
            print(f"  - Warning: Could not load test list file: {e}")
            import traceback
            traceback.print_exc()
    else:
        print(f"  - Warning: Test list file not found: {test_list_file}")
    
    # If no test coverage data and no fallback test list, cannot proceed
    if not test_coverage_data and not fallback_test_list:
        print("Error: Cannot collect performance data.")
        print("  - Coverage file not found and test list file not available or empty")
        print(f"  - Coverage file: {coverage_file}")
        print(f"  - Test list file: {test_list_file}")
        return []
    
    # Get project-specific service configuration
    if get_service_config:
        service_config = get_service_config()
        password = service_config.get('password', '')
        gcov_prefix_strip = service_config.get('gcov_prefix_strip', 2)
    else:
        # Fallback to defaults if config function not available
        password = ''
        gcov_prefix_strip = 2
    
    # Configure service manager factory
    def create_service_manager(install_dir):
        return create_project_service_manager(
            install_dir=install_dir,
            password=password,
            gcov_prefix=str(install_dir),
            gcov_prefix_strip=gcov_prefix_strip
        )
    
    # Configure test runner
    try:
        from cpp.scripts.Constant import GENERIC_COVERAGE_PERFORMANCE_TEST_SCRIPT_DIR as performance_test_script_dir
    except ImportError:
        import importlib.util
        constant_path = os.path.join(_SCRIPTS_DIR, 'Constant.py')
        spec = importlib.util.spec_from_file_location("Constant", constant_path)
        Constant = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(Constant)
        performance_test_script_dir = Constant.GENERIC_COVERAGE_PERFORMANCE_TEST_SCRIPT_DIR
    
    test_runner = create_project_test_runner(
        script_dir=performance_test_script_dir,
        password=password
    )
    
    # Collect performance data - explicitly pass build and prepare functions
    # Use fallback_test_list as primary test list if no coverage data is available
    return collect_performance_data(
        commits=commits,
        test_coverage_data=test_coverage_data if test_coverage_data else [],  # Pass empty list if no coverage data
        service_manager_factory=create_service_manager,
        test_runner=test_runner,
        build_project_func=build_project_impl,  # Explicitly pass build function to ensure each commit is built
        prepare_environment_func=prepare_project_environment,  # Explicitly pass prepare function
        fallback_test_list=fallback_test_list  # Pass fallback test list (will be used if no coverage data)
    )

