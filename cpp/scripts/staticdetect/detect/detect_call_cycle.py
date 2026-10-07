import os
import sys
import json
from collections import defaultdict
from pathlib import Path

# Add project path
sys.path.append(str(Path(__file__).resolve().parents[4]))

# Import constants from the unified Constant module
from cpp.scripts.Constant import (
    call_graph_file,
    function_positions_file
)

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

def extract_calls_from_ast(ast, code_lines):
    calls = []
    current_function = None

    def dfs(node):
        nonlocal current_function
        node_type = node.get("type", "")
        children = node.get("children", [])

        if node_type == "function_definition":
            for child in children:
                if child["type"] == "function_declarator":
                    for grandchild in child.get("children", []):
                        if grandchild["type"] == "identifier":
                            current_function = get_node_code(grandchild, code_lines).strip()
        elif node_type == "call_expression" and current_function:
            callee_node = node["children"][0] if node.get("children") else None
            if callee_node and callee_node["type"] == "identifier":
                callee_name = get_node_code(callee_node, code_lines).strip()
                calls.append((current_function, callee_name))

        for child in children:
            dfs(child)

    dfs(ast)
    return calls

def detect_cycles(graph, exclude_self_recursion=True):
    """
    检测图中的循环，可选择排除自递归
    """
    visited = set()
    stack = set()
    result = []

    def dfs(node, path):
        if node in stack:
            cycle_start = path.index(node)
            cycle = path[cycle_start:] + [node] if node != path[-1] else path[cycle_start:]
            
            # 如果启用排除自递归且循环长度为1（自递归），则跳过
            if exclude_self_recursion and len(cycle) == 2 and cycle[0] == cycle[1]:
                return
            
            result.append(cycle)
            return
        if node in visited:
            return
        visited.add(node)
        stack.add(node)
        for neighbor in graph.get(node, []):
            dfs(neighbor, path + [neighbor])
        stack.remove(node)

    for node in graph:
        dfs(node, [node])
    return result

def evaluate_call_cycle(cycle, function_positions):
    """
    评估调用循环的严重程度
    要求调用链长度必须超过5个节点才算性能反模式
    """
    # 条件1: 循环长度检查 - 必须超过5个节点
    # cycle包含起始节点的重复，实际节点数为 len(cycle) - 1
    actual_node_count = len(cycle) - 1
    if actual_node_count <= 5:  # 小于等于5个节点，不报告
        return False, f"循环长度不足（{actual_node_count}个节点，需要>5）"
    
    # 条件2: 循环复杂度检查 - 计算循环中函数的复杂度（进一步放宽）
    cycle_complexity = calculate_cycle_complexity(cycle, function_positions)
    if cycle_complexity < 1:  # 复杂度阈值（从2进一步降低到1）
        return False, "循环复杂度较低"
    
    # 条件3: 函数类型过滤 - 排除工具函数和日志函数（进一步放宽）
    if contains_utility_functions(cycle):
        # 只过滤明显的工具函数，保留更多边界情况
        utility_count = sum(1 for func_full in cycle if is_obvious_utility_function(func_full))
        if utility_count >= len(cycle) * 0.9:  # 如果90%以上都是工具函数才过滤（从80%提高）
            return False, "包含工具函数"
    
    # 条件4: 循环深度检查 - 避免报告嵌套很深的循环（进一步放宽）
    max_depth = calculate_max_depth(cycle, function_positions)
    if max_depth > 20:  # 深度阈值（从15进一步放宽到20）
        return False, "循环嵌套过深"
    
    # 条件5: 循环频率检查 - 检查是否包含高频调用
    if not contains_high_frequency_calls(cycle):
        # 对于超过5个节点的长循环，即使没有高频调用也保留
        # 因为长调用链本身就可能导致性能问题
        if actual_node_count > 8:  # 超过8个节点的超长循环，一定保留
            return True, f"超长循环（{actual_node_count}个节点），保留"
        return False, "不包含高频调用"
    
    return True, f"通过所有检查（{actual_node_count}个节点）"

def calculate_cycle_complexity(cycle, function_positions):
    """
    计算循环的复杂度
    """
    complexity = 0
    
    for func_full in cycle:
        if func_full in function_positions:
            pos_info = function_positions[func_full]
            context = pos_info.get('context', '')
            
            # 基于函数名和上下文计算复杂度
            func_name = pos_info.get('function_name', '')
            
            # 检查函数名中的关键词
            complexity_keywords = ['process', 'handle', 'execute', 'compute', 'calculate', 'transform']
            if any(keyword in func_name.lower() for keyword in complexity_keywords):
                complexity += 2
            
            # 检查上下文中的关键词
            context_keywords = ['for', 'while', 'if', 'switch', 'malloc', 'free', 'database']
            if any(keyword in context.lower() for keyword in context_keywords):
                complexity += 1
    
    return complexity

