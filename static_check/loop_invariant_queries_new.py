import argparse
import json
import os
import re
import logging
import datetime
import subprocess
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict
from tree_sitter import Language, Parser
import traceback

from src.python.metric.Constant import PREDICT_TARGET_REPOS_DIR, PROJECT_ROOT_PATH, STATIC_CHECK_DIR

# 配置日志
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')


# 初始化tree-sitter解析器
try:
    # FIXME: 新版本tree-sitter不再需要.so文件
    Java = Language(
        os.path.join(PROJECT_ROOT_PATH, 'static_check', 'tree_sitter', 'my-languages.so'), 
        'java'
    )
    parser = Parser()
    parser.set_language(Java)
except Exception as e:
    logging.error(f"初始化tree-sitter解析器失败: {e}")
    raise

def get_node_text(node, source_code):
    """获取节点对应的源代码文本"""
    if not node:
        return ""
    start_byte = node.start_byte
    end_byte = node.end_byte
    return source_code[start_byte:end_byte].decode('utf-8')

def parse_package(tree, source_code):
    """解析Java文件的包名"""
    root_node = tree.root_node
    for child in root_node.children:
        if child.type == 'package_declaration':
            package_text = get_node_text(child, source_code)
            package_name = package_text[len('package '):].rstrip(';').strip()
            return package_name
    return ''

def parse_imports(tree, source_code, global_class_map, package_to_classes):
    """解析Java文件的import语句，构建类名映射"""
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
    """解析方法内的局部变量类型声明"""
    variables = {}
    stack = [method_node]
    # print('stack:',stack)
    while stack:
        node = stack.pop()
        # print('node type:',node.type,node.type)
        if node.type == 'local_variable_declaration':
            # print('in local_variable_declaration')
            # local_variable_declaration -> type + variable_declarators
            type_node = node.child_by_field_name('type')
            if type_node is None:
                continue
            type_name = get_node_text(type_node, source_code).strip()
            # 简化泛型类型
            if '<' in type_name:
                type_name = type_name.split('<', 1)[0]

            declarator_node = node.child_by_field_name('declarator')
            if declarator_node is None:
                # print("declarator_node is None")
                continue
            
            if declarator_node.type == 'variable_declarator':
                var_name_node = declarator_node.child_by_field_name('name')
                if var_name_node is None:
                    continue
                var_name = get_node_text(var_name_node, source_code)
                variables[var_name] = type_name
                # print("local_variable_declaration",var_name,type_name)
        # 深度优先搜索所有子节点
        for child in node.children:
            stack.append(child)
    return variables

def resolve_callee_class(scope_name, variables, imports_map, global_class_map, package_name, current_class_name):
    """解析被调用方法所属类的全限定名"""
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
    """获取节点的所有后代节点"""
    descendants = []
    stack = list(node.children)
    while stack:
        n = stack.pop()
        descendants.append(n)
        stack.extend(n.children)
    return descendants

def is_this_only_pattern(text):
    """
    检测字符串是否仅匹配 this.单词 模式，不包含其他内容
    
    参数:
        text (str): 需要检查的字符串
    
    返回:
        bool: 如果字符串仅为 this.单词 模式，返回 True，否则返回 False
    """
    # 去除开头和结尾的空白字符
    text = text.strip()
    
    # 匹配模式：整个字符串必须是 this. 后跟一个单词（由字母、数字、下划线组成）
    pattern = r'^this\.[a-zA-Z0-9_]+$'
    
    # 检查是否匹配
    if re.match(pattern, text):
        return True
    else:
        return False

