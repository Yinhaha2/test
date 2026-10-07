import os
import json
import re
from collections import defaultdict

# 检查节点是否为循环结构
LOOP_TYPES = {'for_statement', 'while_statement', 'do_statement'}

# 最小循环嵌套深度配置（可通过环境变量或参数配置）
# 1 = 检测所有循环（单层及以上）
# 2 = 只检测双重循环及以上
# 3 = 只检测三重循环及以上
MIN_LOOP_DEPTH = int(os.environ.get('MIN_LOOP_DEPTH', '2'))  # 默认检测双重循环及以上

# 检查节点是否为内存分配/释放或文件操作
MEMORY_FUNCS = {'malloc', 'calloc', 'realloc', 'free'}
FILE_FUNCS = {'fopen', 'fclose', 'fread', 'fwrite', 'fprintf', 'fscanf'}

# 数据库相关函数 - 扩展检测范围
DATABASE_FUNCS = {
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
    
    # 自定义数据库函数（常见命名模式）
    'db_*', 'sql_*', 'query_*', 'execute_*', 'fetch_*'
}

# 数据库连接相关函数
DB_CONNECTION_FUNCS = {
    'sqlite3_open', 'PQconnectdb',
    'SQLConnect', 'SQLDriverConnect', 'db_connect', 'sql_connect'
}

class DatabaseFunctionCollector:
    """数据库函数收集器 - 借鉴Java版本的思路"""
    
    def __init__(self, project_root):
        self.project_root = project_root
        self.db_functions = []
        self.db_headers = set()
    
    def collect(self):
        """收集项目中所有数据库相关函数"""
        # 收集头文件中的函数声明
        self._collect_from_headers()
        # 收集源文件中的函数定义
        self._collect_from_sources()
        # 收集配置文件中的数据库操作
        self._collect_from_configs()
        return self.db_functions
    
    def _collect_from_headers(self):
        """从头文件中收集数据库函数声明"""
        for root, dirs, files in os.walk(self.project_root):
            for file in files:
                if file.endswith(('.h', '.hpp')):
                    file_path = os.path.join(root, file)
                    try:
                        with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
                            content = f.read()
                            
                        # 查找函数声明
                        self._extract_function_declarations(content, file_path)
                        
                        # 检查是否包含数据库相关头文件
                        if any(db_header in content for db_header in ['sqlite3.h', 'postgresql', 'odbc.h']):
                            self.db_headers.add(file_path)
                            
                    except Exception as e:
                        print(f"读取头文件失败 {file_path}: {e}")
    
    def _extract_function_declarations(self, content, file_path):
        """提取函数声明"""
        # 匹配函数声明模式
        patterns = [
            r'(\w+)\s+(\w+)\s*\([^)]*\)\s*;',  # 标准C函数声明
            r'(\w+)\s+(\w+)\s*::\s*(\w+)\s*\([^)]*\)\s*;',  # C++成员函数声明
        ]
        
        for pattern in patterns:
            matches = re.finditer(pattern, content)
            for match in matches:
                if len(match.groups()) == 2:  # C函数
                    return_type, func_name = match.groups()
                else:  # C++成员函数
                    return_type, class_name, func_name = match.groups()
                
                # 检查是否是数据库相关函数
                if self._is_database_function(func_name):
                    self.db_functions.append({
                        'name': func_name,
                        'type': 'declaration',
                        'file': file_path,
                        'return_type': return_type
                    })
    
    def _collect_from_sources(self):
        """从源文件中收集数据库函数定义"""
        for root, dirs, files in os.walk(self.project_root):
            for file in files:
                if file.endswith(('.c', '.cpp', '.cc')):
                    file_path = os.path.join(root, file)
                    try:
                        with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
                            content = f.read()
                            
                        # 查找函数定义
                        self._extract_function_definitions(content, file_path)
                        
                    except Exception as e:
                        print(f"读取源文件失败 {file_path}: {e}")
    
    def _extract_function_definitions(self, content, file_path):
        """提取函数定义"""
        # 匹配函数定义模式
        patterns = [
            r'(\w+)\s+(\w+)\s*\([^)]*\)\s*\{',  # 标准C函数定义
            r'(\w+)\s+(\w+)\s*::\s*(\w+)\s*\([^)]*\)\s*\{',  # C++成员函数定义
        ]
        
        for pattern in patterns:
            matches = re.finditer(pattern, content)
            for match in matches:
                if len(match.groups()) == 2:  # C函数
                    return_type, func_name = match.groups()
                else:  # C++成员函数
                    return_type, class_name, func_name = match.groups()
                
                # 检查是否是数据库相关函数
                if self._is_database_function(func_name):
                    self.db_functions.append({
                        'name': func_name,
                        'type': 'definition',
                        'file': file_path,
                        'return_type': return_type
                    })
    
    def _collect_from_configs(self):
        """从配置文件中收集数据库操作信息"""
        config_patterns = ['*.conf', '*.cfg', '*.ini', '*.json', '*.xml']
        
        for root, dirs, files in os.walk(self.project_root):
            for file in files:
                if any(file.endswith(pattern.replace('*', '')) for pattern in config_patterns):
                    file_path = os.path.join(root, file)
                    try:
                        with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
                            content = f.read()
                            
                        # 检查是否包含数据库相关配置
                        if any(keyword in content.lower() for keyword in ['database', 'sql', 'query', 'connection']):
                            self._extract_config_queries(content, file_path)
                            
                    except Exception as e:
                        print(f"读取配置文件失败 {file_path}: {e}")
    
    def _extract_config_queries(self, content, file_path):
        """从配置文件中提取SQL查询"""
        # 简单的SQL查询模式匹配
        sql_patterns = [
            r'SELECT\s+.*?;',
            r'INSERT\s+.*?;',
            r'UPDATE\s+.*?;',
            r'DELETE\s+.*?;',
        ]
        
        for pattern in sql_patterns:
            matches = re.finditer(pattern, content, re.IGNORECASE)
            for match in matches:
                self.db_functions.append({
                    'name': 'config_query',
                    'type': 'config',
                    'file': file_path,
                    'query': match.group()
                })
    
    def _is_database_function(self, func_name):
        """判断函数是否为数据库相关函数"""
        # 直接匹配
        if func_name in DATABASE_FUNCS or func_name in DB_CONNECTION_FUNCS:
            return True
        
        # 模式匹配
        for pattern in DATABASE_FUNCS:
            if '*' in pattern:
                regex_pattern = pattern.replace('*', '.*')
                if re.match(regex_pattern, func_name):
                    return True
        
        # 关键词检查
        db_keywords = ['query', 'sql', 'db', 'execute', 'fetch', 'connect']
        return any(keyword in func_name.lower() for keyword in db_keywords)

