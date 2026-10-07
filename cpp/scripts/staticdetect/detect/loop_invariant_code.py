import os
import json
import re

# 支持的循环类型
LOOP_TYPES = {'for_statement', 'while_statement', 'do_statement'}

# 最小循环嵌套深度配置（可通过环境变量或参数配置）
# 1 = 检测所有循环（单层及以上）
# 2 = 只检测双重循环及以上
# 3 = 只检测三重循环及以上
MIN_LOOP_DEPTH = int(os.environ.get('MIN_LOOP_DEPTH', '2'))  # 默认检测双重循环及以上

# 目标检测的数据库相关函数（可根据需要扩展）
TARGET_FUNCS = {
    # SQLite
    'sqlite3_exec', 'sqlite3_prepare', 'sqlite3_step', 'sqlite3_finalize',
    'sqlite3_query', 'sqlite3_get_table', 'sqlite3_reset',
    # PostgreSQL
    'PQexec', 'PQprepare', 'PQexecPrepared', 'PQgetResult', 'PQfetch',
    'PQclear', 'PQfinish', 'PQquery',
    # ODBC
    'SQLExecDirect', 'SQLPrepare', 'SQLExecute', 'SQLFetch', 'SQLCloseCursor',
    'SQLFreeStmt', 'SQLDisconnect', 'SQLFreeHandle',
    # 通用数据库操作
    'query', 'execute', 'fetch', 'close', 'prepare', 'bind', 'step',
    'SQLhandle', 'db_query', 'db_execute', 'db_fetch', 'db_close',
}
TARGET_FUNC_PREFIXES = ['db_', 'sql_', 'query_', 'execute_', 'fetch_']

# 提取节点中所有变量名（identifier）
def extract_identifiers(node, code_lines):
    vars = set()
    if node['type'] == 'identifier':
        sp, ep = node['start_point'], node['end_point']
        if sp[0] == ep[0]:
            name = code_lines[sp[0]][sp[1]:ep[1]]
        else:
            name = ''.join([code_lines[sp[0]][sp[1]:]] + [code_lines[i] for i in range(sp[0]+1, ep[0])] + [code_lines[ep[0]][:ep[1]]])
        vars.add(name.strip())
    for child in node.get('children', []):
        vars.update(extract_identifiers(child, code_lines))
    return vars

# 提取循环相关变量（for/while/do头部涉及的变量）
def get_loop_related_vars(loop_node, code_lines):
    vars = set()
    if loop_node['type'] == 'for_statement':
        for child in loop_node.get('children', []):
            if child['type'] in ['condition', 'initializer', 'update']:
                vars.update(extract_identifiers(child, code_lines))
    elif loop_node['type'] in ['while_statement', 'do_statement']:
        for child in loop_node.get('children', []):
            if child['type'] == 'condition':
                vars.update(extract_identifiers(child, code_lines))
    return vars

# 获取节点代码片段
def get_node_code(node, code_lines):
    sp, ep = node['start_point'], node['end_point']
    if sp[0] == ep[0]:
        return code_lines[sp[0]][sp[1]:ep[1]]
    else:
        lines = [code_lines[sp[0]][sp[1]:]]
        for i in range(sp[0]+1, ep[0]):
            lines.append(code_lines[i])
        lines.append(code_lines[ep[0]][:ep[1]])
        return '\n'.join(lines)

# 判断函数名是否为目标函数
def is_target_func(func_name):
    if func_name in TARGET_FUNCS:
        return True
    for prefix in TARGET_FUNC_PREFIXES:
        if func_name.startswith(prefix) and len(func_name) > len(prefix):
            return True
    return False

# 检查声明是否包含const关键字
def is_const_declaration(decl_node, code_lines):
    """
    检查声明节点是否包含const关键字
    """
    def find_const_in_node(node):
        if node.get('type') == 'type_qualifier' and get_node_code(node, code_lines).strip() == 'const':
            return True
        if node.get('type') == 'storage_class_specifier' and get_node_code(node, code_lines).strip() == 'const':
            return True
        for child in node.get('children', []):
            if find_const_in_node(child):
                return True
        return False
    
    decl_code = get_node_code(decl_node, code_lines).strip()
    if find_const_in_node(decl_node):
        return True
    const_patterns = [
        r'\bconst\s+', r'\s+const\s+', r'\s+const$', r'^const$'
    ]
    for pattern in const_patterns:
        if re.search(pattern, decl_code):
            return True
    return False

# 检查声明是否为静态变量
def is_static_declaration(decl_node, code_lines):
    """
    检查声明节点是否包含static关键字
    """
    def find_static_in_node(node):
        if node.get('type') == 'storage_class_specifier' and get_node_code(node, code_lines).strip() == 'static':
            return True
        for child in node.get('children', []):
            if find_static_in_node(child):
                return True
        return False
    
    if find_static_in_node(decl_node):
        return True
    decl_code = get_node_code(decl_node, code_lines).strip()
    return re.search(r'\bstatic\s+', decl_code) is not None

