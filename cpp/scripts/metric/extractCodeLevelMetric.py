import subprocess
import sh
import os
import sys
from lxml import etree
from src.python.util.xml_compare import *
from pathlib import Path
import shutil

sys.path.append(str(Path(__file__).resolve().parents[3]))

from cpp.scripts.Constant import srcml_dir, srcml_ns
from cpp.scripts.metric.extractCodeMetricHelper import perf_metric_extraction

srcml_template = str(Path(__file__).resolve().parent / 'template' / 'template.xml')

# dictionary, store the number of code entity metrics
statement_conut = {
    # ----code entity metric-----#
    # (1)if condition
    'if_add':       0,  # 1
    'if_del':       0,  # 2
    'if_chg':       0,  # 3
    'elseif_add':   0,  # 4
    'elseif_del':   0,  # 5
    'elseif_chg':   0,  # 6
    'else_add':     0,  # 7
    'else_del':     0,  # 8
    'else_chg':     0,  # 9
    # (2)loop statement
    'for_add':      0,  # 10
    'for_del':      0,  # 11
    'for_chg':      0,  # 12
    'while_add':    0,  # 13
    'while_del':    0,  # 14
    'while_chg':    0,  # 15
    'do_add':       0,  # 16
    'do_del':       0,  # 17
    'do_chg':       0,  # 18
    # (3)control statement
    'break_add':    0,  # 19
    'break_del':    0,  # 20
    'break_chg':    0,  # 21
    'continue_add': 0,  # 22
    'continue_del': 0,  # 23
    'continue_chg': 0,  # 24
    'label_add':    0,  # 25
    'label_del':    0,  # 26
    'label_chg':    0,  # 27
    'switch_add':   0,  # 28
    'switch_del':   0,  # 29
    'switch_chg':   0,  # 30
    'case_add':     0,  # 31
    'case_del':     0,  # 32
    'case_chg':     0,  # 33
    'default_add':  0,  # 34
    'default_del':  0,  # 35
    'default_chg':  0,  # 36
    'assert_add':   0,  # 37
    'assert_del':   0,  # 38
    'assert_chg':   0,  # 39
    'return_add':   0,  # 40
    'return_del':   0,  # 41
    'return_chg':   0,  # 42
    # (4)try catch
    'try_add':      0,  # 43
    'try_del':      0,  # 44
    'try_chg':      0,  # 45
    'catch_add':    0,  # 46
    'catch_del':    0,  # 47
    'catch_chg':    0,  # 48
    'throw_add':    0,  # 49
    'throw_del':    0,  # 50
    'throw_chg':    0,  # 51
    'throws_add':   0,  # 52
    'throws_del':   0,  # 53
    'throws_chg':   0,  # 54
    'finally_add':  0,  # 55
    'finally_del':  0,  # 56
    'finally_chg':  0,  # 57
    # (5)specifier
    'final_add':    0,  # 58
    'final_del':    0,  # 59
    'final_chg':    0,  # 60
    'static_add':   0,  # 61
    'static_del':   0,  # 62
    'static_chg':   0,  # 63
    # -----perf metric-----#
    'synchronized_add': 0,  # 64
    'synchronized_del': 0,  # 65
    'synchronized_chg': 0,  # use the srcML tag directly (66)
    'condition_add':   0,  # 67
    'condition_del':   0,  # 68
    'condition_chg':   0,  # as a tag condition    (69)
    'loop_add':        0,  # 70
    'loop_del':        0,  # 71
    'loop_chg':        0,  # equal to the sum of 2 (72)
    'expVariable_add': 0,  # 73
    'expVariable_del': 0,  # 74
    'expVariable_chg': 0,  # using expensive variable, Tag <decl_stmt>, basic type --> class compound type 75
    'expParameter_add': 0,  # 76
    'expParameter_del': 0,  # 77
    'expParameter_chg': 0,  # expensive parameter, Tag parameter, basic type --> class compound type 78
    'externalCall_add': 0,  # 79
    'externalCall_del': 0,  # 80
    'externalCall_chg': 0   # external call, Tag call, add external call into the current commit (81)
}
metricSort = ['if_add', 'if_del', 'if_chg', 'elseif_add', 'elseif_del', 'elseif_chg', 'else_add', 'else_del', 'else_chg',
              'for_add', 'for_del', 'for_chg', 'while_add', 'while_del', 'while_chg', 'do_add', 'do_del', 'do_chg',
              'break_add', 'break_del', 'break_chg', 'continue_add', 'continue_del', 'continue_chg', 'label_add', 'label_del', 'label_chg',
              'switch_add', 'switch_del', 'switch_chg', 'case_add', 'case_del', 'case_chg', 'default_add', 'default_del', 'default_chg',
              'assert_add', 'assert_del', 'assert_chg', 'return_add', 'return_del', 'return_chg', 'try_add', 'try_del', 'try_chg',
              'catch_add', 'catch_del', 'catch_chg', 'throw_add', 'throw_del', 'throw_chg', 'throws_add', 'throws_del', 'throws_chg',
              'finally_add', 'finally_del', 'finally_chg','final_add','final_del','final_chg','static_add','static_del','static_chg',
              'synchronized_add', 'synchronized_del', 'synchronized_chg','condition_add','condition_del','condition_chg',
              'loop_add', 'loop_del', 'loop_chg','expVariable_add','expVariable_del','expVariable_chg',
              'expParameter_add', 'expParameter_del','expParameter_chg','externalCall_add','externalCall_del','externalCall_chg']


