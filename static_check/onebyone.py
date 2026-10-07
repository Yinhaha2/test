import os
from pathlib import Path
import re
import logging
import sys
from tree_sitter import Language, Parser
from tqdm import tqdm
import json
from collections import defaultdict, deque
import argparse

from src.python.metric.Constant import PREDICT_TARGET_REPOS_DIR, PROJECT_ROOT_PATH, STATIC_CHECK_DIR


logging.basicConfig(level=logging.ERROR, format='%(levelname)s: %(message)s')
# print(tree_sitter.version)
# 配置
JAVA_LANGUAGE_SO = os.path.join(
    PROJECT_ROOT_PATH, 'static_check', 'tree_sitter', 'my-languages.so'
)

# 定义目标方法前缀
# 此处我们仍然是 ['get', 'select', 'query'] ，但会在判断时排除方法名恰好为'get'
TARGET_PREFIXES = ['select', 'query', 'insert', 'update', 'delete', 'del']

# 加载 Java 语言
try:
    JAVA_LANGUAGE = Language(JAVA_LANGUAGE_SO, 'java')
except Exception as e:
    print(f"错误: 无法加载 Java 语言库。确保路径正确并已编译。错误信息: {e}")
    exit(1)

# 初始化 parser
parser = Parser()
parser.set_language(JAVA_LANGUAGE)


def get_node_text(node, source_code):
    return source_code[node.start_byte:node.end_byte].decode('utf-8')


def parse_package(tree, source_code):
    """
    解析Java文件的包名。
    """
    root_node = tree.root_node
    for child in root_node.children:
        if child.type == 'package_declaration':
            package_text = get_node_text(child, source_code)
            package_name = package_text[len('package '):].rstrip(';').strip()
            return package_name
    return ''


def parse_imports(tree, source_code, global_class_map, package_to_classes):
    """
    解析Java文件的import语句，并构建本文件可用的简单类名到全限定类名的映射。
    """
    imports = {}
    root_node = tree.root_node
    for child in root_node.children:
        if child.type == 'import_declaration':
            import_text = get_node_text(child, source_code).strip()
            static_import = False
            if import_text.startswith('import static '):
                static_import = True
                import_text = import_text.replace('import static ', '', 1)
            else:
                import_text = import_text.replace('import ', '', 1)
            import_text = import_text.rstrip(';').strip()

            if import_text.endswith('.*'):
                package_name = import_text[:-2]
                if package_name in package_to_classes:
                    for cls_name in package_to_classes[package_name]:
                        q_name = f"{package_name}.{cls_name}"
                        imports[cls_name] = q_name
                else:
                    logging.debug(f"通配符导入无法解析的包: {package_name}")
                continue

            # 普通导入
            simple_name = import_text.split('.')[-1]
            imports[simple_name] = import_text
    return imports


def parse_variable_declarations(method_node, source_code):
    """
    解析方法内的局部变量类型声明。
    """
    variables = {}
    stack = [method_node]
    while stack:
        node = stack.pop()
        if node.type == 'local_variable_declaration':
            # local_variable_declaration -> type + variable_declarators
            type_node = node.child_by_field_name('type')
            if type_node is None:
                continue
            type_name = get_node_text(type_node, source_code).strip()
            # 简化泛型类型
            if '<' in type_name:
                type_name = type_name.split('<', 1)[0]

            declarators_node = node.child_by_field_name('declarators')
            if declarators_node is None:
                continue
            for declarator in declarators_node.children:
                if declarator.type == 'variable_declarator':
                    var_name_node = declarator.child_by_field_name('name')
                    if var_name_node is None:
                        continue
                    var_name = get_node_text(var_name_node, source_code)
                    variables[var_name] = type_name
        # 深度优先搜索所有子节点
        for child in node.children:
            stack.append(child)
    return variables