def process_class(class_node, source_code, current_package, imports_map, global_class_map, method_calls):
    """处理类或接口定义，收集方法调用，包括通过类成员变量进行的调用"""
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

    # 首先收集类成员变量及其类型
    class_variables = {}
    
    for field_child in class_body_node.children:
        if field_child.type == 'field_declaration':
            type_node = field_child.child_by_field_name('type')
            # print("field_declaration type_node",type_node)
            if type_node is None:
                # print("field_declaration type_node is None")
                continue
                
            type_name = get_node_text(type_node, source_code).strip()
            # print("type_name",type_name)
            # if "Mapper" in type_name:
            #     print("field_declaration type_name",type_name)
            # 简化泛型类型
            if '<' in type_name:
                type_name = type_name.split('<', 1)[0].strip()
                
            declarators_node = field_child.child_by_field_name('declarator')
            if declarators_node is None:
                # print("declarators_node is None")
                continue
                
            if declarators_node.type == 'variable_declarator':
                var_name_node = declarators_node.child_by_field_name('name')
                if var_name_node is None:
                    continue
                var_name = get_node_text(var_name_node, source_code)
                class_variables[var_name] = type_name
    #             if 'Mapper' in type_name or 'mapper' in type_name:
    #                 print("contains mapper var_name",class_variables[var_name])
    # print(class_variables)
    # 处理类中所有方法
    for decl_child in class_body_node.children:
        if decl_child.type == 'method_declaration':
            method_name_node = decl_child.child_by_field_name('name')
            if method_name_node is None:
                continue
            method_name = get_node_text(method_name_node, source_code)
            # print("method_name",method_name)
            # 解析方法内的局部变量声明
            local_variables = parse_variable_declarations(decl_child, source_code)
            # print("local_variables",local_variables)
            # 收集方法调用，包括通过成员变量进行的调用
            for descendant in get_all_descendants(decl_child):
                if descendant.type == 'method_invocation':
                    method_call_name_node = descendant.child_by_field_name('name')
                    if method_call_name_node is None:
                        # print("method_call_name_node is None")
                        continue
                    method_call_name = get_node_text(method_call_name_node, source_code)
                    method_object_name_node = descendant.child_by_field_name('object')
                    method_object_type_name=None
                    if method_object_name_node is not None:
                        method_object_type_name=get_node_text(method_object_name_node, source_code)
                        if 'this' in method_object_type_name and is_this_only_pattern(method_object_type_name):
                            # method_object_type_name=method_object_name_node
                            
                            method_object_type_name=method_object_type_name.split('.')[-1]
                            # print('contains this :',method_object_type_name)
                    # print("method_type",method_object_type_name,'method_call_name',method_call_name)
                    # if method_object_type_name is None:
                    #     print("method_object_type_name is None,object is self")
                        # continue
                    # scope_node = descendant.child_by_field_name('scope')
                    # scope_name = get_node_text(scope_node, source_code) if scope_node else None
                    # if scope_name is not None:
                    #     print("scope_name",scope_name)
                    # print("scope_node",scope_node,"scope_name",scope_name)
                    # print("method_call_name",method_call_name)
                    # if scope_name is not None:
                    #     print("scope_name",scope_name)
                    # 确定被调用方法所属的类
                    if method_object_type_name is None:
                        # 当前类的方法调用
                        callee_class = qualified_class_name
                    elif method_object_type_name in local_variables:
                        # 局部变量的方法调用
                        var_type = local_variables[method_object_type_name]
                        callee_class = resolve_callee_class(
                            var_type, local_variables, imports_map, global_class_map, current_package, qualified_class_name
                        )
                    elif method_object_type_name in class_variables:
                        # 类成员变量的方法调用
                        var_type = class_variables[method_object_type_name]
                        # print(var_type)
                        callee_class = resolve_callee_class(
                            var_type, local_variables, imports_map, global_class_map, current_package, qualified_class_name
                        )
                    else:
                        # 其他情况（静态方法调用、链式调用等）
                        callee_class = resolve_callee_class(
                            method_object_type_name, local_variables, imports_map, global_class_map, current_package, qualified_class_name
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
    """遍历AST收集方法调用"""
    method_calls = []
    root_node = tree.root_node

    for class_node in root_node.children:
        if class_node.type in ['class_declaration', 'interface_declaration']:
            process_class(class_node, source_code, package_name, imports, global_class_map, method_calls)

    return method_calls

def traverse_directory(directory_path):
    """遍历目录获取所有Java文件"""
    java_files = []
    for root, dirs, files in os.walk(directory_path):
        for file in files:
            if file.endswith('.java'):
                java_files.append(os.path.join(root, file))
    return java_files

def build_global_class_map(project_root_path):
    """构建全局类名映射表"""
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

class DbFunctionCollector:
    """数据库函数收集模块"""
    def __init__(self, project_root):
        self.project_root = project_root
        self.db_functions = []  # 存储所有数据库相关函数
    
    def collect(self):
        """收集项目中所有数据库相关函数"""
        # 收集XML定义的映射器
        self._collect_xml_mappers()
        # 收集注解定义的映射器
        self._collect_annotation_mappers()
        return self.db_functions
    
    def _collect_xml_mappers(self):
        """收集XML定义的MyBatis映射器"""
        xml_files = []
        for root, dirs, files in os.walk(self.project_root):
            for file in files:
                if file.endswith('.xml') and ('mapper' in file.lower() or 'mybatis' in root.lower()):
                    xml_files.append(os.path.join(root, file))
        
        for xml_file in xml_files:
            try:
                self._parse_mapper_xml(xml_file)
            except Exception as e:
                logging.error(f"解析XML文件 {xml_file} 失败: {e}")
    
    def _parse_mapper_xml(self, xml_file):
        """解析MyBatis XML映射文件"""
        try:
            tree = ET.parse(xml_file)
            root = tree.getroot()
            
            # 获取mapper的namespace
            namespace = root.get('namespace')
            if not namespace:
                return
            
            # 查找所有SQL操作 (select, update, insert, delete)
            for op_type in ['select', 'update', 'insert', 'delete']:
                for element in root.findall(f'.//{op_type}'):
                    method_id = element.get('id')
                    if method_id:
                        self.db_functions.append({
                            'class': namespace,
                            'method': method_id,
                            'type': 'xml',
                            'operation': op_type,
                            'source': os.path.basename(xml_file)
                        })
        except Exception as e:
            logging.error(f"解析XML文件内容失败: {e}")
    
    def _collect_annotation_mappers(self):
        """收集注解定义的MyBatis映射器"""
        java_files = []
        for root, dirs, files in os.walk(self.project_root):
            for file in files:
                if file.endswith('Mapper.java'):
                    java_files.append(os.path.join(root, file))
        
        for java_file in java_files:
            try:
                self._parse_mapper_java(java_file)
            except Exception as e:
                logging.error(f"解析Java文件 {java_file} 失败: {e}")
    
    def _parse_mapper_java(self, java_file):
        """解析注解定义的MyBatis映射器"""
        try:
            with open(java_file, 'rb') as f:
                source_code = f.read()
            
            tree = parser.parse(source_code)
            package_name = parse_package(tree, source_code)
            
            # 查找接口声明
            interface_nodes = []
            for node in tree.root_node.children:
                if node.type == 'interface_declaration':
                    interface_nodes.append(node)
            
            for interface_node in interface_nodes:
                interface_name_node = interface_node.child_by_field_name('name')
                if not interface_name_node:
                    continue
                    
                interface_name = get_node_text(interface_name_node, source_code)
                qualified_name = f"{package_name}.{interface_name}" if package_name else interface_name
                
                # 查找方法声明
                method_nodes = []
                for child in interface_node.children:
                    if child.type == 'class_body':
                        for body_child in child.children:
                            if body_child.type == 'method_declaration':
                                method_nodes.append(body_child)
                
                for method_node in method_nodes:
                    # 检查是否有SQL注解
                    has_annotation = False
                    annotation_type = None
                    
                    for child in method_node.children:
                        if child.type == 'decorator':
                            annotation_text = get_node_text(child, source_code)
                            if any(op in annotation_text for op in ['@Select', '@Update', '@Insert', '@Delete']):
                                has_annotation = True
                                if '@Select' in annotation_text:
                                    annotation_type = 'select'
                                elif '@Update' in annotation_text:
                                    annotation_type = 'update'
                                elif '@Insert' in annotation_text:
                                    annotation_type = 'insert'
                                elif '@Delete' in annotation_text:
                                    annotation_type = 'delete'
                    
                    if has_annotation:
                        method_name_node = method_node.child_by_field_name('name')
                        if method_name_node:
                            method_name = get_node_text(method_name_node, source_code)
                            self.db_functions.append({
                                'class': qualified_name,
                                'method': method_name,
                                'type': 'annotation',
                                'operation': annotation_type,
                                'source': os.path.basename(java_file)
                            })
                    
                    # 即使没有注解，Mapper接口中的方法也可能是数据库操作
                    # MyBatis会根据方法名和接口映射进行匹配
                    elif interface_name.endswith('Mapper'):
                        method_name_node = method_node.child_by_field_name('name')
                        if method_name_node:
                            method_name = get_node_text(method_name_node, source_code)
                            
                            # 判断方法名含义
                            op_type = 'unknown'
                            if method_name.startswith('find') or method_name.startswith('get') or \
                               method_name.startswith('select') or method_name.startswith('count') or \
                               method_name.startswith('query'):
                                op_type = 'select'
                            elif method_name.startswith('update'):
                                op_type = 'update'
                            elif method_name.startswith('insert') or method_name.startswith('add') or \
                                 method_name.startswith('save'):
                                op_type = 'insert'
                            elif method_name.startswith('delete') or method_name.startswith('remove'):
                                op_type = 'delete'
                                
                            self.db_functions.append({
                                'class': qualified_name,
                                'method': method_name,
                                'type': 'interface',
                                'operation': op_type,
                                'source': os.path.basename(java_file)
                            })
        except Exception as e:
            logging.error(f"解析Java映射器文件失败: {e}")

class CallGraphBuilder:
    """函数调用关系构建模块"""
    def __init__(self, project_root):
        self.project_root = project_root
        self.method_calls = []
        self.global_class_map = {}
        self.package_to_classes = defaultdict(set)
        self.call_graph = defaultdict(list)
        
    def build(self):
        """构建函数调用图"""
        # 首先构建全局类映射
        self.global_class_map, self.package_to_classes = build_global_class_map(self.project_root)
        
        # 收集所有方法调用
        java_files = traverse_directory(self.project_root)
        with open("java_file.json", "w") as f:
            json.dump(java_files, f, indent=4)
        logging.info(f"找到 {len(java_files)} 个Java文件")
        for java_file in java_files:
            try:
                self._analyze_file(java_file)
            except Exception as e:
                logging.error(f"分析文件 {java_file} 失败: {e}")
        
        # 根据方法调用构建调用图
        self._build_call_graph()
        
        return self.call_graph
    
    def _analyze_file(self, java_file):
        """分析单个Java文件中的方法调用"""
        with open(java_file, 'rb') as f:
            source_code = f.read()
        
        tree = parser.parse(source_code)
        package_name = parse_package(tree, source_code)
        imports_map = parse_imports(tree, source_code, self.global_class_map, self.package_to_classes)
        
        file_method_calls = traverse(tree, source_code, imports_map, package_name, self.global_class_map)
        self.method_calls.extend(file_method_calls)
        if "src/main/java/com/huawei/it/eticket/model/service/impl/UserServiceImpl.java" in java_file:
            # print(package_name)
            # print(imports_map)
            with open("imports.json", "w") as f:
                json.dump(imports_map, f, indent=4)
            # print(file_method_calls)
            with open("method_calls.json", "w") as f:
                json.dump(file_method_calls, f, indent=4)
    
    def _build_call_graph(self):
        """根据收集的方法调用构建调用图"""
        for call in self.method_calls:
            caller_key = f"{call['caller_class']}#{call['caller_method']}"
            callee_key = f"{call['callee_class']}#{call['callee_method']}"
            
            self.call_graph[caller_key].append(callee_key)
    
    def find_callers_of_db_functions(self, db_functions):
        """找出调用数据库函数的所有方法链"""
        db_function_keys = [f"{func['class']}#{func['method']}" for func in db_functions]
        call_chains = {}
        
        for db_key in db_function_keys:
            call_chains[db_key] = self._find_all_callers(db_key)
        
        return call_chains
    
    def _find_all_callers(self, target_method, max_depth=10):
        """找出调用指定方法的所有调用链，限制深度"""
        result = []
        visited = set()
        
        def dfs(current, chain, depth):
            if depth > max_depth:
                return
            
            visited.add(current)
            new_chain = chain + [current]
            
            # 找到叶子节点（没有被其他方法调用的方法）保存调用链
            is_leaf = True
            
            for caller_key, callees in self.call_graph.items():
                if current in callees and caller_key not in visited:
                    is_leaf = False
                    dfs(caller_key, new_chain, depth + 1)
            
            if is_leaf and len(new_chain) > 1:
                # 返回反转的调用链，从调用者到被调用者
                result.append(list(reversed(new_chain)))
        
        dfs(target_method, [], 0)
        return result

class LoopInvariantQueryDetector:
    """循环不变查询检测模块"""
    def __init__(self, project_root, db_functions, call_chains):
        self.project_root = project_root
        self.db_functions = db_functions
        self.call_chains = call_chains
        self.issues = []
    
    def detect(self):
        """检测循环不变查询问题"""
        # 对每个调用链进行分析
        for db_key, chains in self.call_chains.items():
            for i, chain in enumerate(chains):
                self._analyze_call_chain(db_key, chain)
        
        return self.issues
    
    def _analyze_call_chain(self, db_key, chain):
        """分析单个调用链中是否存在循环不变查询"""
        # 找出链中可能包含循环的方法
        # Iterate over all methods in the chain except the last one, 
        # as the last method is the database function being analyzed.
        for i,method_key in enumerate(chain[:-1]):
            class_name, method_name = method_key.split('#', 1)
            java_file = self._find_java_file(class_name)
            
            if not java_file:
                continue
            
            # 分析该方法是否包含循环调用数据库函数的问题
            # print(f"分析方法 {method_key}\n", 'db_key:',db_key,'\n start_chain:', chain[i+1:],'\nall:', chain)
            self._analyze_method(java_file, class_name, method_name, db_key, chain[i:])
    
    def _find_java_file(self, class_name):
        """根据类名查找对应的Java文件"""
        if not class_name:
            return None
            
        # 从全限定类名获取文件路径
        package_parts = class_name.split('.')
        class_file = package_parts[-1] + '.java'
        possible_path = os.path.join(self.project_root, *package_parts[:-1], class_file)
        
        if os.path.exists(possible_path):
            return possible_path
            
        # 如果直接路径不存在，则在项目中搜索
        for root, dirs, files in os.walk(self.project_root):
            if class_file in files:
                full_path = os.path.join(root, class_file)
                # 验证这是正确的文件
                try:
                    with open(full_path, 'rb') as f:
                        content = f.read()
                    if class_name.split('.')[-1] in content.decode('utf-8', errors='ignore'):
                        return full_path
                except Exception as e:
                    logging.error(f"读取文件失败 {full_path}: {e}")
        
        return None
    
    def _analyze_method(self, java_file, class_name, method_name, db_key, call_chain):
        """分析方法中是否存在循环不变查询问题"""
        try:
            with open(java_file, 'rb') as f:
                source_code = f.read()
            
            tree = parser.parse(source_code)
            
            # 查找目标方法
            method_node = self._find_method_node(tree.root_node, method_name, source_code)
            if not method_node:
                return
            
            # 查找方法中的循环
            loops = self._find_loops(method_node)
            
            for loop in loops:
                # 分析循环中的查询调用
                res,call_method_name=self._has_invariant_query(loop, db_key, call_chain, source_code)
                if res:
                    # 记录问题
                    loop_text = get_node_text(loop, source_code)
                    self.issues.append({
                        'type': 'Loop-invariant query',
                        'class': class_name,
                        'method': method_name,
                        'call_method': call_method_name,
                        'db_function': db_key,
                        'file': java_file,
                        'code': loop_text.strip(),
                        'call_chain': call_chain
                    })
        except Exception as e:
            stack_trace = traceback.format_exc()
            logging.error(f"分析方法 {class_name}.{method_name} 失败: {e}\n详细错误信息: {stack_trace}")
    
    def _find_method_node(self, root_node, method_name, source_code):
        """在AST中查找指定名称的方法节点"""
        for node in root_node.children:
            if node.type == 'class_declaration':
                for child in node.children:
                    if child.type == 'class_body':
                        for body_child in child.children:
                            if body_child.type == 'method_declaration':
                                name_node = body_child.child_by_field_name('name')
                                if name_node and get_node_text(name_node, source_code) == method_name:
                                    return body_child
        return None
    
    def _find_loops(self, method_node):
        """查找方法中的所有循环结构"""
        loops = []
        
        def traverse_nodes(node):
            if node.type in ['for_statement', 'enhanced_for_statement', 'while_statement', 'do_statement']:
                loops.append(node)
            
            for child in node.children:
                traverse_nodes(child)
        
        traverse_nodes(method_node)
        return loops
    
    # def _has_invariant_query(self, loop_node, db_key, call_chain, source_code):
    #     """分析循环中是否包含不变查询"""
    #     db_calls = self._find_db_calls_in_node(loop_node, db_key, call_chain, source_code)
    #     if not db_calls:
    #         return False
        
    #     # 获取循环内声明和修改的变量及其依赖关系
    #     variable_info = self._analyze_variables_and_dependencies(loop_node, source_code)
        
    #     # 对每个数据库调用进行分析
    #     for db_call in db_calls:
    #         # 如果查询调用依赖于循环变量，则不是循环不变查询
    #         if self._is_call_dependent_on_loop_variables(db_call, variable_info, source_code):
    #             continue
    #         else:
    #             # 找到了至少一个不依赖循环变量的查询
    #             return True
        
    #     return False

    # def _analyze_variables_and_dependencies(self, loop_node, source_code):
    #     """分析循环中变量声明、赋值和依赖关系"""
    #     result = {
    #         'loop_variables': set(),     # 循环本身定义的变量
    #         'modified_variables': set(),  # 循环内被修改的变量
    #         'declared_variables': {},    # 循环内声明的变量及其初始值
    #         'dependencies': {}           # 变量间的依赖关系
    #     }
        
    #     # 添加循环变量
    #     if loop_node.type == 'enhanced_for_statement':
    #         # 处理 for-each 循环
    #         var_node = loop_node.child_by_field_name('variable')
    #         if var_node:
    #             var_name_node = var_node.child_by_field_name('name')
    #             if var_name_node:
    #                 var_name = get_node_text(var_name_node, source_code)
    #                 result['loop_variables'].add(var_name)
    #                 result['modified_variables'].add(var_name)
                    
    #                 # 添加循环迭代对象的信息
    #                 expression_node = loop_node.child_by_field_name('expression')
    #                 if expression_node:
    #                     result['dependencies'][var_name] = {get_node_text(expression_node, source_code)}
    #     elif loop_node.type == 'for_statement':
    #         # 处理标准 for 循环
    #         init_node = loop_node.child_by_field_name('initializer')
    #         if init_node:
    #             for child in init_node.children:
    #                 if child.type == 'variable_declarator':
    #                     var_name_node = child.child_by_field_name('name')
    #                     if var_name_node:
    #                         var_name = get_node_text(var_name_node, source_code)
    #                         result['loop_variables'].add(var_name)
    #                         result['modified_variables'].add(var_name)
                            
    #                         # 获取初始值及依赖
    #                         value_node = child.child_by_field_name('value')
    #                         if value_node:
    #                             result['dependencies'][var_name] = self._extract_dependencies(value_node, source_code)
        
    #     # 分析循环体内的声明和赋值
    #     self._analyze_statement_block(loop_node.child_by_field_name('body'), result, source_code)
        
    #     return result

    # def _analyze_statement_block(self, node, result, source_code):
    #     """分析语句块中的变量声明和赋值"""
    #     if not node:
    #         return
            
    #     # 如果节点是语句块，分析其中的每个语句
    #     if node.type == 'block':
    #         for child in node.children:
    #             self._analyze_statement_block(child, result, source_code)
    #         return
        
    #     # 处理局部变量声明
    #     if node.type == 'local_variable_declaration':
    #         type_node = node.child_by_field_name('type')
    #         declarators_node = node.child_by_field_name('declarators')
            
    #         if type_node and declarators_node:
    #             type_name = get_node_text(type_node, source_code)
                
    #             for declarator in declarators_node.children:
    #                 if declarator.type == 'variable_declarator':
    #                     name_node = declarator.child_by_field_name('name')
    #                     value_node = declarator.child_by_field_name('value')
                        
    #                     if name_node:
    #                         var_name = get_node_text(name_node, source_code)
    #                         result['declared_variables'][var_name] = type_name
                            
    #                         # 如果有初始赋值，分析依赖
    #                         if value_node:
    #                             result['dependencies'][var_name] = self._extract_dependencies(value_node, source_code)
        
    #     # 处理赋值表达式
    #     elif node.type == 'expression_statement':
    #         expression = node.child_by_field_name('expression')
    #         if expression and expression.type == 'assignment_expression':
    #             left = expression.child_by_field_name('left')
    #             right = expression.child_by_field_name('right')
                
    #             if left:
    #                 # 获取被赋值的变量名
    #                 var_name = self._get_complex_left_value(left, source_code)
    #                 if var_name:
    #                     result['modified_variables'].add(var_name)
                        
    #                     # 分析右侧表达式的依赖
    #                     if right:
    #                         deps = self._extract_dependencies(right, source_code)
    #                         if var_name in result['dependencies']:
    #                             result['dependencies'][var_name].update(deps)
    #                         else:
    #                             result['dependencies'][var_name] = deps
        
    #     # 处理方法调用
    #     elif node.type == 'method_invocation':
    #         name_node = node.child_by_field_name('name')
    #         if name_node:
    #             method_name = get_node_text(name_node, source_code)
                
    #             # 检查是否是可能修改变量的方法（如 add, put 等）
    #             if method_name in ['add', 'put', 'set', 'addAll', 'putAll']:
    #                 scope_node = node.child_by_field_name('scope')
    #                 if scope_node and scope_node.type == 'identifier':
    #                     var_name = get_node_text(scope_node, source_code)
    #                     result['modified_variables'].add(var_name)
        
    #     # 递归处理所有子节点
    #     for child in node.children:
    #         self._analyze_statement_block(child, result, source_code)

    # def _extract_dependencies(self, node, source_code):
    #     """提取表达式中的变量依赖"""
    #     dependencies = set()
        
    #     def traverse(n):
    #         if n.type == 'identifier':
    #             dependencies.add(get_node_text(n, source_code))
    #         elif n.type == 'method_invocation':
    #             # 方法调用的参数也是依赖
    #             args_node = n.child_by_field_name('arguments')
    #             if args_node:
    #                 for arg in args_node.children:
    #                     if arg.type != ',':  # 跳过逗号
    #                         traverse(arg)
                
    #             # 方法调用的对象也是依赖
    #             scope_node = n.child_by_field_name('scope')
    #             if scope_node:
    #                 traverse(scope_node)
            
    #         # 递归处理所有子节点
    #         for child in n.children:
    #             traverse(child)
        
    #     traverse(node)
    #     return dependencies

    # def _get_complex_left_value(self, node, source_code):
    #     """处理复杂的左值表达式，如 obj.field"""
    #     if node.type == 'identifier':
    #         return get_node_text(node, source_code)
    #     elif node.type == 'field_access':
    #         # 对于字段访问，我们只关注根对象
    #         object_node = node.child_by_field_name('object')
    #         if object_node and object_node.type == 'identifier':
    #             return get_node_text(object_node, source_code)
        
    #     return None

    # def _is_call_dependent_on_loop_variables(self, call_node, variable_info, source_code):
    #     """检查方法调用是否依赖于循环变量"""
    #     # 获取方法调用的直接参数
    #     direct_args = self._get_method_call_args(call_node, source_code)
        
    #     # 获取方法调用的对象
    #     scope_node = call_node.child_by_field_name('scope')
    #     scope_name = get_node_text(scope_node, source_code) if scope_node else None
        
    #     # 收集所有可能的依赖
    #     all_dependencies = set(direct_args)
    #     if scope_name:
    #         all_dependencies.add(scope_name)
        
    #     # 递归检查变量依赖
    #     checked = set()
        
    #     def check_dependency(var):
    #         if var in checked:
    #             return False
            
    #         checked.add(var)
            
    #         # 如果变量是循环变量或在循环中被修改
    #         if var in variable_info['loop_variables'] or var in variable_info['modified_variables']:
    #             return True
            
    #         # 检查变量的依赖
    #         if var in variable_info['dependencies']:
    #             for dep in variable_info['dependencies'][var]:
    #                 if check_dependency(dep):
    #                     return True
            
    #         return False
        
    #     # 检查所有直接依赖
    #     for dep in all_dependencies:
    #         if check_dependency(dep):
    #             return True
        
    #     return False

    # def _get_method_call_args(self, method_call_node, source_code):
    #     """获取方法调用的参数名称和表达式"""
    #     args = []
    #     arguments_node = method_call_node.child_by_field_name('arguments')
    #     if arguments_node:
    #         for arg_node in arguments_node.children:
    #             if arg_node.type == 'identifier':
    #                 args.append(get_node_text(arg_node, source_code))
    #             elif arg_node.type != ',':  # 跳过逗号
    #                 # 对于复杂表达式，提取所有变量
    #                 deps = self._extract_dependencies(arg_node, source_code)
    #                 args.extend(deps)
    #     return args

    def _has_invariant_query(self, loop_node, db_key, call_chain, source_code):
        """分析循环中是否包含不变查询"""
        # print('当前的db_key',db_key)
        db_calls = self._find_db_calls_in_node(loop_node, db_key, call_chain, source_code)
        if not db_calls:
            return False,None
        # print("当前的db_calls:",db_calls)
        # 获取循环内所有变量的修改情况
        modified_vars,iterator_type = self._find_modified_variables(loop_node, source_code)
        loop_source = get_node_text(loop_node, source_code)
        
        # 对每个数据库调用进行分析
        for db_call in db_calls:
            # 获取调用的参数
            # print('当前的dbcall：',db_call)
            args = self._get_method_call_args(db_call, source_code)
            method_name_node = db_call.child_by_field_name('name')
            method_name= get_node_text(method_name_node, source_code)
            # db_call_name = get_node_text(db_call, source_code)
            # print('当前的args：',args)
            # 如果没有参数或参数都不在循环变量中，则为循环不变查询
            if not args or not any(arg in modified_vars for arg in args) and not method_name in modified_vars:
                # Read existing data if the file exists
                file_path = "analysis_results.json"
                if os.path.exists(file_path):
                    with open(file_path, "r") as f:
                        data = json.load(f)
                else:
                    data = []

                # Append the new result as a dictionary
                new_entry = {
                    "args": args,
                    "modified_vars": list(modified_vars)
                }
                data.append(new_entry)

                # Write the updated data back to the file
                with open(file_path, "w") as f:
                    json.dump(data, f, indent=4)
                # if db_key in loop_source:
                #     return True
                # else :
                #     return False
                # print('当前的modified_vars：',modified_vars,'当前的args',args,'iterator_type:',iterator_type,'method_name',method_name,'db_call',get_node_text(db_call, source_code))
                return True,method_name
        
        return False,None
    
    def _find_db_calls_in_node(self, node, db_key, call_chain, source_code):
        """在节点中查找数据库调用"""
        # print('call_chain:',call_chain)
        db_calls = []
        db_class, db_method = db_key.split('#', 1)
        
        def traverse_for_calls(n):
            if n.type == 'method_invocation':
                name_node = n.child_by_field_name('name')
                if name_node:
                    method_name = get_node_text(name_node, source_code)
                    
                    # 检查是否直接调用数据库方法
                    if method_name == db_method:
                        scope_node = n.child_by_field_name('object')
                        if scope_node:
                            scope_text = get_node_text(scope_node, source_code)
                            # 简单检查是否可能是目标调用
                            mapper_name = db_class.split('.')[-1]
                            if mapper_name.lower() in scope_text.lower() or 'mapper' in scope_text.lower() or 'repository' in scope_text.lower() or 'dao' in scope_text.lower():
                                db_calls.append(n)

                    # 检查是否通过调用链调用
                    for chain in [call_chain]:  # 这里修改为直接使用传入的call_chain
                        for i, key in enumerate(chain):
                            if i < len(chain) - 1 and key.endswith(f'#{method_name}'):
                                # 这是调用链中的一个方法
                                db_calls.append(n)
            
            for child in n.children:
                traverse_for_calls(child)
        
        traverse_for_calls(node)
        return db_calls
    
    def _find_modified_variables(self, loop_node, source_code):
        # print('当前的循环节点：',source_code[loop_node.start_byte:loop_node.end_byte])
        """找出循环内被修改的变量和受循环变量影响的变量"""
        modified_vars = set()
        affected_vars = set()
        local_vars = set()
        loop_var = None
        iterator_type= None
        # 1. 识别循环变量本身
        if loop_node.type == 'enhanced_for_statement':
            # for-each循环
            var_node = loop_node.child_by_field_name('name')
            if var_node:
                loop_var = get_node_text(var_node, source_code)
                modified_vars.add(loop_var)
                affected_vars.add(loop_var)
                # print('当前的循环变量：',loop_var)
            iterator_type='for-each'
        elif loop_node.type == 'for_statement':
            # 标准for循环
            temp_identifiers1 = set()
            condition_node = loop_node.child_by_field_name('condition')
            if condition_node:
                for child in condition_node.children:
                    if child.type == 'identifier':
                        loop_var_name = get_node_text(child, source_code)
                        # modified_vars.add(loop_var_name)
                        # affected_vars.add(loop_var_name)
                        temp_identifiers1.add(loop_var_name)
                        # print('当前的循环变量：',loop_var_name)
            temp_identifiers2=set()
            update_node = loop_node.child_by_field_name('update')
            if update_node:
                for child in update_node.children:
                    if child.type == 'identifier':
                        loop_var_name = get_node_text(child, source_code)
                        # modified_vars.add(loop_var_name)
                        # affected_vars.add(loop_var_name)
                        temp_identifiers2.add(loop_var_name)
                        # print('当前的循环变量：',loop_var_name)
            temp_identifiers1.intersection_update(temp_identifiers2)
            # print('for循环中的最终：',temp_identifiers1)
            modified_vars.add(list(temp_identifiers1)[0])
            affected_vars.add(list(temp_identifiers1)[0])
            iterator_type='for'
        # 获取循环体
        body_node = loop_node.child_by_field_name('body')
        if not body_node:
            return modified_vars

        # 2. 递归分析循环体内的变量声明、赋值和依赖关系
        def analyze_node(node, current_context=None):
            if not node:
                return
            
            # 处理局部变量声明
            if node.type == 'local_variable_declaration':
                type_node = node.child_by_field_name('type')
                declarator_node = node.child_by_field_name('declarator')
                
                if declarator_node:
                        if declarator_node.type == 'variable_declarator':
                            name_node = declarator_node.child_by_field_name('name')
                            value_node = declarator_node.child_by_field_name('value')
                            if value_node and value_node.type == 'array_access':
                                # 处理数组访问
                                array_node = value_node.child_by_field_name('array')
                                index_node = value_node.child_by_field_name('index')
                                index_name= get_node_text(index_node, source_code)
                                if index_name in modified_vars or index_name in affected_vars:
                                    var_name = get_node_text(array_node, source_code)
                                    modified_vars.add(var_name)
                                    affected_vars.add(var_name)
                                    index_name= get_node_text(index_node, source_code)
                                    affected_vars.add(index_name)
                                    modified_vars.add(index_name)
                            if name_node:
                                var_name = get_node_text(name_node, source_code)
                                local_vars.add(var_name)
                                modified_vars.add(var_name)
                                
                                # 检查初始值是否依赖于循环变量或已受影响的变量
                                if value_node:
                                    value_text = get_node_text(value_node, source_code)
                                    
                                    # 检查变量依赖
                                    for affected_var in list(affected_vars):
                                        if affected_var in value_text:
                                            affected_vars.add(var_name)
                                            # print('当前的受影响变量,局部变量赋值：',affected_vars)
                                            break
            
            # 处理赋值表达式
            elif node.type == 'assignment_expression':
                left_node = node.child_by_field_name('left')
                right_node = node.child_by_field_name('right')
                
                if left_node:
                    # 获取被修改的变量名
                    if left_node.type == 'identifier':
                        var_name = get_node_text(left_node, source_code)
                        modified_vars.add(var_name)
                    elif left_node.type == 'field_access':
                        # 处理字段访问，如obj.field
                        object_node = left_node.child_by_field_name('object')
                        if object_node and object_node.type == 'identifier':
                            var_name = get_node_text(object_node, source_code)
                            modified_vars.add(var_name)
                    
                    # 检查右侧表达式是否依赖循环变量
                    if right_node:
                        right_text = get_node_text(right_node, source_code)
                        
                        # 如果右侧表达式包含循环变量或已受影响的变量
                        if left_node.type == 'identifier':
                            var_name = get_node_text(left_node, source_code)
                            for affected_var in list(affected_vars):
                                if affected_var in right_text:
                                    affected_vars.add(var_name)
                                    break
                        if right_node.type == 'array_access':
                            # 处理数组访问
                            array_node = right_node.child_by_field_name('array')
                            index_node = right_node.child_by_field_name('index')
                            if array_node and array_node.type == 'identifier':
                                var_name = get_node_text(array_node, source_code)
                                modified_vars.add(var_name)
                                affected_vars.add(var_name)
                                index_name= get_node_text(index_node, source_code)
                                affected_vars.add(index_name)
                                affected_vars.add(get_node_text(left_node, source_code))
            # 处理方法调用
            elif node.type == 'method_invocation':
                method_name_node = node.child_by_field_name('name')
                object_node = node.child_by_field_name('object')
                arguments_node = node.child_by_field_name('arguments')
                object_name = get_node_text(object_node, source_code)
                method_name= get_node_text(method_name_node, source_code)
                # 检查方法是否通过循环变量调用
                if object_node and object_node.type == 'identifier':
                    
                    if object_name in affected_vars:
                        # 方法调用的对象是循环变量或受循环变量影响的变量
                        # 获取赋值语句的左侧变量
                        if current_context and 'target_var' in current_context:
                            affected_vars.add(current_context['target_var'])
                # if object_node is None:


                # 检查参数是否包含循环变量
                if arguments_node:
                    args_text = get_node_text(arguments_node, source_code)
                    for affected_var in list(affected_vars):
                        if affected_var in args_text:
                            if object_node is None:
                                modified_vars.add(method_name)
                                affected_vars.add(method_name)
                            # 如果参数中包含循环变量，且该调用结果被赋值给某变量
                            if current_context and 'target_var' in current_context:
                                affected_vars.add(current_context['target_var'])
                            modified_vars.add(object_name)
                            affected_vars.add(object_name)
                            break
                    for child in arguments_node.children:
                        analyze_node(child)
                    # analyze_node(arguments_node)
                    
            
            # 处理表达式语句
            elif node.type == 'expression_statement':
                expr_node = node.children[0]
                if expr_node and expr_node.type == 'assignment_expression':
                    # print('当前的表达式节点：',source_code[expr_node.start_byte:expr_node.end_byte])
                    # 获取赋值目标变量
                    left_node = expr_node.child_by_field_name('left')
                    right_node = expr_node.child_by_field_name('right')
                    if right_node.type == 'array_access':
                        array_node = right_node.child_by_field_name('array')
                        index_node = right_node.child_by_field_name('index')
                        index_name= get_node_text(index_node, source_code)
                        if index_name in modified_vars or index_name in affected_vars:
                            var_name = get_node_text(array_node, source_code)
                            modified_vars.add(var_name)
                            affected_vars.add(var_name)
                            affected_vars.add(index_name)
                            modified_vars.add(index_name)
                        
                    elif left_node and left_node.type == 'identifier':
                        target_var = get_node_text(left_node, source_code)
                        # 递归分析右侧表达式
                        if right_node:
                            ctx = {'target_var': target_var}
                            analyze_node(right_node, ctx)
                else:
                    analyze_node(expr_node)
            
            # 递归处理所有子节点
            for child in node.children:
                analyze_node(child, current_context)
        
        # 开始分析循环体
        analyze_node(body_node)
        
        # 合并所有受影响的变量到modified_vars
        modified_vars.update(affected_vars)
        
        return modified_vars,iterator_type

    # def _find_modified_variables(self, loop_node, source_code):
    #     """找出循环内被修改的变量"""
    #     modified_vars = set()
        
    #     # 查找循环变量
    #     if loop_node.type == 'enhanced_for_statement':
    #         # for-each循环
    #         var_node = loop_node.child_by_field_name('variable')
    #         if var_node:
    #             var_name_node = var_node.child_by_field_name('name')
    #             if var_name_node:
    #                 modified_vars.add(get_node_text(var_name_node, source_code))
    #     elif loop_node.type == 'for_statement':
    #         # 标准for循环
    #         init_node = loop_node.child_by_field_name('initializer')
    #         if init_node:
    #             for child in init_node.children:
    #                 if child.type == 'variable_declarator':
    #                     var_name_node = child.child_by_field_name('name')
    #                     if var_name_node:
    #                         modified_vars.add(get_node_text(var_name_node, source_code))
        
    #     # 查找循环内赋值操作修改的变量
    #     def find_assignments(node):
    #         if node.type == 'assignment_expression':
    #             left_node = node.child_by_field_name('left')
    #             if left_node and left_node.type == 'identifier':
    #                 modified_vars.add(get_node_text(left_node, source_code))
            
    #         for child in node.children:
    #             find_assignments(child)
        
    #     find_assignments(loop_node)
    #     return modified_vars
    
    def _get_method_call_args(self, method_call_node, source_code):
        """获取方法调用的参数名称"""
        args = []
        arguments_node = method_call_node.child_by_field_name('arguments')
        if arguments_node:
            for arg_node in arguments_node.children:
                if arg_node.type == 'identifier':
                    args.append(get_node_text(arg_node, source_code))
                elif arg_node.type == 'method_invocation':
                    # 对于方法调用的参数，递归获取参数
                    args.extend(self._get_method_call_args(arg_node, source_code))
                elif arg_node.type == 'array_access':
                    array_node = arg_node.child_by_field_name('array')
                    index_node = arg_node.child_by_field_name('index')
                    args.append(get_node_text(array_node, source_code))
                    args.append(get_node_text(index_node, source_code))
                elif arg_node.type == 'field_access':
                    field_node = arg_node.child_by_field_name('field')
                    args.append(get_node_text(field_node, source_code))
                    object_node = arg_node.child_by_field_name('object')
                    args.append(get_node_text(object_node, source_code))
        # 获取方法的调用对象，因为调用对象也是参数，，，，，
        object_node = method_call_node.child_by_field_name('object')
        if object_node:
            args.append(get_node_text(object_node, source_code))
        return args

def generate_report(issues, project_path, output_dir):
    """生成检测报告"""
    if not issues:
        logging.info("未检测到循环不变查询问题")
        return
    
    logging.info(f"检测到 {len(issues)} 个循环不变查询问题")
    
    # 创建报告文件
    report_file = os.path.join(output_dir, f"{os.path.basename(project_path)}_loop_invariant_query_report.md")
    with open(report_file, "w", encoding="utf-8") as f:
        f.write("# 循环不变查询检测报告\n\n")
        f.write(f"项目路径: {project_path}\n")
        f.write(f"检测时间: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
        f.write(f"检测到问题数量: {len(issues)}\n\n")
        
        f.write("## 问题详情\n\n")
        
        for i, issue in enumerate(issues, 1):
            f.write(f"### 问题 {i}: {issue['type']}\n\n")
            f.write(f"- **类**: {issue['class']}\n")
            f.write(f"- **在方法中找到问题**: {issue['method']}\n")
            f.write(f"- **调用的方法**: {issue['call_method']}\n")
            f.write(f"- **数据库函数**: {issue['db_function']}\n")
            f.write(f"- **文件路径**: {issue['file']}\n")
            f.write(f"- **调用链**: {' -> '.join(issue['call_chain'])}\n\n")
            
            f.write("**问题代码**:\n")
            f.write("```java\n")
            f.write(issue['code'])
            f.write("\n```\n\n")
            
            f.write("**优化建议**:\n")
            f.write("> 将查询移出循环，避免重复执行相同的查询操作。\n\n")
    
    logging.info(f"报告已生成: {report_file}")

def main(project_path,output_dir):
    """主程序入口"""
    logging.info(f"开始分析项目: {project_path}")
    
    # 1. 收集数据库函数
    logging.info("收集数据库函数...")
    collector = DbFunctionCollector(project_path)
    db_functions = collector.collect()
    with open("db_func_res.json", "w") as f:
        json.dump(db_functions, f, indent=4)
    # print(db_functions)
    logging.info(f"找到 {len(db_functions)} 个数据库相关函数")
    
    # 2. 构建调用图
    logging.info("构建函数调用关系图...")
    builder = CallGraphBuilder(project_path)
    call_graph = builder.build()
    # print(call_graph)
    with open("call_graph.json", "w") as f:
        json.dump(call_graph, f, indent=4)
    logging.info(f"构建了包含 {len(call_graph)} 个方法的调用图")
    
    # 3. 获取数据库函数的调用链
    logging.info("分析数据库函数调用链...")
    call_chains = builder.find_callers_of_db_functions(db_functions)
    logging.info(f"找到 {sum(len(chains) for chains in call_chains.values())} 个数据库调用链")
    with open("db_call_chains.json", "w") as f:
        json.dump(call_chains, f, indent=4)
    
    # 4. 检测循环不变查询
    logging.info("检测循环不变查询问题...")
    detector = LoopInvariantQueryDetector(project_path, db_functions, call_chains)
    issues = detector.detect()
    
    # 5. 输出检测报告
    generate_report(issues, project_path, output_dir)
    
    return issues

def is_git_repository(path):
    """
    检查路径是否为git仓库，如果是则将HEAD指向本地最新的提交
    不尝试与远程仓库交互
    """
    try:
        # 方法1: 检查.git目录是否存在
        git_dir = os.path.join(path, '.git')
        is_git_repo = os.path.exists(git_dir) and os.path.isdir(git_dir)
        
        # 方法2: 尝试使用git命令检查
        result = subprocess.run(
            ['git', '-C', path, 'rev-parse', '--is-inside-work-tree'],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            check=False
        )

        # 检查是否有"dubious ownership"问题
        if result.returncode != 0:
            stderr = result.stderr.lower()
            if 'dubious ownership' in stderr or 'safe.directory' in stderr:
                logging.warning(f"Git仓库所有权问题: {path}")
                logging.warning(f"尝试自动添加safe.directory...")
                
                # 尝试自动添加safe.directory
                add_safe = subprocess.run(
                    ['git', 'config', '--global', '--add', 'safe.directory', path],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    check=False
                )
                
                if add_safe.returncode == 0:
                    logging.info(f"成功添加safe.directory: {path}")
                    
                    # 重新检查仓库
                    result = subprocess.run(
                        ['git', '-C', path, 'rev-parse', '--is-inside-work-tree'],
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        text=True,
                        check=False
                    )
                else:
                    logging.error(f"添加safe.directory失败: {add_safe.stderr}")
        else:
            is_git_repo = result.returncode == 0 and result.stdout.strip() == 'true'
        
        # 如果是git仓库，将HEAD指向最新的本地提交
        if is_git_repo:
            logging.info(f"检测到Git仓库: {path}，尝试将HEAD指向最新的本地提交")
            
            # 检查是否处于detached HEAD状态
            head_status = subprocess.run(
                ['git', '-C', path, 'status'],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                check=False
            )
            
            is_detached = False
            if head_status.returncode == 0:
                if 'HEAD detached' in head_status.stdout:
                    is_detached = True
                    logging.info(f"检测到仓库处于detached HEAD状态")
            
            # 获取主分支名称 (优先尝试main, master)
            branches_result = subprocess.run(
                ['git', '-C', path, 'branch'],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                check=False
            )
            
            main_branch = None
            if branches_result.returncode == 0:
                branches = branches_result.stdout.split('\n')
                # 查找main或master分支
                for branch in branches:
                    branch = branch.strip()
                    if branch.endswith('main') or branch.endswith('master'):
                        main_branch = branch.strip('* ')
                        break
            
            if is_detached and main_branch:
                # 如果是detached HEAD状态，尝试切换到主分支
                checkout_result = subprocess.run(
                    ['git', '-C', path, 'checkout', main_branch],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    check=False
                )
                
                if checkout_result.returncode == 0:
                    logging.info(f"成功切换到分支: {main_branch}")
                else:
                    logging.warning(f"切换到分支 {main_branch} 失败: {checkout_result.stderr}")
            
            # 检查当前工作区是否干净
            clean_check = subprocess.run(
                ['git', '-C', path, 'status', '--porcelain'],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                check=False
            )
            
            # 如果工作区不干净，尝试放弃所有本地修改
            if clean_check.returncode == 0 and clean_check.stdout.strip():
                logging.info(f"检测到工作区有未提交的修改，尝试放弃本地修改...")
                
                # 放弃所有本地修改并回到HEAD
                reset_result = subprocess.run(
                    ['git', '-C', path, 'reset', '--hard', 'HEAD'],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    check=False
                )
                
                if reset_result.returncode == 0:
                    logging.info(f"成功放弃所有本地修改")
                else:
                    logging.error(f"放弃本地修改失败: {reset_result.stderr}")
            else:
                logging.info(f"工作区已经是干净状态")
        
        return is_git_repo
    except Exception as e:
        stack_trace = traceback.format_exc()
        logging.error(f"检查Git仓库时发生异常: {e}")
        logging.error(f"详细错误信息: {stack_trace}")
        
        # 降级策略：如果命令失败，尝试通过检查.git目录来判断
        git_dir = os.path.join(path, '.git')
        is_git = os.path.exists(git_dir) and os.path.isdir(git_dir)
        if is_git:
            logging.info(f"通过.git目录识别到Git仓库: {path}")
        return is_git

def process_repository(repo_path, output_dir):
    """处理单个仓库"""
    logging.info(f"开始分析仓库: {repo_path}")
    issues = main(repo_path, output_dir)
    logging.info(f"仓库 {repo_path} 检测完成，共找到 {len(issues)} 个循环不变查询问题。")
    return issues

if __name__ == "__main__":
    # 创建命令行参数解析器
    arg_parser = argparse.ArgumentParser(description='Java项目循环不变查询检测工具')
    arg_parser.add_argument('-r', '--repo-path', default=PREDICT_TARGET_REPOS_DIR,
                       help=f'要分析的仓库路径，默认为{PREDICT_TARGET_REPOS_DIR}')
    arg_parser.add_argument('-o', '--output-dir', default=os.path.join(STATIC_CHECK_DIR, 'loop_invar_result'),
                        help=f"检测结果输出目录，默认为{os.path.join(STATIC_CHECK_DIR, 'loop_invar_result')}")
    
    args = arg_parser.parse_args()
    
    # 标准化路径
    repo_path = os.path.abspath(args.repo_path)
    output_dir = os.path.abspath(args.output_dir)
    
    # 检查路径是否存在
    if not os.path.exists(repo_path):
        logging.error(f"指定的路径不存在: {repo_path}")
        sys.exit(1)
    
    # 检查是否为git仓库
    if is_git_repository(repo_path):
        # 如果提供的路径是git仓库，直接分析
        process_repository(repo_path, output_dir)
    else:
        # 如果提供的路径不是git仓库，检查其子目录
        found_repo = False
        for folder in os.listdir(repo_path):
            folder_path = os.path.join(repo_path, folder)
            if os.path.isdir(folder_path) and is_git_repository(folder_path):
                found_repo = True
                # 为每个仓库创建一个子输出目录
                repo_output_dir = os.path.join(output_dir, folder)
                process_repository(folder_path, repo_output_dir)
        
        if not found_repo:
            logging.error(f"在指定路径及其子目录中未找到git仓库: {repo_path}")
            logging.error("请提供有效的git仓库路径")
            sys.exit(1)