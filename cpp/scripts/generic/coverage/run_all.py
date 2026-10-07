"""
One-click data collection entry script.
Orchestrates the entire performance data collection process.
"""
import os
import sys
from pathlib import Path

# Add scripts directory to path for imports
sys.path.append(str(Path(__file__).resolve().parents[4]))

# Import Constant
from cpp.scripts.Constant import (
    GENERIC_COVERAGE_DATA_DIR as data_dir,
    GENERIC_COVERAGE_REPO_PATH as repo_path,
    GENERIC_COVERAGE_BUILD_DIR as build_dir,
    GENERIC_COVERAGE_TEST_DIR as test_dir,
    GENERIC_COVERAGE_TEST_LIST_FILE as test_list_file,
    GENERIC_COVERAGE_PERFORMANCE_TEST_SCRIPT_DIR as performance_test_script_dir
)

from cpp.scripts.generic.coverage.getperformancedata import entry_point as collect_performance_entry

def check_prerequisites():
    """Check if all prerequisites are met."""
    print("🔍 Checking prerequisites...")
    
    all_ok = True
    checks = {
        'Repository path': Path(repo_path).exists(),
        'Build directory': Path(build_dir).exists() or True,
        'Test directory': Path(test_dir).exists() or True,
        'Test list file': Path(test_list_file).exists(),
        'Data directory': Path(data_dir).exists() or True,
    }
    
    for name, status in checks.items():
        if not status and name != 'Build directory' and name != 'Test directory' and name != 'Data directory':
            all_ok = False
            print(f"  ❌ {name} is missing.")
            break
    
    return all_ok


def collect_performance():
    """Collect performance data (optional)."""
    print("\n" + "="*60)
    print("Step: Collecting performance data (optional)")
    print("="*60)
    
    try:
        results = collect_performance_entry()
        return True
    except Exception as e:
        print(f"  ⚠️  Performance data collection failed: {e}")
        return False


def main():
    """Main execution function."""
    print("\n" + "="*60)
    print("Generic Performance Data Collection")
    print("="*60)
    
    # Check prerequisites
    if not check_prerequisites():
        print("\n❌ Prerequisites check failed. Please fix the issues above.")
        return 1
    
    # Collect performance data
    collect_performance()
    
    print("\n" + "="*60)
    print("Data collection completed. Check the results in each step to ensure success.")
    print("="*60)
    
    # Skip displaying test_execution.json results (file is no longer generated)
    # The file was always empty and not used by other modules
    
    print("\nNext steps:")
    print("  1. (Optional) Run additional performance tests as needed")
    print("  2. (Optional) Build and test multiple commits as needed")
    
    return 0


def entry_point():
    """Entry function for performance data collection."""
    return main()


if __name__ == "__main__":
    sys.exit(main())

