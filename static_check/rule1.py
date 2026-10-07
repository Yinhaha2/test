from tree_sitter import Language, Parser

# 请确保已使用 tree-sitter-java 编译生成了 my-languages.so
# 并指定正确的路径
# FIXME: 硬编码，新版本tree-sitter不再需要编译.so文件
JAVA_LANGUAGE = Language('/downloads/lianyu/work/tree-sitter-build/my-languages.so', 'java')

# 初始化 parser
parser = Parser()
parser.set_language(JAVA_LANGUAGE)

def get_node_text(source_code, node):
    """
    Extracts the text corresponding to a node from the source code.
    """
    return source_code[node.start_byte:node.end_byte].decode('utf-8')



def detect_mybatis_antipatterns(source_code):
    """
    检测 MyBatis 相关的性能反模式：
    - N+1 查询问题（在循环中调用 selectOne）
    - 缺失分页（selectList 无 limit）
    - 冗余查询（同一查询多次重复）
    - 低效过滤（调用 filter 但非 SQL 优化调用）
    返回一个字典结构的检测结果。
    """

    tree = parser.parse(source_code.encode('utf-8'))
    root_node = tree.root_node

    # 定义辅助函数
    def is_method_invocation(node):
        return node.type == "method_invocation"

    def get_method_invocation_info(node):
        # 简单解析 method_invocation 的调用对象和方法名
        target_object, method_name, arguments = None, None, []
        children = node.children
        field_access_node = None
        for c in children:
            if c.type == 'field_access':
                field_access_node = c
                break

        if field_access_node:
            fa_children = [ch for ch in field_access_node.children if ch.type == 'identifier']
            if len(fa_children) == 2:
                target_object = fa_children[0].text.decode('utf-8')
                method_name = fa_children[1].text.decode('utf-8')
        else:
            idents = [c for c in children if c.type == 'identifier']
            if len(idents) > 0:
                method_name = idents[0].text.decode('utf-8')

        argument_list_node = None
        for c in children:
            if c.type == 'argument_list':
                argument_list_node = c
                break

        if argument_list_node:
            for arg in argument_list_node.children:
                if arg.type not in ['(', ')', ',', 'whitespace']:
                    arguments.append(arg.text.decode('utf-8'))

        return target_object, method_name, arguments

    def find_ancestor(node, target_types):
        parent = node.parent
        while parent is not None:
            if parent.type in target_types:
                return parent
            parent = parent.parent
        return None

    # 具体检测逻辑
    def check_n_plus_one_query(node):
        if not is_method_invocation(node):
            return False
        target_object, method_name, _ = get_method_invocation_info(node)
        if method_name and "selectOne" in method_name:
            # 位于 for 循环中
            if find_ancestor(node, ["for_statement", "enhanced_for_statement"]):
                return True
        return False

    def check_missing_pagination(node):
        if not is_method_invocation(node):
            return False
        target_object, method_name, arguments = get_method_invocation_info(node)
        if method_name and "selectList" in method_name:
            query_text = " ".join(arguments)
            if "limit" not in query_text.lower():
                return True
        return False

    def check_inefficient_filtering(node):
        if not is_method_invocation(node):
            return False
        _, method_name, _ = get_method_invocation_info(node)
        if method_name and "filter" in method_name.lower():
            # 假设高效过滤方法以 SQL 开头
            if not method_name.startswith("SQL"):
                return True
        return False

    # 冗余查询检测需要记录已出现的查询签名
    method_invocations_seen = set()
    def check_redundant_query(node):
        if not is_method_invocation(node):
            return False
        target_object, method_name, arguments = get_method_invocation_info(node)
        if method_name and ("select" in method_name.lower()):
            signature = (target_object, method_name, tuple(arguments))
            if signature in method_invocations_seen:
                return True
            else:
                method_invocations_seen.add(signature)
        return False

    results = {
        "n_plus_one_query": [],
        "missing_pagination": [],
        "redundant_query": [],
        "inefficient_filtering": []
    }

    def traverse(node, path):
        node_text = get_node_text(source_code.encode('utf-8'), node)
        if check_n_plus_one_query(node):
            results["n_plus_one_query"].append((path, node_text))
        if check_missing_pagination(node):
            results["missing_pagination"].append((path, node_text))
        if check_redundant_query(node):
            results["redundant_query"].append((path, node_text))
        if check_inefficient_filtering(node):
            results["inefficient_filtering"].append((path, node_text))

        for child in node.children:
            traverse(child, path + [child.type])

    traverse(root_node, [root_node.type])
    return results