def extract_code_metric(args):
    """
        extract code entity metrics
        input: tuple
            child commit, parent commit, test, file:method...(change list)
        output: code entity metrics
            number of conditions
            number of loops
            number of label statement
            number of switchstatement
            number of assertstatement
            number of staticspecifier
            number of finalspecifier
        """
    runtime_path = os.getcwd()
    target_repo = args[0]
    #sh.cd(target_repo)
    os.chdir(target_repo)
    current_commit = args[1]
    parent_commit = args[2]

    class_methods = args[3]
    # class_methods = class_methods.split('#')

    checkout_cmd = "git checkout -f %s" % current_commit  # checkout to the child commit
    subprocess.getoutput(checkout_cmd)
    for class_method in class_methods:
        class_path = class_method['new_file_path']
        class_name = class_method['change_file_name']
        if class_path is None: # 不存在修改的新的路径 证明其被删除
            continue

        srcml_cmd = 'srcml %s -o %s/%s_cur.xml' % (class_path, srcml_dir, class_name)  # xml's name is cur+javaFile.xml
        subprocess.getoutput(srcml_cmd)

    checkout_cmd = "git checkout -f %s" % parent_commit  # checkout to the parent commit
    subprocess.getoutput(checkout_cmd)
    for class_method in class_methods:
        class_path = class_method['old_file_path']
        
        # print(class_path)
        if class_path is None or class_path=="":

            # print('HAVE Empty old path')
            class_name = class_method['change_file_name']
            # os.makedirs(target_path, exist_ok=True)
            # 目标文件的完整路径
            target_file = os.path.join(srcml_dir, class_name+'_par.xml')
            # 复制并重命名文件
            shutil.copy(srcml_template, target_file)
            continue
        class_name = class_path.split('/')[-1]
        srcml_cmd = 'srcml %s -o %s/%s_par.xml' % (class_path, srcml_dir, class_name)  # xml's name is par+javaFile.xml
        subprocess.getoutput(srcml_cmd)

    for metric in statement_conut:  # clear the dict
        statement_conut[metric] = 0
    # call extractCodeEntity.py to extract the code metrics
    #sh.cd(runtime_path)
    os.chdir(runtime_path)
    xml_diff_comparison(class_methods, statement_conut)

    code_entity_metrics = []
    for metric in metricSort:
        code_entity_metrics.append(statement_conut[metric])

    return code_entity_metrics