class CallGraphBuilder:
    """调用图构建器 - 借鉴Java版本的调用链分析"""
    
    def __init__(self, project_root):
        self.project_root = project_root
        self.function_calls = []
        self.call_graph = defaultdict(list)
    
    def build(self, ast_dict, source_code, file_path):
        """构建函数调用图"""
        self._extract_function_calls(ast_dict, source_code, file_path)
        self._build_call_relationships()
        return self.call_graph
    
    def _extract_function_calls(self, node, source_code, file_path):
        """提取函数调用"""
        if node['type'] == 'call_expression':
            # 获取函数名
            func_name = None
            if node['children']:
                func_node = node['children'][0]
                if (
                    func_node.get('type') == 'identifier'
                    and 'start_byte' in func_node
                    and 'end_byte' in func_node
                ):
                    func_name = source_code[func_node['start_byte']:func_node['end_byte']]
            
            # 获取调用上下文（当前函数）
            current_func = self._get_current_function(node, source_code)
            
            if func_name:
                self.function_calls.append({
                    'caller': current_func,
                    'callee': func_name,
                    'file': file_path,
                    'line': node['start_point'][0] + 1
                })
        
        # 递归处理子节点
        for child in node.get('children', []):
            self._extract_function_calls(child, source_code, file_path)
    
    def _get_current_function(self, node, source_code):
        """获取当前函数名"""
        # 向上查找函数定义节点
        current = node
        while current and current['type'] != 'function_definition':
            current = current.get('parent')
        
        if current:
            # 提取函数名
            for child in current['children']:
                if child['type'] == 'function_declarator':
                    for grandchild in child['children']:
                        if grandchild['type'] == 'identifier':
                            return source_code[grandchild['start_byte']:grandchild['end_byte']]
        
        return 'unknown'
    
    def _build_call_relationships(self):
        """构建调用关系"""
        for call in self.function_calls:
            caller_key = f"{call['file']}#{call['caller']}"
            callee_key = f"{call['file']}#{call['callee']}"
            self.call_graph[caller_key].append(callee_key)

