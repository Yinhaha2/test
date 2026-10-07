import os
import subprocess
from datetime import datetime

def run_git_command(command, repo_path):
    """Run a git command in the specified repository and return the output."""
    result = subprocess.run(
        command,
        cwd=repo_path,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        shell=True,
    )
    if result.returncode != 0:
        raise Exception(f"Git command failed: {result.stderr.strip()}")
    return result.stdout.strip()

def get_commits_by_author(repo_path, commit):
    """Get all commits up to the specified commit grouped by author."""
    log_output = run_git_command(f'git log {commit} --pretty=format:"%H|%an|%at"', repo_path)
    commits = {}
    for line in log_output.splitlines():
        commit_hash, author, timestamp = line.split('|')
        timestamp = int(timestamp)
        if author not in commits:
            commits[author] = []
        commits[author].append((commit_hash, timestamp))
    return commits

def calculate_exp_and_rexp(repo_path, commit, decay_factor=0.5):
    """
    Calculate EXP and REXP for all developers based on the given commit.
    
    Args:
        repo_path (str): Path to the git repository.
        commit (str): Target commit hash.
        decay_factor (float): Exponential decay factor for time weighting.
    
    Returns:
        dict: A dictionary mapping authors to their EXP and REXP values.
    """
    commits_by_author = get_commits_by_author(repo_path, commit)
    current_time = int(run_git_command(f'git show -s --format=%at {commit}', repo_path))
    
    results = {}
    for author, commits in commits_by_author.items():
        total_deltas = len(commits)
        exp = total_deltas  # Simple EXP as total commits
        
        # Calculate REXP using time decay
        rexp = 0
        for _, timestamp in commits:
            age_in_years = (current_time - timestamp) / (365 * 24 * 3600)
            weight = decay_factor ** age_in_years
            rexp += weight
        
        results[author] = (exp, int(rexp))
    
    return results

def save_results(results, output_file="developer_experience.txt"):
    """Save results to a file in the specified format."""
    with open(output_file, "w") as f:
        for author, (exp, rexp) in sorted(results.items(), key=lambda x: x[1][1], reverse=True):
            f.write(f"{author}#{rexp}#{exp}\n")

if __name__ == "__main__":
    import argparse
    
    parser = argparse.ArgumentParser(description="Calculate developer experience and recent experience.")
    parser.add_argument("repo_path", help="Path to the Git repository.")
    parser.add_argument("commit", help="Target commit hash.")
    parser.add_argument("--output", default="developer_experience.txt", help="Output file for results.")
    args = parser.parse_args()
    
    try:
        if not os.path.isdir(args.repo_path):
            raise Exception(f"The specified path is not a valid directory: {args.repo_path}")
        
        results = calculate_exp_and_rexp(args.repo_path, args.commit)
        save_results(results, args.output)
        print(f"Developer experience saved to {args.output}")
    except Exception as e:
        print(f"Error: {e}")