def resolve_callee_class(scope_name, variables, imports_map, global_class_map, package_name, current_class_name):
    """
    根据作用域名称和变量类型等信息解析被调用的方法所属类的全限定名。
    """
    builtin_map = {
        'String': 'java.lang.String',
        'System': 'java.lang.System',
        'Integer': 'java.lang.Integer',
        'Long': 'java.lang.Long',
        'List': 'java.util.List',
        'Map': 'java.util.Map',
        'Set': 'java.util.Set',
        'HashMap': 'java.util.HashMap',
        'ArrayList': 'java.util.ArrayList',
    }

    if scope_name is None:
        # 无作用对象，默认为当前类
        return current_class_name

    # 如果是局部变量
    if scope_name in variables:
        callee_class = variables[scope_name]
        if callee_class in imports_map:
            return imports_map[callee_class]
        if callee_class in global_class_map:
            return global_class_map[callee_class]
        if callee_class in builtin_map:
            return builtin_map[callee_class]
        # 假设在当前包下
        return f"{package_name}.{callee_class}"

    # 如果作用对象在imports中
    if scope_name in imports_map:
        return imports_map[scope_name]

    # 首字母大写，可能是类名
    if re.match(r'^[A-Z]', scope_name):
        if scope_name in global_class_map:
            return global_class_map[scope_name]
        if scope_name in builtin_map:
            return builtin_map[scope_name]
        return f"{package_name}.{scope_name}"

    # 默认当前类
    return current_class_name


def get_all_descendants(node):
    descendants = []
    stack = list(node.children)
    while stack:
        n = stack.pop()
        descendants.append(n)
        stack.extend(n.children)
    return descendants


def process_class(class_node, source_code, current_package, imports_map, global_class_map, method_calls):
    if class_node.type not in ['class_declaration', 'interface_declaration']:
        return

    class_name_node = class_node.child_by_field_name('name')
    if class_name_node is None:
        return
    class_name = get_node_text(class_name_node, source_code)

    if current_package:
        qualified_class_name = f"{current_package}.{class_name}"
    else:
        qualified_class_name = class_name

    # 找到 class_body 节点
    class_body_node = None
    for child in class_node.children:
        if child.type == 'class_body':
            class_body_node = child
            break

    if class_body_node is None:
        return

    for decl_child in class_body_node.children:
        if decl_child.type == 'method_declaration':
            method_name_node = decl_child.child_by_field_name('name')
            if method_name_node is None:
                continue
            method_name = get_node_text(method_name_node, source_code)

            # 解析方法内的局部变量声明
            variables = parse_variable_declarations(decl_child, source_code)

            # 收集方法调用
            for descendant in get_all_descendants(decl_child):
                if descendant.type == 'method_invocation':
                    method_call_name_node = descendant.child_by_field_name('name')
                    if method_call_name_node is None:
                        continue
                    method_call_name = get_node_text(method_call_name_node, source_code)

                    scope_node = descendant.child_by_field_name('scope')
                    scope_name = get_node_text(scope_node, source_code) if scope_node else None

                    callee_class = resolve_callee_class(
                        scope_name, variables, imports_map, global_class_map, current_package, qualified_class_name
                    )

                    method_calls.append({
                        'caller_class': qualified_class_name,
                        'caller_method': method_name,
                        'callee_class': callee_class,
                        'callee_method': method_call_name
                    })

        elif decl_child.type in ['class_declaration', 'interface_declaration']:
            # 递归处理内部类或接口
            process_class(decl_child, source_code, current_package, imports_map, global_class_map, method_calls)


def traverse(tree, source_code, imports, package_name, global_class_map):
    method_calls = []
    root_node = tree.root_node

    for class_node in root_node.children:
        if class_node.type in ['class_declaration', 'interface_declaration']:
            process_class(class_node, source_code, package_name, imports, global_class_map, method_calls)

    return method_calls


def traverse_directory(directory_path):
    java_files = []
    for root, dirs, files in os.walk(directory_path):
        for file in files:
            if file.endswith('.java'):
                java_files.append(os.path.join(root, file))
    return java_files


def build_global_class_map(project_root_path):
    class_map = {}
    package_to_classes = defaultdict(set)
    java_files = traverse_directory(project_root_path)

    for java_file in java_files:
        try:
            with open(java_file, 'rb') as f:
                source_code = f.read()
            tree = parser.parse(source_code)
            package_name = parse_package(tree, source_code)
            root_node = tree.root_node
            for class_node in root_node.children:
                if class_node.type in ['class_declaration', 'interface_declaration']:
                    class_name_node = class_node.child_by_field_name('name')
                    if class_name_node is None:
                        continue
                    class_name = get_node_text(class_name_node, source_code)
                    if package_name:
                        qualified_class_name = f"{package_name}.{class_name}"
                    else:
                        qualified_class_name = class_name
                    class_map[class_name] = qualified_class_name
                    package_to_classes[package_name].add(class_name)
        except Exception as e:
            logging.error(f"解析文件 {java_file} 时构建类映射失败: {e}")

    return class_map, package_to_classes