class LoopInvariantDetector:
    """循环不变查询检测器 - 借鉴Java版本的智能检测"""
    
    def __init__(self, db_functions, call_graph):
        self.db_functions = db_functions
        self.call_graph = call_graph
        self.issues = []
    
    def detect(self, ast_dict, source_code, file_path):
        """检测循环不变查询"""
        self._find_loop_invariant_calls(ast_dict, source_code, file_path)
        return self.issues
    
    def _find_loop_invariant_calls(self, node, source_code, file_path, in_loop=False, loop_vars=None):
        """查找循环不变查询"""
        if loop_vars is None:
            loop_vars = set()
        
        node_type = node['type']
        
        # 进入循环体
        if node_type in LOOP_TYPES:
            in_loop = True
            loop_vars = self._extract_loop_variables(node, source_code)
        
        # 检查函数调用
        if in_loop and node_type == 'call_expression':
            self._analyze_loop_call(node, source_code, file_path, loop_vars)
        
        # 递归遍历子节点
        for child in node.get('children', []):
            self._find_loop_invariant_calls(child, source_code, file_path, in_loop, loop_vars)
    
    def _extract_loop_variables(self, loop_node, source_code):
        """提取循环变量"""
        loop_vars = set()
        
        if loop_node['type'] == 'for_statement':
            # 处理for循环的初始化部分
            for child in loop_node['children']:
                if child['type'] == 'init_statement':
                    self._extract_variables_from_statement(child, source_code, loop_vars)
                elif child['type'] == 'condition':
                    self._extract_variables_from_expression(child, source_code, loop_vars)
                elif child['type'] == 'update':
                    self._extract_variables_from_expression(child, source_code, loop_vars)
        
        elif loop_node['type'] == 'while_statement':
            # 处理while循环的条件部分
            for child in loop_node['children']:
                if child['type'] == 'condition':
                    self._extract_variables_from_expression(child, source_code, loop_vars)
        
        return loop_vars
    
    def _extract_variables_from_statement(self, node, source_code, variables):
        """从语句中提取变量"""
        if node['type'] == 'declaration':
            for child in node['children']:
                if child['type'] == 'init_declarator':
                    for grandchild in child['children']:
                        if grandchild['type'] == 'identifier':
                            var_name = source_code[grandchild['start_byte']:grandchild['end_byte']]
                            variables.add(var_name)
    
    def _extract_variables_from_expression(self, node, source_code, variables):
        """从表达式中提取变量"""
        if node['type'] == 'identifier':
            var_name = source_code[node['start_byte']:node['end_byte']]
            variables.add(var_name)
        
        for child in node.get('children', []):
            self._extract_variables_from_expression(child, source_code, variables)
    
    def _analyze_loop_call(self, call_node, source_code, file_path, loop_vars):
        """分析循环中的函数调用"""
        if not call_node['children']:
            return
        
        func_node = call_node['children'][0]
        func_name = None
        if (
            func_node.get('type') == 'identifier'
            and 'start_byte' in func_node
            and 'end_byte' in func_node
        ):
            func_name = source_code[func_node['start_byte']:func_node['end_byte']]
        
        # 检查是否是数据库相关函数
        if func_name and self._is_database_function(func_name):
            # 获取函数调用的参数
            args = self._extract_function_args(call_node, source_code)
            
            # 检查参数是否依赖于循环变量
            if not self._args_depend_on_loop_vars(args, loop_vars):
                # 找到循环不变查询
                self.issues.append({
                    'rule': 'loop_invariant_query',
                    'file': file_path,
                    'line': call_node['start_point'][0] + 1,
                    'context': source_code[call_node['start_byte']:call_node['end_byte']],
                    'function': func_name,
                    'loop_variables': list(loop_vars),
                    'arguments': args
                })
    
    def _extract_function_args(self, call_node, source_code):
        """提取函数调用参数"""
        args = []
        for child in call_node['children']:
            if child['type'] == 'argument_list':
                for arg_child in child['children']:
                    if arg_child['type'] == 'identifier':
                        arg_name = source_code[arg_child['start_byte']:arg_child['end_byte']]
                        args.append(arg_name)
        return args
    
    def _args_depend_on_loop_vars(self, args, loop_vars):
        """检查参数是否依赖于循环变量"""
        return any(arg in loop_vars for arg in args)
    
    def _is_database_function(self, func_name):
        """检查是否为数据库函数"""
        # 直接匹配
        if func_name in DATABASE_FUNCS or func_name in DB_CONNECTION_FUNCS:
            return True
        
        # 模式匹配
        for pattern in DATABASE_FUNCS:
            if '*' in pattern:
                regex_pattern = pattern.replace('*', '.*')
                if re.match(regex_pattern, func_name):
                    return True
        
        # 关键词检查
        db_keywords = ['query', 'sql', 'db', 'execute', 'fetch', 'connect']
        return any(keyword in func_name.lower() for keyword in db_keywords)

