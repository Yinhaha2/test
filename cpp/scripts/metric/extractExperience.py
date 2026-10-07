import subprocess
import os
import sys
from datetime import datetime
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[3]))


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

# def get_experience():
#     exp_file = open(experience_filename)
#     exp_list = exp_file.readlines()#读取所有行并返回一个列表
#     exp_hash = {}

#     for exp in exp_list:  # exp file format Sylvain Lebresne#92#2764
#         if exp.startswith('#'):
#             continue
#         developer = exp.split('#')[0]#将字符串分成三部分，第一部分为开发人员
#         recent_exp = int(exp.split('#')[1])#近期开发经验
#         all_exp = int(exp.split('#')[2][:-1])#总共开发经验
#         exp_hash[developer] = [recent_exp, all_exp]  # developer is key, value is list, two elements
#     return exp_hash


def extract_experience(hadoop_repo,current_commit,parent_commit,file_methods):
    runtime_dir = os.getcwd()#获得当前工作目录
    os.chdir(hadoop_repo)
    #sh.cd(hadoop_repo)

    exp_hash = calculate_exp_and_rexp(hadoop_repo,current_commit)

    checkout_cmd = "git checkout %s" % parent_commit  # checkout to the parent commit, get the file path
    subprocess.getoutput(checkout_cmd)
    exps = recent_exps = 0
    class_set = set()
    all_developers = set()  # 收集所有开发者
    
    # 文件去重
    for class_method in file_methods:
        file_path = class_method.get('new_file_path') or class_method.get('change_file_path')
        if file_path is None:
            continue
        class_set.add(file_path)

    for class_path in class_set:
        # use blame to extract the dev list and year
        dev_list_cmd = "git blame %s..%s %s|awk -F ['(-'] '{print $2}'| sort -u" %(parent_commit, current_commit, class_path)  # Stefan Podkowinski 2017
        # print devListCmd
        dev_list_output = subprocess.getoutput(dev_list_cmd)
        if not dev_list_output.strip():
            continue  # 如果没有输出，跳过这个文件
        dev_list = dev_list_output.split('\n')
        for developer_line in dev_list:
            if not developer_line.strip():
                continue
            #print('developer:',developer)
            try:
                developer = developer_line[:-5].strip()  # remove the year 2017,get the developer
                all_developers.add(developer)  # 添加到集合中
                if exp_hash.get(developer) is not None:
                    exps += exp_hash[developer][0]
                    recent_exps += exp_hash[developer][1]
                else:
                    exps += 0
                    recent_exps += 0
            except (IndexError, AttributeError):
                # 如果格式不符合预期，跳过这一行
                continue
    
    # 计算平均值（只有当有开发者时才计算）
    if len(all_developers) > 0:
        exps /= len(all_developers)
        recent_exps /= len(all_developers)
    else:
        # 如果没有找到任何开发者，返回 0
        exps = 0
        recent_exps = 0
    #sh.cd(runtime_dir)
    os.chdir(runtime_dir)

    return [exps, recent_exps]#返回开发人员经验的平均值