def is_obvious_utility_function(func_full):
    """
    检查是否为明显的工具函数
    """
    obvious_utility_patterns = [
        'log', 'debug', 'print', 'printf', 'fprintf', 'sprintf',
        'strcpy', 'strcat', 'strlen', 'strcmp', 'memcpy', 'memset',
        'malloc', 'free', 'calloc', 'realloc'
    ]
    
    if ':' in func_full:
        _, func_name = func_full.rsplit(':', 1)
    else:
        func_name = func_full
    
    return any(pattern in func_name.lower() for pattern in obvious_utility_patterns)

def contains_utility_functions(cycle):
    """
    检查循环是否包含工具函数
    """
    utility_patterns = [
        'log', 'debug', 'print', 'printf', 'fprintf', 'sprintf',
        'strcpy', 'strcat', 'strlen', 'strcmp', 'memcpy', 'memset',
        'malloc', 'free', 'calloc', 'realloc',
        'get', 'set', 'init', 'cleanup', 'destroy',
        'validate', 'check', 'verify', 'test'
    ]
    
    for func_full in cycle:
        if ':' in func_full:
            _, func_name = func_full.rsplit(':', 1)
        else:
            func_name = func_full
        
        # 检查函数名是否匹配工具函数模式
        if any(pattern in func_name.lower() for pattern in utility_patterns):
            return True
    
    return False

def calculate_max_depth(cycle, function_positions):
    """
    计算循环的最大嵌套深度
    """
    max_depth = 0
    
    for func_full in cycle:
        if func_full in function_positions:
            pos_info = function_positions[func_full]
            context = pos_info.get('context', '')
            
            # 简单的深度估算：计算大括号的嵌套
            depth = context.count('{') - context.count('}')
            max_depth = max(max_depth, depth)
    
    return max_depth

def contains_high_frequency_calls(cycle):
    """
    检查循环是否包含高频调用（可能影响性能的函数）
    """
    high_freq_patterns = [
        'query', 'execute', 'fetch', 'process', 'compute',
        'transform', 'convert', 'parse', 'serialize', 'deserialize',
        'encrypt', 'decrypt', 'compress', 'decompress',
        'sort', 'search', 'filter', 'map', 'reduce'
    ]
    
    for func_full in cycle:
        if ':' in func_full:
            _, func_name = func_full.rsplit(':', 1)
        else:
            func_name = func_full
        
        # 检查函数名是否匹配高频调用模式
        if any(pattern in func_name.lower() for pattern in high_freq_patterns):
            return True
    
    return False

def get_function_full_name(file_path, function_name):
    """
    生成函数的全名，包含文件路径信息以避免重名
    """
    relative_path = get_relative_path(file_path)
    return f"{relative_path}:{function_name}"

def collect_calls(ast_dict, code, file_path):
    """
    收集单个文件的函数调用关系，写入call_graph.txt
    同时保存函数定义的位置信息
    """
    code_lines = code.splitlines()
    calls = extract_calls_from_ast(ast_dict, code_lines)

    # 提取函数定义的位置信息
    function_positions = extract_function_positions(ast_dict, code_lines)

    # Use imported constants
    os.makedirs(os.path.dirname(call_graph_file), exist_ok=True)

    # 使用文件路径:函数名作为唯一标识
    # relative_path = get_relative_path(file_path)
    
    # 追加写入调用关系，使用全名避免重名冲突
    with open(call_graph_file, 'a', encoding='utf-8') as f:
        for caller, callee in calls:
            caller_full = get_function_full_name(file_path, caller)
            # 被调用函数可能在其他文件中，先假设在同一文件，后续处理时再解析
            callee_full = get_function_full_name(file_path, callee)
            f.write(f'{caller_full} -> {callee_full}\n')
    
    # 将函数位置信息保存为JSONL格式（append模式，无需锁）
    # 使用 append 模式追加写入，每个函数位置信息一行
    with open(function_positions_file, 'a', encoding='utf-8') as f:
        for func_name, pos_info in function_positions.items():
            full_name = get_function_full_name(file_path, func_name)
            position_entry = {
                'full_name': full_name,
                **pos_info,
                'file': file_path,
                'function_name': func_name
            }
            f.write(json.dumps(position_entry, ensure_ascii=False) + '\n')

def extract_function_positions(ast, code_lines):
    """
    从AST中提取函数定义的位置信息
    """
    positions = {}
    
    def dfs(node):
        node_type = node.get("type", "")
        children = node.get("children", [])
        
        if node_type == "function_definition":
            for child in children:
                if child["type"] == "function_declarator":
                    for grandchild in child.get("children", []):
                        if grandchild["type"] == "identifier":
                            func_name = get_node_code(grandchild, code_lines).strip()
                            start_point = grandchild['start_point']
                            positions[func_name] = {
                                'start_point': start_point,
                                'context': code_lines[start_point[0]].strip()
                            }
        
        for child in children:
            dfs(child)
    
    dfs(ast)
    return positions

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