def find_loop_memory_access(node, code_lines, file_path, results, in_loop=False, current_loop=None, loop_stack=None):
    """
    精细化循环内访存检测，支持嵌套循环检测
    只有当循环内存在频繁的多次访存时才认定为性能反模式
    """
    if loop_stack is None:
        loop_stack = []
    
    node_type = node['type']
    
    # 进入循环体
    if node_type in LOOP_TYPES:
        in_loop = True
        new_loop = {
            'type': node_type,
            'start_line': node['start_point'][0] + 1,
            'end_line': node['end_point'][0] + 1,
            'memory_access_count': 0,
            'file_access_count': 0,
            'total_statements': 0,
            'access_positions': [],
            'nesting_level': len(loop_stack) + 1
        }
        loop_stack.append(new_loop)
        current_loop = new_loop
    
    # 统计循环内的语句总数
    if in_loop and current_loop:
        current_loop['total_statements'] += 1
    
    # 检查函数调用
    if in_loop and node_type == 'call_expression' and current_loop:
        if node['children']:
            func_node = node['children'][0]
            func_name = code_lines[func_node['start_point'][0]][func_node['start_point'][1]:func_node['end_point'][1]]
            
            # 记录访存位置
            access_info = {
                'line': node['start_point'][0] + 1,
                'function': func_name,
                'context': code_lines[node['start_point'][0]].strip(),
                'nesting_level': current_loop['nesting_level']
            }
            
            if func_name in MEMORY_FUNCS:
                current_loop['memory_access_count'] += 1
                current_loop['access_positions'].append(('memory', access_info))
            elif func_name in FILE_FUNCS:
                current_loop['file_access_count'] += 1
                current_loop['access_positions'].append(('file', access_info))
    
    # 递归遍历子节点
    for child in node.get('children', []):
        find_loop_memory_access(child, code_lines, file_path, results, in_loop, current_loop, loop_stack)
    
    # 当退出循环时，评估是否需要报告
    if current_loop and node_type in LOOP_TYPES:
        evaluate_loop_memory_access(current_loop, code_lines, file_path, results)
        # 从循环栈中移除当前循环
        if loop_stack:
            loop_stack.pop()
            # 更新 current_loop 为栈顶循环（如果有的话）
            current_loop = loop_stack[-1] if loop_stack else None

