import os
import json
import tree_sitter
from tree_sitter import Language

def depth_first_traversal(Node):
    # 先处理当前节点
    print(Node.type)

    # 递归遍历子节点
    for child in Node.children:
        depth_first_traversal(child)


def find_else(node):
    if node.type == 'else':
        print(f"Found 'else' at line {node.start_point.row + 1}, column {node.start_point.column + 1}")
    for child in node.children:
        find_else(child)


def extractCPPFunctions(srcfile = None):
    # 加载 CPP 语言的语法
    CPP_LANGUAGE = Language('/home/zly/tree-sitter-build/my-languages.so', 'cpp')
    # 创建 CPP 语言的语法分析器
    parser = tree_sitter.Parser()
    parser.set_language(CPP_LANGUAGE)
    # 读取 CPP 语言源代码
    with open(srcfile, 'r', encoding='utf-8', errors='ignore') as f:
        source_code = f.read().encode('utf-8')
    #with open(srcfile, 'r') as f:
        #source_code = f.read().encode()
    # 解析源代码并生成语法树
    tree = parser.parse(source_code)
    # 遍历语法树查找函数节点
    depth_first_traversal(tree.root_node)

extractCPPFunctions(srcfile = '/home/zly/Desktop/new.cc')