from git import InvalidGitRepositoryError
import os
import subprocess

from src.python.change.FindCodeChange import find_code_change
from src.python.metric.Constant import PREDICT_TARGET_REPOS_DIR, COMMIT_LEVEL_CODE_FILE_CHANGE_DIR
from src.python.metric.extractMetric import extract_single_commit


def get_latest_commit_hash(repo_path: str) -> str:
    """
    获取 Git 仓库的最新 commit hash
    
    参数:
        repo_path (str): Git 仓库的路径
        
    返回:
        str: 最新 commit 的 hash 值
        
    异常:
        FileNotFoundError: 如果路径不存在或不是 Git 仓库
        subprocess.CalledProcessError: 如果 Git 命令执行失败
    """
    repo_dir = os.path.abspath(repo_path)

    # 检查是否是有效的 Git 仓库
    if not is_git_repository(repo_dir):
        raise FileNotFoundError(f"路径不是 Git 仓库: {repo_path}")
    
    try:
        # 使用 Git 命令获取最新 commit hash
        result = subprocess.run(
            ['git', 'rev-parse', 'HEAD'],
            cwd=str(repo_dir),
            capture_output=True,
            text=True,
            check=True
        )
        return result.stdout.strip()
    except subprocess.CalledProcessError as e:
        raise RuntimeError(f"获取 commit hash 失败: {e.stderr}") from e
    

def get_subfolder_paths(target_folder: str) -> list[str]:
    """
    获取目标文件夹下的所有子文件夹的完整路径
    
    参数:
        target_folder (str): 目标文件夹路径
        
    返回:
        list: 包含所有子文件夹完整路径的列表
    """
    target_folder = os.path.abspath(target_folder)
    # 检查目标路径是否存在且是目录
    if not os.path.exists(target_folder):
        raise FileNotFoundError(f"目标文件夹不存在: {target_folder}")
    if not os.path.isdir(target_folder):
        raise NotADirectoryError(f"目标路径不是目录: {target_folder}")
    # 遍历目录下的所有项目
    subfolder_paths = [ 
        os.path.join(target_folder, sf) 
        for sf in os.listdir(target_folder) 
        if os.path.isdir(os.path.join(target_folder, sf))
    ]
    return subfolder_paths


def checkout_latest_local_branch(repo_path: str) -> str:
    """
    切换到本地最新的分支（基于最后提交时间）
    
    参数:
        repo_path (str): Git 仓库路径
        
    返回:
        str: 切换到的分支名
        
    异常:
        RuntimeError: 如果 Git 操作失败
        FileNotFoundError: 如果路径不是 Git 仓库
    """
    # 检查是否是 Git 仓库
    if not is_git_repository(repo_path):
        raise FileNotFoundError(f"路径不是 Git 仓库: {repo_path}")
    
    try:
        # 获取本地分支列表（按提交时间倒序排序）
        branches = subprocess.run(
            ['git', 'for-each-ref', 
             '--sort=-committerdate', 
             '--format=%(refname:short)', 
             'refs/heads/'],
            cwd=repo_path,
            capture_output=True,
            text=True,
            check=True
        ).stdout.splitlines()
        
        if not branches:
            raise RuntimeError("没有本地分支")
        
        latest_branch = branches[0]
        
        # 切换到该分支
        subprocess.run(
            ['git', 'checkout', latest_branch],
            cwd=repo_path,
            check=True
        )
        
        return latest_branch
    except subprocess.CalledProcessError as e:
        raise RuntimeError(f"Git 操作失败: {e.stderr}") from e


def get_full_commit_hash(repo_path: str, short_hash: str) -> str:
    """
    通过短 hash 获取完整的 commit hash
    
    参数:
        repo_path (str): Git 仓库路径
        short_hash (str): 短 commit hash (至少4个字符)
        
    返回:
        str: 完整的 40 字符 commit hash
        
    异常:
        ValueError: 如果短 hash 不存在或仓库无效
    """
    # 基本参数验证
    if not is_git_repository(repo_path):
        raise ValueError(f"仓库路径不存在: {repo_path}")
    if len(short_hash) < 4:
        raise ValueError("短 hash 必须至少包含 4 个字符")
    
    try:
        # 执行 git rev-parse 命令
        result = subprocess.run(
            ['git', '-C', repo_path, 'rev-parse', short_hash],
            capture_output=True,
            text=True,
            check=True
        )
        
        full_hash = result.stdout.strip()
        
        # 验证是否是有效的 40 字符 hash
        if len(full_hash) != 40 or not full_hash.isalnum():
            raise ValueError(f"无效的 hash 格式: {full_hash}")
            
        return full_hash
    except subprocess.CalledProcessError as e:
        # 解析错误信息
        if "ambiguous argument" in e.stderr:
            raise ValueError(f"找不到匹配 '{short_hash}' 的 commit或匹配多个 commit") from e
        else:
            raise ValueError(f"Git 命令执行失败: {e.stderr}") from e


def get_single_commit_file_change(repo_path: str, commit_id: str | None = None):
    """获取单个 commit 的代码变更，并提取相关的性能指标
    """
    # 如果没有提供 commit_id，则获取代码仓最新的 commit
    if commit_id is None:
        commit_id = get_latest_commit_hash(repo_path=repo_path)
    # 强制转换为完整的 commit hash
    commit_id = get_full_commit_hash(repo_path=repo_path, short_hash=commit_id)
    print("当前的commit：", commit_id)
    
    repo_name = os.path.basename(repo_path)
    # 分析结果文件名 - 代码仓库名 + commit_id 的前20个字符
    file_name = f"{repo_name}_{commit_id[:20]}.json"
    
    find_code_change(
        repo_path=repo_path,
        analysis_commit=[commit_id],
        change_store_file=file_name,
        need_repo_path=True
    )
    
    abs_path = os.path.join(COMMIT_LEVEL_CODE_FILE_CHANGE_DIR, file_name)
    metric_csv_file_path = extract_single_commit(
        repo_path=repo_path,
        commit_id=commit_id,
        commit_change_abs_file_path=abs_path
    )
    
    return metric_csv_file_path,commit_id


def is_git_repository(folder_path: str) -> bool:
    """
    检查指定路径是否是 Git 仓库
    
    参数:
        folder_path (str/Path): 要检查的文件夹路径
        
    返回:
        bool: True 是 Git 仓库，False 不是
        
    示例:
        >>> is_git_repository("/path/to/project")
        True
    """
    dot_git_dir = os.path.join(folder_path, ".git")
    return os.path.exists(dot_git_dir) and os.path.isdir(dot_git_dir)


def get_single_commit_metric(repo_path: str | None = None, 
                             commit_id: str | None = None) -> tuple[str, str, str]:
    if repo_path is None:
        repo_ls = get_subfolder_paths(PREDICT_TARGET_REPOS_DIR)
        if len(repo_ls) == 0:
            raise ValueError(f"在 {PREDICT_TARGET_REPOS_DIR} 下未找到任何仓库")
        repo_path = repo_ls[0]
    
    if not is_git_repository(repo_path):
        raise InvalidGitRepositoryError()
    
    branch = checkout_latest_local_branch(repo_path)
    print(f"已强制切换到最新分支: {branch}")
    
    metric_path, full_commit_id = get_single_commit_file_change(repo_path=repo_path, commit_id=commit_id)
    
    return metric_path, str(repo_path), full_commit_id


if __name__ =="__main__":
    print(get_single_commit_metric(repo_path='', commit_id='c6b166d'))