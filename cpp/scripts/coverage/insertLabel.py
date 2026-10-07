import os
import sys
import json
import tree_sitter_c
import tree_sitter_cpp
from tree_sitter import Language, Parser
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[3]))

from cpp.scripts.Constant import mysql_repo, data_dir

def depth_first_traversal(node, str_type):
    if node.type == str_type:
        return node
    for child in node.children:
        result = depth_first_traversal(child, str_type)
        if result is not None:
            return result
    return None

def is_valid_compound_block(compound_node, source_bytes):
    """合法 compound_statement：必须以 { 开头，且不是空函数体 {}"""
    if compound_node is None:
        return False
    start = compound_node.start_byte
    end = compound_node.end_byte
    text = source_bytes[start:end].decode(errors='ignore').strip()
    return text.startswith('{') and len(text) > 2  # 忽略空体 {}

def safe_insert_instrumentation(modified_code, insert_pos, offset, instrumentation_code):
    """在 { 后插入 instrumentation_code，跳过空函数体"""
    pos = insert_pos + offset

    # 向后找第一个 {
    while pos < len(modified_code) and modified_code[pos] != '{':
        pos += 1
    if pos >= len(modified_code) or modified_code[pos] != '{':
        return modified_code, offset  # 未找到合法位置

    # 检查是否空函数体（直接遇到 }）
    closing_pos = pos + 1
    while closing_pos < len(modified_code) and modified_code[closing_pos] != '}':
        if not modified_code[closing_pos].isspace():
            break
        closing_pos += 1
    if closing_pos < len(modified_code) and modified_code[closing_pos] == '}':
        return modified_code, offset  # 空函数体，跳过插桩

    # 插入 instrumentation_code
    pos += 1  # 插到 { 后
    modified_code = (
        modified_code[:pos] +
        '\n' + instrumentation_code +
        modified_code[pos:]
    )
    offset += len(instrumentation_code) + 1
    return modified_code, offset

def extractCFunctions(srcfile=None):
    C_LANGUAGE = Language(tree_sitter_c.language())
    parser = Parser(C_LANGUAGE)
    with open(srcfile, 'r', encoding='utf-8', errors='ignore') as f:
        source_code = f.read()
    source_code_bytes = source_code.encode('utf-8')
    tree = parser.parse(source_code_bytes)

    c_function_information = []
    modified_code = source_code
    offset = 0

    if '#include <stdio.h>' not in source_code:
        modified_code = '#include <stdio.h>\n' + modified_code
        offset += len('#include <stdio.h>\n')

    for node in tree.root_node.children:
        if node.type == 'function_definition':
            # 查找 declarator（函数名）
            declarator_node = None
            for child in node.children:
                if child.type == 'declarator':
                    declarator_node = child
                    break
            if declarator_node is None:
                continue

            function_name_node = depth_first_traversal(declarator_node, 'identifier')
            if function_name_node is None:
                continue

            function_name = source_code_bytes[
                function_name_node.start_byte:function_name_node.end_byte
            ].decode().strip()

            start_position = node.start_point
            end_position = node.end_point
            c_function_information.append({
                'function_name': function_name,
                'file_path': srcfile.replace(mysql_repo + '/', ""),
                'start_line': str(start_position[0] + 1),
                'end_line': str(end_position[0] + 1)
            })

            compound_node = depth_first_traversal(node, 'compound_statement')
            if is_valid_compound_block(compound_node, source_code_bytes):
                instrumentation_code = f'    fprintf(stderr, "FUNC:%s\\n", "{function_name}");\n'
                insert_pos = compound_node.start_byte
                modified_code, offset = safe_insert_instrumentation(modified_code, insert_pos, offset, instrumentation_code)

    with open(srcfile, 'w', encoding='utf-8') as f:
        f.write(modified_code)

    return c_function_information

def extractCPPFunctions(srcfile=None):
    CPP_LANGUAGE = Language(tree_sitter_cpp.language())
    parser = Parser(CPP_LANGUAGE)
    with open(srcfile, 'r', encoding='utf-8', errors='ignore') as f:
        source_code = f.read()
    source_code_bytes = source_code.encode('utf-8')
    tree = parser.parse(source_code_bytes)

    cpp_function_information = []
    modified_code = source_code
    offset = 0

    if '#include <stdio.h>' not in source_code:
        modified_code = '#include <stdio.h>\n' + modified_code
        offset += len('#include <stdio.h>\n')

    for node in tree.root_node.children:
        if node.type == 'function_definition':
            declarator_node = None
            for child in node.children:
                if child.type == 'function_declarator':
                    declarator_node = child
                    break
            if declarator_node is None:
                continue

            function_name_node = depth_first_traversal(declarator_node, 'identifier')
            if function_name_node is None:
                continue

            function_name = source_code_bytes[
                function_name_node.start_byte:function_name_node.end_byte
            ].decode().strip()

            start_position = node.start_point
            end_position = node.end_point
            cpp_function_information.append({
                'function_name': function_name,
                'file_path': srcfile.replace(mysql_repo + '/', ""),
                'start_line': str(start_position[0] + 1),
                'end_line': str(end_position[0] + 1)
            })

            compound_node = depth_first_traversal(node, 'compound_statement')
            if is_valid_compound_block(compound_node, source_code_bytes):
                instrumentation_code = f'    fprintf(stderr, "FUNC:%s\\n", "{function_name}");\n'
                insert_pos = compound_node.start_byte
                modified_code, offset = safe_insert_instrumentation(modified_code, insert_pos, offset, instrumentation_code)

    with open(srcfile, 'w', encoding='utf-8') as f:
        f.write(modified_code)

    return cpp_function_information

def generate_functions_files(item_dir=None, functions_store_file=None):
    function_information = []
    os.chdir(item_dir)
    for root, dirs, files in os.walk(item_dir):
        for file in files:
            file_path = os.path.join(root, file)
            if file.endswith('.c'):
                function_information.extend(extractCFunctions(file_path))
            elif file.endswith(('.cc', '.cpp')):
                function_information.extend(extractCPPFunctions(file_path))

    if functions_store_file:
        with open(os.path.join(data_dir, functions_store_file), 'w', encoding='utf-8') as f:
            json.dump(function_information, f, indent=2)

if __name__ == "__main__":
    generate_functions_files(item_dir='/mysql-server', functions_store_file='mysql_functions.json')

