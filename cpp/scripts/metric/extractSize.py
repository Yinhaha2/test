import subprocess
import sh
import os
from lxml import etree
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[3]))


def get_git_diff(commit1, commit2, paths=None, cwd=None):
    """
    获取两个提交之间的 git diff 输出，跳过二进制文件。

    参数:
        commit1 (str): 较早的提交哈希。
        commit2 (str): 较新的提交哈希。
        paths (list, optional): 限制 diff 的文件路径列表。
        cwd (str, optional): git 命令的工作目录。

    返回:
        str: git diff 的输出文本。
    """
    cmd = ['git', 'diff', commit1, commit2, '--diff-filter=ACMRT']
    if paths:
        cmd.extend(['--'] + paths)
    try:
        # 使用 --text 选项强制将所有文件视为文本
        cmd.append('--text')
        result = subprocess.check_output(cmd, stderr=subprocess.STDOUT, cwd=cwd).decode('utf-8', errors='replace')
        return result
    except subprocess.CalledProcessError as e:
        print(f"执行 git diff 失败: {e.output.decode('utf-8', errors='replace')}", file=sys.stderr)
        sys.exit(1)


def is_code_line(line, in_multi_line_comment):
    """
    判断一行是否为有效的代码行（不包括空行和注释行）。

    参数:
        line (str): 要判断的代码行。
        in_multi_line_comment (bool): 当前是否处于多行注释块中。

    返回:
        tuple: (是否为有效代码行, 是否处于多行注释块中)
    """
    stripped = line.strip()
    if not stripped:
        return False, in_multi_line_comment  # 空行

    # 如果当前在多行注释块中
    if in_multi_line_comment:
        end_comment_pos = stripped.find('*/')
        if end_comment_pos != -1:
            # 结束多行注释
            remaining = stripped[end_comment_pos + 2:].strip()
            if remaining.startswith('//') or remaining.startswith('/*'):
                # 余下部分仍然是注释
                return False, False
            elif remaining:
                # 余下部分是代码
                return True, False
            else:
                return False, False
        else:
            # 仍在多行注释中
            return False, True

    # 检查单行注释
    if stripped.startswith('//'):
        return False, in_multi_line_comment

    # 检查多行注释开始
    start_comment_pos = stripped.find('/*')
    if start_comment_pos != -1:
        end_comment_pos = stripped.find('*/', start_comment_pos + 2)
        if end_comment_pos != -1:
            # 多行注释在同一行内开始和结束
            before_comment = stripped[:start_comment_pos].strip()
            after_comment = stripped[end_comment_pos + 2:].strip()
            if before_comment and after_comment:
                return True, False
            elif before_comment or after_comment:
                return True, False
            else:
                return False, in_multi_line_comment
        else:
            # 多行注释开始，尚未结束
            before_comment = stripped[:start_comment_pos].strip()
            if before_comment:
                return True, True
            else:
                return False, True

    # 不是注释或空行
    return True, in_multi_line_comment


def parse_diff(diff_text):
    """
    解析 git diff 输出，统计有效增加和删除的行数。

    参数:
        diff_text (str): git diff 的输出文本。

    返回:
        tuple: (增加的有效行数, 删除的有效行数)
    """
    added = 0
    deleted = 0
    in_multi_line_comment = False

    for line in diff_text.split('\n'):
        if line.startswith('+++') or line.startswith('---') or line.startswith('diff') or line.startswith(
                'index') or line.startswith('@@'):
            continue  # 跳过 diff 元数据行

        if line.startswith('+') and not line.startswith('+++'):
            code_line = line[1:]
            is_code, in_multi_line_comment = is_code_line(code_line, in_multi_line_comment)
            if is_code:
                added += 1
        elif line.startswith('-') and not line.startswith('---'):
            code_line = line[1:]
            is_code, in_multi_line_comment = is_code_line(code_line, in_multi_line_comment)
            if is_code:
                deleted += 1
        else:
            # 其他行（例如上下文行），不处理
            # 但需要更新多行注释状态
            _, in_multi_line_comment = is_code_line(line, in_multi_line_comment)

    return added, deleted


def extract_size(args):
    repo_path = args[0]
    current_commit = args[1]
    parent_commit = args[2]
    file_methods = args[3] if len(args) > 3 else None

    # 获取 git diff 输出（使用 cwd 参数指定工作目录）
    diff_text = get_git_diff(parent_commit, current_commit, cwd=repo_path)

    # 解析 diff 并统计有效的增加和删除行数
    added, deleted = parse_diff(diff_text)

    print(f"增加的有效行数: {added}")
    print(f"删除的有效行数: {deleted}")
    return [added, deleted]  # 返回平均方法大小，方法数


def extract_SOL(args):
    repo_path = args[0]
    current_commit = args[1]
    class_methods = args[2]

    runtime_dir = os.getcwd()  # 获取当前路径
    os.chdir(repo_path)  # 切换到目标路径
    checkout_cmd = "git checkout -f %s" % current_commit  # 强制转换到当前提交
    subprocess.getoutput(checkout_cmd)

    code_lines = 0
    files_path = set()
    for class_method in class_methods:
        class_path = class_method.get('new_file_path') or class_method.get('change_file_path', '')
        if class_path:
            files_path.add(class_path)

    for class_path in files_path:
        # print(class_path )
        code_line_cmd = 'perf /root/cloc-master/cloc %s | grep ^Java' % class_path
        code_line_result = subprocess.getoutput(code_line_cmd)  # 计算给定目录或文件路径中用 Java 语言编写的代码行数。
        # print('code_line_result',code_line_result,code_line_cmd)
        try:
            code_lines += int(code_line_result.split(' ')[-1])
        except ValueError as e:
            code_lines += 0
    number_methods = len(class_methods) if class_methods else 1
    # print(number_methods)
    os.chdir(runtime_dir)  # 恢复原路径
    # print(code_lines/number_methods)
    # print(number_methods)
    return [code_lines / number_methods, number_methods]  # 返回平均方法大小，方法数