def is_loop(node):
    return node.type in ('for_statement', 'enhanced_for_statement', 'while_statement', 'do_statement')


def find_all_method_calls_in_nested_loops(tree, source_code):
    """
    遍历语法树，收集所有出现在双重及以上嵌套循环中的方法调用。
    """
    root = tree.root_node
    results = []

    def traverse(node, loop_depth=0):
        nonlocal results
        if is_loop(node):
            loop_depth += 1
            for child in node.children:
                traverse(child, loop_depth)
            loop_depth -= 1
        else:
            if loop_depth >= 2 and node.type == 'method_invocation':
                line = node.start_point[0] + 1
                column = node.start_point[1] + 1
                method_name_node = node.child_by_field_name('name')
                method_name = get_node_text(method_name_node, source_code) if method_name_node else 'unknown'
                results.append((line, column, method_name))
            for child in node.children:
                traverse(child, loop_depth)

    traverse(root)
    return results


def find_all_nested_loops(java_files):
    nested_loops_calls = []
    for java_file in tqdm(java_files, desc="分析双重循环中的方法调用", unit="file"):
        try:
            with open(java_file, 'rb') as f:
                source_code = f.read()
            tree = parser.parse(source_code)
            all_calls = find_all_method_calls_in_nested_loops(tree, source_code)
            if all_calls:
                for line, column, method in all_calls:
                    nested_loops_calls.append({
                        'file': java_file,
                        'line': line,
                        'column': column,
                        'method': method
                    })
        except Exception as e:
            logging.error(f"解析文件 {java_file} 时出错: {e}")

    return nested_loops_calls


def build_call_graph(method_calls):
    call_graph = defaultdict(set)
    for call in method_calls:
        caller = f"{call['caller_class']}.{call['caller_method']}"
        callee = f"{call['callee_class']}.{call['callee_method']}"
        call_graph[caller].add(callee)
    return call_graph


def is_target_method(qualified_method_name, method_prefixes=TARGET_PREFIXES):
    """
    判断方法名中是否包含任意一个目标前缀（不区分大小写），且方法名不为精确的 'get'。
    """
    method_name = qualified_method_name.split('.')[-1]
    method_name_lower = method_name.lower()
    # 不区分大小写地检查前缀，并确保不为精确的 'get'
    return (method_name_lower != 'get') and any(prefix.lower() in method_name_lower for prefix in method_prefixes)


def find_reachable_target_methods(call_graph, start_method, max_depth=5):
    """
    从 start_method 开始，最多搜索 max_depth 层，查找是否能到达以目标前缀开头（且不为'get'）的方法。
    """
    visited = set()
    queue = deque([(start_method, 0)])

    while queue:
        current_method, depth = queue.popleft()
        if depth > max_depth:
            continue
        if current_method in visited:
            continue
        visited.add(current_method)

        if is_target_method(current_method):
            return True

        for callee in call_graph.get(current_method, []):
            if callee not in visited:
                queue.append((callee, depth + 1))

    return False


