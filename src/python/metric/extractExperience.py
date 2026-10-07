import subprocess
import os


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
    class_set=set()
    
    # 文件去重
    for class_method in file_methods:
        if class_method['new_file_path'] is None:
            continue
        class_set.add(class_method['new_file_path'])

    dev_list = None
    for class_path in class_set:
        # use blame to extract the dev list and year
        dev_list_cmd = "git blame %s..%s %s|awk -F ['(-'] '{print $2}'| sort -u" %(parent_commit, current_commit, class_path)  # Stefan Podkowinski 2017
        # print devListCmd
        dev_list = subprocess.getoutput(dev_list_cmd)
        dev_list = dev_list.split('\n')
        for developer in dev_list:
            #print('developer:',developer)
            developer = developer[:-5].strip()  # remove the year 2017,get the developer
            if exp_hash.get(developer) is not None:
                exps += exp_hash[developer][0]
                recent_exps += exp_hash[developer][1]
            else:
                exps += 0
                recent_exps += 0

    if dev_list is None:
        raise ValueError("dev_list is None")

    exps /= len(dev_list)
    recent_exps /= len(dev_list)
    #sh.cd(runtime_dir)
    os.chdir(runtime_dir)

    return [exps, recent_exps]#返回开发人员经验的平均值
