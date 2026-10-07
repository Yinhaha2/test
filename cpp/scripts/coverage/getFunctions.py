import os
import sys
import json
import tree_sitter_c
import tree_sitter_cpp
from tree_sitter import Language, Parser
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[3]))

from cpp.scripts.Constant import mysql_repo, data_dir


def depth_first_traversal(Node, str):
    # 先处理当前节点
    if (Node.type == str):
        return Node

    # 递归遍历子节点
    for child in Node.children:
        result = depth_first_traversal(child, str)
        if result is not None:
            return result
        if result is not None:
            break
        depth_first_traversal(child, str)

    return None


def extractCFunctions(srcfile=None):
    # 加载 C 语言的语法（使用新的tree-sitter API）
    C_LANGUAGE = Language(tree_sitter_c.language())
    # 创建 C 语言的语法分析器
    parser = Parser(C_LANGUAGE)
    # 读取 C 语言源代码
    with open(srcfile, 'r', encoding='utf-8', errors='ignore') as f:
        source_code = f.read().encode('utf-8')
    # with open(srcfile, 'r') as f:
    # source_code = f.read().encode()
    # 解析源代码并生成语法树
    tree = parser.parse(source_code)
    # 遍历语法树查找函数节点
    c_function_information = []
    for node in tree.root_node.children:
        if node.type == 'function_definition':
            if node.children[0].type == 'storage_class_specifier':
                function_name_node = node.children[2]
            else:
                function_name_node = node.children[1]
            start_position = node.start_point
            end_position = node.end_point
            function_name = \
            source_code[function_name_node.start_byte: function_name_node.end_byte].decode().split('(')[0].split(' ')[
                -1].split('\n')[-1].replace('*', ' ')
            c_function_information.append({
                'function_name': function_name,
                'file_path': srcfile.replace(mysql_repo + '/', ""),
                'start_line': start_position[0] + 1,
                'end_line': end_position[0] + 1,
            })
    return c_function_information


def extractCPPFunctions(srcfile=None):
    # 加载 CPP 语言的语法（使用新的tree-sitter API）
    CPP_LANGUAGE = Language(tree_sitter_cpp.language())
    # 创建 CPP 语言的语法分析器
    parser = Parser(CPP_LANGUAGE)
    # 读取 CPP 语言源代码
    with open(srcfile, 'r', encoding='utf-8', errors='ignore') as f:
        source_code = f.read().encode('utf-8')
    # with open(srcfile, 'r') as f:
    # source_code = f.read().encode()
    # 解析源代码并生成语法树
    tree = parser.parse(source_code)
    # 遍历语法树查找函数节点
    cpp_function_information = []
    for node in tree.root_node.children:
        if node.type == 'function_definition':
            function_name_node = node
            start_position = node.start_point
            end_position = node.end_point
            function_name = \
            source_code[function_name_node.start_byte: function_name_node.end_byte].decode().split('(')[0].split(' ')[
                -1].split('::')[-1].split('\n')[-1].replace('*', ' ')
            cpp_function_information.append({
                'function_name': function_name,
                'file_path': srcfile.replace(mysql_repo + '/', ""),
                'start_line': start_position[0] + 1,
                'end_line': end_position[0] + 1,
            })
    return cpp_function_information


def generate_functions_files(item_dir=None, functions_store_file=None):
    function_information = []
    # 切换到指定目录
    os.chdir(item_dir)
    # 遍历目录下的所有子目录
    for root, dirs, files in os.walk(item_dir):
        # 遍历子目录中的文件
        for file in files:
            # 检查文件扩展名是否为.c,.cc和.cpp
            if file.endswith('.c'):
                # 构建文件的完整路径
                file_path = os.path.join(root, file)
                function_information.extend(extractCFunctions(file_path))
            if file.endswith('.cc') or file.endswith('.cpp'):
                # 构建文件的完整路径
                file_path = os.path.join(root, file)
                function_information.extend(extractCPPFunctions(file_path))

    # Save  information to file
    if functions_store_file:
        with open(os.path.join(data_dir, functions_store_file), 'w') as f:
            json.dump(function_information, f)


generate_functions_files(item_dir='/mysql-server',
                         functions_store_file='mysql_functions.json')