def evaluate_loop_memory_access(loop_info, code_lines, file_path, results):
    """
    评估循环内的访存模式，适当放宽条件以增加检测数量
    """
    total_access = loop_info['memory_access_count'] + loop_info['file_access_count']
    
    # 条件0: 检查循环嵌套深度是否满足最小深度要求
    if loop_info['nesting_level'] < MIN_LOOP_DEPTH:
        return
    
    # 条件1: 循环内必须有至少1次访存操作（进一步放宽）
    if total_access < 1:
        return
    
    # 条件2: 访存密度检查 - 访存语句占总语句的比例（进一步放宽）
    if loop_info['total_statements'] > 0:
        access_density = total_access / loop_info['total_statements']
        if access_density < 0.005:  # 访存密度小于0.5%（从1%进一步降低）
            return
    
    # 条件3: 访存分布检查 - 访存语句是否相对集中（进一步放宽）
    if len(loop_info['access_positions']) >= 2:
        # 检查访存语句是否在连续的几行内
        positions = [pos[1]['line'] for pos in loop_info['access_positions']]
        positions.sort()
        
        # 如果访存语句过于分散（间隔超过15行），可能不是严重的性能问题（从10行放宽到15行）
        max_gap = max(positions[i+1] - positions[i] for i in range(len(positions)-1))
        if max_gap > 15:
            return
    
    # 条件4: 循环长度检查 - 避免报告很短的循环（进一步放宽）
    loop_length = loop_info['end_line'] - loop_info['start_line']
    if loop_length < 1:  # 循环体少于1行（从2行进一步降低）
        return
    
    # 如果通过所有检查，报告为性能反模式
    for access_type, access_info in loop_info['access_positions']:
        nesting_level = access_info.get('nesting_level', 1)
        nesting_desc = f"第{nesting_level}层" if nesting_level > 1 else "单层"
        
        if access_type == 'memory':
            results.append({
                'rule': 'loop_memory_access',
                'file': file_path,
                'line': access_info['line'],
                'message': f'{nesting_desc}循环内频繁内存操作 ({access_info["function"]}) - 检测到{total_access}次访存',
                'context': access_info['context'],
                'details': {
                    'total_access_count': total_access,
                    'memory_access_count': loop_info['memory_access_count'],
                    'file_access_count': loop_info['file_access_count'],
                    'access_density': total_access / loop_info['total_statements'] if loop_info['total_statements'] > 0 else 0,
                    'loop_length': loop_length,
                    'nesting_level': nesting_level
                }
            })
        elif access_type == 'file':
            results.append({
                'rule': 'loop_memory_access',
                'file': file_path,
                'line': access_info['line'],
                'message': f'{nesting_desc}循环内频繁文件操作 ({access_info["function"]}) - 检测到{total_access}次访存',
                'context': access_info['context'],
                'details': {
                    'total_access_count': total_access,
                    'memory_access_count': loop_info['memory_access_count'],
                    'file_access_count': loop_info['file_access_count'],
                    'access_density': total_access / loop_info['total_statements'] if loop_info['total_statements'] > 0 else 0,
                    'loop_length': loop_length,
                    'nesting_level': nesting_level
                }
            })



def get_relative_path(file_path):
    """
    从完整路径中提取target文件夹之后的部分（不包含target）
    """
    # 将路径分隔符统一为正斜杠
    normalized_path = file_path.replace('\\', '/')
    
    # 查找target文件夹的位置
    target_index = normalized_path.find('/target/')
    if target_index != -1:
        # 返回target之后的部分（跳过'/target/'）
        return normalized_path[target_index + 8:]  # +8 是为了跳过'/target/'
    else:
        # 如果没找到target文件夹，返回文件名
        return os.path.basename(file_path)

def detect(ast_dict, code, file_path, min_loop_depth=None):
    """
    检测循环内的性能反模式
    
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
        
        # 1. 收集数据库函数（如果提供了项目根路径）
        project_root = os.path.dirname(file_path)  # 简化处理，使用文件所在目录
        db_collector = DatabaseFunctionCollector(project_root)
        db_functions = db_collector.collect()
        
        # 2. 构建调用图
        call_builder = CallGraphBuilder(project_root)
        call_graph = call_builder.build(ast_dict, code, file_path)
        
        # 3. 检测循环不变查询
        invariant_detector = LoopInvariantDetector(db_functions, call_graph)
        invariant_issues = invariant_detector.detect(ast_dict, code, file_path)
        results.extend(invariant_issues)
        
        # 4. 增强版内存和文件操作检测
        find_loop_memory_access(ast_dict, code_lines, file_path, results)
        # 处理结果中的文件路径
        for result in results:
            result['file'] = get_relative_path(result['file'])
        
        return results
    finally:
        # 恢复原始配置
        MIN_LOOP_DEPTH = original_min_depth 