def main(project_dir, output_report, language_so=JAVA_LANGUAGE_SO, target_prefixes=TARGET_PREFIXES):
    # 检查项目目录是否存在
    if not os.path.isdir(project_dir):
        print(f"错误: 项目目录不存在: {project_dir}")
        return

    # 构建全局类映射
    print("构建全局类名映射...")
    global_class_map, package_to_classes = build_global_class_map(project_dir)

    # 遍历所有 Java 文件
    java_files = traverse_directory(project_dir)
    if not java_files:
        print(f"在目录 {project_dir} 中未找到任何 Java 文件。")
        return

    print(f"在目录 {project_dir} 中找到 {len(java_files)} 个 Java 文件。开始分析方法调用关系...")

    all_method_calls = []
    for java_file in tqdm(java_files, desc="构建方法调用图", unit="file"):
        try:
            with open(java_file, 'rb') as f:
                source_code = f.read()
            tree = parser.parse(source_code)
            package_name = parse_package(tree, source_code)
            imports = parse_imports(tree, source_code, global_class_map, package_to_classes)
            method_calls = traverse(tree, source_code, imports, package_name, global_class_map)
            all_method_calls.extend(method_calls)
        except Exception as e:
            logging.error(f"解析文件 {java_file} 时出错: {e}")

    # 构建调用图
    print("构建调用图...")
    call_graph = build_call_graph(all_method_calls)

    # 检测双重循环中的所有方法调用
    print("检测双重循环中的所有方法调用...")
    nested_loops_calls = find_all_nested_loops(java_files)

    report = {
        'direct_target_calls_in_nested_loops': [],
        'indirect_target_calls_in_nested_loops': []
    }

    # 分析每个方法调用，判断是直接还是间接调用目标方法
    print("分析双重循环中的方法调用是否间接调用目标方法...")
    for call in tqdm(nested_loops_calls, desc="分析方法调用", unit="call"):
        method_name = call['method']
        # 根据文件名试图找到类全名
        class_name = os.path.splitext(os.path.basename(call['file']))[0]
        qualified_class = global_class_map.get(class_name, None)
        if qualified_class is None:
            # 无法找到类的全限定名，跳过此调用
            continue
        qualified_method = f"{qualified_class}.{method_name}"

        if is_target_method(qualified_method, target_prefixes):
            # 直接调用目标方法
            report['direct_target_calls_in_nested_loops'].append(call)
        else:
            # 间接调用，搜索5层调用链
            if find_reachable_target_methods(call_graph, qualified_method, max_depth=5):
                report['indirect_target_calls_in_nested_loops'].append(call)

    # 输出报告
    print("\n分析完成。生成报告...")

    # 打印报告摘要
    print(
        f"\n在双重循环中直接发现 {', '.join(target_prefixes)} 且不是'get'的函数调用: {len(report['direct_target_calls_in_nested_loops'])} 个")
    print(
        f"在双重循环中间接通过调用链发现 {', '.join(target_prefixes)} 且不是'get'的函数调用: {len(report['indirect_target_calls_in_nested_loops'])} 个")

    # 保存报告
    try:
        with open(output_report, 'w', encoding='utf-8') as f:
            json.dump(report, f, ensure_ascii=False, indent=4)
        print(f"结果已保存到 {output_report}")
    except Exception as e:
        print(f"错误: 无法保存报告到 {output_report}。错误信息: {e}")


def get_subfolder_paths(target_folder):
    """
    获取目标文件夹下的所有子文件夹的完整路径

    参数:
        target_folder (str): 目标文件夹路径

    返回:
        list: 包含所有子文件夹完整路径的列表
    """
    subfolder_paths = []

    # 使用Path对象处理路径
    target_path = Path(target_folder)

    # 检查目标路径是否存在且是目录
    if not target_path.exists():
        raise FileNotFoundError(f"目标文件夹不存在: {target_folder}")
    if not target_path.is_dir():
        raise NotADirectoryError(f"目标路径不是目录: {target_folder}")

    # 遍历目录下的所有项目
    for item in target_path.iterdir():
        if item.is_dir():
            subfolder_paths.append(str(item.absolute()))

    return subfolder_paths

def main_multi_repo(parent_dir, output_dir, language_so, target_prefixes):
    project_ls = get_subfolder_paths(parent_dir)
    if len(project_ls) == 0:
        print("目标文件夹下没有放置任何 Git 仓库")
        return

    for project_path in project_ls:
        repo_name = Path(project_path).name
        output_report_path = os.path.join(output_dir, f"{repo_name}_res.json")
        print(f"\n分析仓库：{repo_name}")
        main(project_path, output_report_path, language_so, target_prefixes)

if __name__ == "__main__":
    target_predict_repo_folder = PREDICT_TARGET_REPOS_DIR
    default_output_dir = STATIC_CHECK_DIR

    arg_parser = argparse.ArgumentParser(description='分析Java项目中的方法调用，查找双重循环中的目标方法调用')
    arg_parser.add_argument('--project-dir', default=target_predict_repo_folder,
                        help='要分析的Java项目路径（单个项目）')
    arg_parser.add_argument('--output-report', default=None,
                        help='分析报告输出路径（单个项目）')
    arg_parser.add_argument('--language-so', default=JAVA_LANGUAGE_SO,
                        help='tree-sitter语言库路径')
    arg_parser.add_argument('--target-prefixes', nargs='+', default=TARGET_PREFIXES,
                        help='目标方法前缀列表，例如：select query insert')

    args = arg_parser.parse_args()

    if args.project_dir == target_predict_repo_folder:
        # 自动批量模式
        main_multi_repo(args.project_dir, default_output_dir, args.language_so, args.target_prefixes)
    else:
        # 单项目模式
        if args.output_report is None:
            repo_name = Path(args.project_dir).name
            args.output_report = f"{default_output_dir}{repo_name}_res.json"

        print(args)
        main(args.project_dir, args.output_report, args.language_so, args.target_prefixes)