def detect_excessive_data(source_code):
    """
    Detects the use of EAGER fetching which can lead to excessive data loading.
    """
    tree = parser.parse(source_code.encode('utf-8'))
    root = tree.root_node

    found_issues = []
    def traverse(node):
        if node.type == "annotation":
            annotation_text = get_node_text(source_code.encode('utf-8'), node)
            if "@OneToMany" in annotation_text and "FetchType.EAGER" in annotation_text:
                found_issues.append(f"Excessive Data Detected: {annotation_text.strip()}")
        for child in node.children:
            traverse(child)

    traverse(root)
    return found_issues

def detect_one_by_one_processing(source_code):
    """
    Detects loops that perform database access within them, potentially leading to N+1 query problems.
    """
    tree = parser.parse(source_code.encode('utf-8'))
    root = tree.root_node

    found_issues = []
    def traverse(node):
        if node.type in {"for_statement", "enhanced_for_statement", "while_statement"}:
            loop_text = get_node_text(source_code.encode('utf-8'), node)
            if any(keyword in loop_text for keyword in ["mapper.", "repository.", "select", "find", "query"]):
                found_issues.append(f"One-by-One Processing Detected in Loop:\n{loop_text.strip()}\n")
        for child in node.children:
            traverse(child)

    traverse(root)
    return found_issues

def detect_mybatis_mapper_issues(source_code):
    """
    Detects common MyBatis mapper issues such as missing annotations.
    """
    tree = parser.parse(source_code.encode('utf-8'))
    root = tree.root_node

    found_issues = []
    def traverse(node):
        if node.type == "interface_declaration":
            interface_text = get_node_text(source_code.encode('utf-8'), node)
            if "Mapper" in interface_text:
                for child in node.children:
                    if child.type == "method_declaration":
                        method_text = get_node_text(source_code.encode('utf-8'), child)
                        if not any(annotation in method_text for annotation in ["@Select", "@Insert", "@Update", "@Delete"]):
                            method_name = child.child_by_field_name("name")
                            method_name_text = get_node_text(source_code.encode('utf-8'), method_name)
                            found_issues.append(f"Mapper Method Missing Annotation: {method_name_text}")
        for child in node.children:
            traverse(child)

    traverse(root)
    return found_issues

def detect_lazy_loading_issues(source_code):
    """
    Placeholder for lazy loading issues detection (not implemented).
    """
    return []

def detect_sql_injections(source_code):
    """
    Detects potential SQL injection vulnerabilities by looking for string concatenations in SQL statements.
    """
    tree = parser.parse(source_code.encode('utf-8'))
    root = tree.root_node

    found_issues = []
    def traverse(node):
        if node.type == "binary_expression":
            operator_node = node.child_by_field_name("operator")
            if operator_node:
                operator = get_node_text(source_code.encode('utf-8'), operator_node)
                if operator == "+":
                    left = node.child_by_field_name("left")
                    right = node.child_by_field_name("right")
                    if left and right:
                        left_text = get_node_text(source_code.encode('utf-8'), left)
                        right_text = get_node_text(source_code.encode('utf-8'), right)
                        if ("select" in left_text.lower() or "insert" in left_text.lower() or
                            "update" in left_text.lower() or "delete" in left_text.lower()):
                            found_issues.append(f"Potential SQL Injection Detected: {left_text} + {right_text}")
        for child in node.children:
            traverse(child)

    traverse(root)
    return found_issues

# 示例代码
source_code = """
public class Example {
    @OneToMany(fetch = FetchType.EAGER)
    private List<Department> departments;

    private DepartmentMapper mapper;

    public void process() {
        for (Department dept : departments) {
            // Potential N+1 query
            mapper.findEmployeesByDepartment(dept.getId());
        }

        // Mapper method without annotation
        mapper.customMethod();
    }

    public void insecureMethod(String name) {
        String sql = "SELECT * FROM users WHERE name = '" + name + "'";
        mapper.executeSql(sql);
    }
}

public interface DepartmentMapper {
    List<Employee> findEmployeesByDepartment(int deptId);

    void customMethod(); // Missing @Select or other annotations
}
"""

# 运行检测
mybatis_results = detect_mybatis_antipatterns(source_code)
for pattern_name, matches in mybatis_results.items():
    for path, text in matches:
        print(f"{pattern_name}: {' -> '.join(path)} 存在问题: {text}")

excessive_data_issues = detect_excessive_data(source_code)
for issue in excessive_data_issues:
    print(issue)

one_by_one_issues = detect_one_by_one_processing(source_code)
for issue in one_by_one_issues:
    print(issue)

mapper_issues = detect_mybatis_mapper_issues(source_code)
for issue in mapper_issues:
    print(issue)

sql_injection_issues = detect_sql_injections(source_code)
for issue in sql_injection_issues:
    print(issue)