def resolve_function_references(call_graph, function_positions):
    """
    解析函数引用，处理跨文件调用
    """
    resolved_graph = defaultdict(list)
    
    # 构建函数名到全名的映射（用于解决跨文件调用）
    name_to_full_names = defaultdict(list)
    for full_name in function_positions.keys():
        if ':' in full_name:
            _, func_name = full_name.rsplit(':', 1)
            name_to_full_names[func_name].append(full_name)
    
    for caller_full, callees in call_graph.items():
        for callee_full in callees:
            # 如果被调用函数全名在位置信息中存在，直接使用
            if callee_full in function_positions:
                resolved_graph[caller_full].append(callee_full)
            else:
                # 尝试解析被调用函数名
                if ':' in callee_full:
                    _, callee_name = callee_full.rsplit(':', 1)
                    # 如果有多个同名函数，我们需要启发式选择
                    # 优先选择同文件内的函数，其次选择其他文件中的
                    caller_file = caller_full.split(':')[0] if ':' in caller_full else ''
                    
                    same_file_matches = [fn for fn in name_to_full_names[callee_name] 
                                       if fn.startswith(caller_file + ':')]
                    
                    if same_file_matches:
                        # 优先使用同文件内的函数
                        resolved_graph[caller_full].append(same_file_matches[0])
                    elif name_to_full_names[callee_name]:
                        # 使用其他文件中的函数（可能存在多个候选，这里选第一个）
                        resolved_graph[caller_full].append(name_to_full_names[callee_name][0])
    
    return resolved_graph

def detect_call_cycles():
    """
    读取call_graph.txt文件，检测所有函数调用循环
    返回检测结果列表
    """
    if not os.path.exists(call_graph_file):
        return []
    
    # 构建全局调用图（使用全名）
    call_graph = defaultdict(list)
    
    with open(call_graph_file, 'r', encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if ' -> ' in line:
                caller_full, callee_full = line.split(' -> ', 1)
                call_graph[caller_full].append(callee_full)
    
    # 读取函数位置信息（JSONL格式）
    function_positions = {}
    if os.path.exists(function_positions_file):
        try:
            with open(function_positions_file, 'r', encoding='utf-8') as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        position_entry = json.loads(line)
                        full_name = position_entry.get('full_name')
                        if full_name:
                            # 后写入的覆盖先写入的（处理重复）
                            function_positions[full_name] = {
                                'start_point': position_entry.get('start_point'),
                                'context': position_entry.get('context', ''),
                                'file': position_entry.get('file', ''),
                                'function_name': position_entry.get('function_name', '')
                            }
                    except json.JSONDecodeError:
                        continue
        except Exception as e:
            print(f"Warning: 无法读取函数位置信息: {e}")
    
    # 解析函数引用
    resolved_graph = resolve_function_references(call_graph, function_positions)
    
    # 检测循环（排除自递归）
    cycles = detect_cycles(resolved_graph, exclude_self_recursion=True)
    results = []
    
    # 去重循环（避免相同循环的不同起始点）
    unique_cycles = []
    for cycle in cycles:
        # 标准化循环：从字典序最小的元素开始
        # cycle格式: [A, B, C, ..., A]，实际节点数为 len(cycle) - 1
        actual_node_count = len(cycle) - 1
        if actual_node_count > 5:  # 只保留超过5个节点的循环
            min_idx = cycle.index(min(cycle[:-1]))  # 排除最后重复的元素
            normalized = cycle[min_idx:-1] + cycle[:min_idx] + [cycle[min_idx]]
            if normalized not in unique_cycles:
                unique_cycles.append(normalized)
    
    for cycle in unique_cycles:
        # 使用新的评估逻辑
        is_severe, reason = evaluate_call_cycle(cycle, function_positions)
        
        if is_severe:
            # 获取循环中第一个函数的位置信息
            first_function_full = cycle[0]
            
            if first_function_full in function_positions:
                pos_info = function_positions[first_function_full]
                file_path = pos_info['file']
                start_point = pos_info['start_point']
                context = pos_info['context']
                function_name = pos_info['function_name']
                
                # 简化循环显示名称
                cycle_display = []
                for func_full in cycle:
                    if ':' in func_full:
                        _, func_name = func_full.rsplit(':', 1)
                        cycle_display.append(func_name)
                    else:
                        cycle_display.append(func_full)
                
                # 计算循环的详细信息
                cycle_complexity = calculate_cycle_complexity(cycle, function_positions)
                max_depth = calculate_max_depth(cycle, function_positions)
                
                results.append({
                    'rule': 'function_call_cycle',
                    'file': get_relative_path(file_path),
                    'line': start_point[0] + 1,
                    'message': f'严重函数调用循环：{" -> ".join(cycle_display)}',
                    'context': context,
                    'code_type': 'call_cycle',
                    'details': {
                        'cycle_length': len(cycle),
                        'cycle_complexity': cycle_complexity,
                        'max_depth': max_depth,
                        'evaluation_reason': reason
                    }
                })
    
    return results

def clear_call_graph():
    """
    清空call_graph.txt和function_positions.jsonl文件，为新的检测做准备
    """
    if os.path.exists(call_graph_file):
        os.remove(call_graph_file)
    
    if os.path.exists(function_positions_file):
        os.remove(function_positions_file)

# 为了保持向后兼容，保留原来的detect函数名
def detect(ast_dict, code, file_path):
    """
    兼容原有接口的包装函数
    """
    collect_calls(ast_dict, code, file_path)
    return []  # 不返回检测结果，等待统一检测