# 递归分析表达式是否依赖特定变量集合
def expression_depends_on_vars(node, code_lines, var_set):
    """
    检查表达式是否依赖于指定的变量集合，包括解引用和成员访问
    """
    if node['type'] == 'identifier':
        sp, ep = node['start_point'], node['end_point']
        if sp[0] == ep[0]:
            name = code_lines[sp[0]][sp[1]:ep[1]]
        else:
            name = ''.join([code_lines[sp[0]][sp[1]:]] + [code_lines[i] for i in range(sp[0]+1, ep[0])] + [code_lines[ep[0]][:ep[1]]])
        return name.strip() in var_set
    
    # 处理指针解引用或成员访问
    if node['type'] in ['pointer_expression', 'member_access_expression', 'pointer_member_expression']:
        for child in node.get('children', []):
            if child['type'] == 'identifier':
                sp, ep = child['start_point'], child['end_point']
                if sp[0] == ep[0]:
                    name = code_lines[sp[0]][sp[1]:ep[1]]
                else:
                    name = ''.join([code_lines[sp[0]][sp[1]:]] + [code_lines[i] for i in range(sp[0]+1, ep[0])] + [code_lines[ep[0]][:ep[1]]])
                if name.strip() in var_set:
                    return True
            if expression_depends_on_vars(child, code_lines, var_set):
                return True
    
    # 递归检查所有子节点
    for child in node.get('children', []):
        if expression_depends_on_vars(child, code_lines, var_set):
            return True
    return False

# 从声明语句中提取被声明的变量名
def get_declared_var_name(decl_node, code_lines):
    """
    从声明节点中提取被声明的变量名
    """
    for child in decl_node.get('children', []):
        if child['type'] == 'init_declarator':
            for grandchild in child.get('children', []):
                if grandchild['type'] == 'identifier':
                    return get_node_code(grandchild, code_lines).strip()
    return None

# 获取声明语句的初始化表达式
def get_init_expression(decl_node):
    """
    获取声明语句的初始化表达式节点
    """
    for child in decl_node.get('children', []):
        if child['type'] == 'init_declarator':
            children = child.get('children', [])
            if len(children) >= 3:  # identifier = expression
                return children[2]
    return None

# 获取赋值语句的右侧表达式
def get_assignment_right_expr(assign_node):
    """
    获取赋值语句的右侧表达式节点
    """
    children = assign_node.get('children', [])
    if len(children) >= 3:  # left = right
        return children[2]
    return None

# 检查语句是否依赖于循环变量或循环内变量
def statement_depends_on_loop_vars(stmt, code_lines, loop_related_vars, loop_local_vars):
    """
    检查整个语句是否依赖于循环变量或循环内声明的变量
    """
    all_dependent_vars = loop_related_vars | loop_local_vars
    
    if stmt['type'] == 'declaration':
        init_expr = get_init_expression(stmt)
        if init_expr:
            return expression_depends_on_vars(init_expr, code_lines, all_dependent_vars)
    elif stmt['type'] == 'assignment_expression':
        right_expr = get_assignment_right_expr(stmt)
        if right_expr:
            return expression_depends_on_vars(right_expr, code_lines, all_dependent_vars)
    elif stmt['type'] == 'call_expression':
        for child in stmt.get('children', []):
            if child['type'] == 'argument_list':
                for arg in child.get('children', []):
                    if expression_depends_on_vars(arg, code_lines, all_dependent_vars):
                        return True
    else:
        return expression_depends_on_vars(stmt, code_lines, all_dependent_vars)
    
    return False

# 主检测函数
def find_loop_invariant_code(node, code_lines, file_path, results, loop_related_vars=None, loop_depth=0, reported_locations=None):
    if reported_locations is None:
        reported_locations = set()
        
    if node['type'] in LOOP_TYPES:
        loop_vars = get_loop_related_vars(node, code_lines)
        for child in node.get('children', []):
            if child['type'] == 'compound_statement':
                analyze_loop_body(child, code_lines, file_path, results, set(loop_vars), set(), loop_depth+1, reported_locations)
            else:
                find_loop_invariant_code(child, code_lines, file_path, results, set(loop_vars), loop_depth+1, reported_locations)
    else:
        for child in node.get('children', []):
            find_loop_invariant_code(child, code_lines, file_path, results, loop_related_vars, loop_depth, reported_locations)