def xml_diff_comparison(class_methods, statement_conut):
    """
        compare two xml files
        input:
            javaMethodList: contain the java file name and the method name, i.e., ModificationStatement.java:addUpdates
        output:
            metrics dictionary: statementCount
        """
    diff_list = []  # store the difference between two method xml,every element is triple tuple [c1,c2,tag]

    reporter = lambda c1, c2, tag, reason, path: (diff_list.append([c1, c2, tag, reason, path]))  # lambda function is to get the output of difference
    all_file_hash=dict()
    # for class_method in class_methods:
    #     if class_method['new_file_path'] == "" or class_method['new_file_path'] is None:
    #         continue
    #     all_file_hash[class_method['new_file_path']]=class_method['old_file_path']
    for class_method in class_methods:#然后它使用 XPath 表达式提取与两个文件中的方法对应的 XML 节点，并将它们传递给 xml_compare() 函数以比较两个 XML 树。
        # print(class_path,old_class_path)
        class_path=class_method['new_file_path']
        if class_path is None or class_path=="":
            continue
        class_name = class_method['change_file_name']
        method = class_method['final_method_name']
        old_class_path=class_method['old_file_path']
        if old_class_path == class_path:
            # print class_name, method
            cur_xml_file_name = srcml_dir + class_name + '_cur.xml'
            par_xml_file_name = srcml_dir + class_name + '_par.xml'
        elif old_class_path=="" or old_class_path is None:
            cur_xml_file_name = srcml_dir + class_name + '_cur.xml'
            par_xml_file_name = srcml_dir + class_name + '_par.xml'
        else:
            cur_xml_file_name = srcml_dir + class_name + '_cur.xml'
            old_class_name = old_class_path.split('/')[-1]  
            par_xml_file_name = srcml_dir + old_class_name + '_par.xml'
        if cur_xml_file_name.endswith=="/_cur.xml" or par_xml_file_name.endswith == "/_par.xml":
            continue
        try:
            cur_tree = etree.parse(cur_xml_file_name)#并读取对应的XML文件
            par_tree = etree.parse(par_xml_file_name)
        except etree.XMLSyntaxError:
            print(cur_xml_file_name,par_xml_file_name,par_xml_file_name.endswith("/_par.xml"))
            continue
        cur_root = cur_tree.getroot()
        par_root = par_tree.getroot()
        xpath_method_setting = "//src:function[src:name='%s']" % method
        cur_method_xmls = cur_root.xpath(xpath_method_setting, namespaces=srcml_ns)  # get the first method
        par_method_xmls = par_root.xpath(xpath_method_setting, namespaces=srcml_ns)
        if len(cur_method_xmls) == 0 and len(par_method_xmls) == 0:
            continue
        elif len(cur_method_xmls) == 0 and len(par_method_xmls) != 0:
            cur_method_xml = None
            par_method_xml = par_method_xmls[0]
        elif len(cur_method_xmls) != 0 and len(par_method_xmls) == 0:
            cur_method_xml = cur_method_xmls[0]
            par_method_xml = None
        else:
            # print(class_method, class_name, method)
            cur_method_xml = cur_method_xmls[0]
            par_method_xml = par_method_xmls[0]
    # compare two method etree, rewrite the reporter, return the different two nodes and the tag or length(if length is different)
        xml_compare(par_method_xml, cur_method_xml, path="", reporter=reporter)
    # print diffList
    perf_metric_extraction(diff_list, statement_conut)# diff_list 中提取性能指标，并用结果更新 statement_count 字典

    statement_conut['loop_add'] = statement_conut['for_add']+statement_conut['while_add']+statement_conut['do_add']
    statement_conut['loop_del'] = statement_conut['for_del']+statement_conut['while_del']+statement_conut['do_del']
    statement_conut['loop_chg'] = statement_conut['for_chg']+statement_conut['while_chg']+statement_conut['do_chg']