# 分析循环体内的声明/赋值/调用操作
def analyze_loop_body(body_node, code_lines, file_path, results, loop_related_vars, loop_local_vars, loop_depth, reported_locations):
    """
    分析循环体，维护循环内声明和修改的变量集合
    """
    modified_vars = set()
    
    for stmt in body_node.get('children', []):
        stmt_location = (file_path, stmt['start_point'][0], stmt['start_point'][1])
        
        if stmt_location in reported_locations:
            continue
            
        if stmt['type'] in {'declaration', 'assignment_expression', 'call_expression'}:
            depends_on_loop = statement_depends_on_loop_vars(stmt, code_lines, loop_related_vars, loop_local_vars)
            
            if stmt['type'] == 'assignment_expression':
                left = stmt['children'][0] if stmt.get('children') else None
                if left and left['type'] == 'identifier':
                    name = get_node_code(left, code_lines).strip()
                    modified_vars.add(name)
            
            if depends_on_loop:
                if stmt['type'] == 'declaration':
                    var_name = get_declared_var_name(stmt, code_lines)
                    if var_name:
                        loop_local_vars.add(var_name)
                elif stmt['type'] == 'assignment_expression':
                    if left and left['type'] == 'identifier':
                        name = get_node_code(left, code_lines).strip()
                        if name not in loop_related_vars:
                            loop_local_vars.add(name)
            else:
                # 检查循环深度是否满足最小深度要求
                if loop_depth >= MIN_LOOP_DEPTH:
                    should_report = True
                    
                    if stmt['type'] == 'declaration':
                        if is_const_declaration(stmt, code_lines) or is_static_declaration(stmt, code_lines):
                            should_report = False
                        var_name = get_declared_var_name(stmt, code_lines)
                        if var_name and var_name in modified_vars:
                            should_report = False
                        init_expr = get_init_expression(stmt)
                        if init_expr and init_expr['type'] in ['number_literal', 'null', 'true', 'false']:
                            should_report = False
                    
                    if should_report:
                        if stmt['type'] == 'declaration':
                            var_name = get_declared_var_name(stmt, code_lines)
                            if var_name:
                                loop_local_vars.add(var_name)
                        
                        if stmt['type'] == 'call_expression':
                            func_node = stmt['children'][0] if stmt.get('children') else None
                            func_name = None
                            if func_node and func_node['type'] == 'identifier':
                                func_name = get_node_code(func_node, code_lines).strip()
                            
                            if func_name and is_target_func(func_name):
                                results.append({
                                    'rule': 'loop_invariant_code',
                                    'file': file_path,
                                    'line': stmt['start_point'][0] + 1,
                                    'context': get_node_code(stmt, code_lines).strip(),
                                    'code_type': 'call',
                                    'function': func_name
                                })
                                reported_locations.add(stmt_location)
                        else:
                            results.append({
                                'rule': 'loop_invariant_code',
                                'file': file_path,
                                'line': stmt['start_point'][0] + 1,
                                'context': get_node_code(stmt, code_lines).strip(),
                                'code_type': stmt['type']
                            })
                            reported_locations.add(stmt_location)
                    else:
                        if stmt['type'] == 'declaration':
                            var_name = get_declared_var_name(stmt, code_lines)
                            if var_name:
                                loop_local_vars.add(var_name)
                        
        elif stmt['type'] == 'compound_statement':
            analyze_loop_body(stmt, code_lines, file_path, results, loop_related_vars, loop_local_vars.copy(), loop_depth, reported_locations)
        elif stmt['type'] in LOOP_TYPES:
            find_loop_invariant_code(stmt, code_lines, file_path, results, loop_related_vars | loop_local_vars, loop_depth+1, reported_locations)

def get_relative_path(file_path):
    """
    从完整路径中提取target文件夹之后的部分（不包含target）
    """
    normalized_path = file_path.replace('\\', '/')
    target_index = normalized_path.find('/target/')
    if target_index != -1:
        return normalized_path[target_index + 8:]
    else:
        return os.path.basename(file_path)

def detect(ast_dict, code, file_path, min_loop_depth=None):
    """
    检测循环不变代码的性能反模式
    
    参数:
        ast_dict: AST字典
        code: 源代码字符串
        file_path: 文件路径
        min_loop_depth: 最小循环嵌套深度（1=所有循环, 2=双重循环及以上, 3=三重循环及以上）
                       如果为None，则使用全局配置MIN_LOOP_DEPTH
    """
    global MIN_LOOP_DEPTH
    
    # 如果提供了min_loop_depth参数，临时覆盖全局配置
    original_min_depth = MIN_LOOP_DEPTH
    if min_loop_depth is not None:
        MIN_LOOP_DEPTH = min_loop_depth
    
    try:
        code_lines = code.splitlines()
        results = []
        find_loop_invariant_code(ast_dict, code_lines, file_path, results)
        
        for result in results:
            result['file'] = get_relative_path(result['file'])
        
        return results
    finally:
        # 恢复原始配置
        MIN_LOOP_DEPTH = original_min_depth