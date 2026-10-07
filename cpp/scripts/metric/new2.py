import sh
import subprocess
import os

mysql_repo = '/home/zly/Desktop/mysql-server'

def extract_size(args):
    runtime_dir = os.getcwd()
    os.chdir(mysql_repo)

    current_commit = args[0]
    parent_commit = args[1]
    class_methods = args[2]
    class_methods = class_methods.split('#')

    add_lines = 0
    del_lines = 0
    new_lines = 0  # lines of code before change
    checkout_cmd = "git checkout %s" % current_commit  # checkout to the current commit, get the file path
    subprocess.getoutput(checkout_cmd)
    for class_method in class_methods:
        method_file = open(srcml_dir + 'method.xml', 'w')
        class_path = class_method.split(':')[0]
        class_name = class_path.split('/')[-1]
        method = class_method.split(':')[1].replace('\n', '')

        srcml_cmd = 'srcml %s -o %s/%s.xml' % (class_path, srcml_dir, class_name)  # xml's name is cur+javaFile.xml
        subprocess.getoutput(srcml_cmd)
        xml_file = srcml_dir + class_name + '.xml'
        cur_tree = etree.parse(xml_file)
        cur_root = cur_tree.getroot()
        xpath_method_setting = "//src:function[src:name='%s']" % method
        cur_method_xmls = cur_root.xpath(xpath_method_setting, namespaces=ns)   # get the first method
        if len(cur_method_xmls) == 0:
            continue
        cur_method_xml = cur_method_xmls[0]
        method_file.write(unitStart+etree.tostring(cur_method_xml)+unitEnd)  # need to add the <unit> and </unit>
        method_file.close()  # need to close the file
        srcml_transform_cmd = 'srcml %s/method.xml' % srcml_dir  # transform the function xml to function code
        function_code = subprocess.getoutput(srcml_transform_cmd)
        new_line = len(function_code.strip().split('\n'))
        new_lines += new_line
        function_name=function_code.split('\n')[0]
        # get the add and del from the same method between two commits
        diff_cmd = "git diff %s:%s %s:%s --function-context" % (parent_commit, class_path, current_commit, class_path)

        diff_output = subprocess.getoutput(diff_cmd)
        function_index = 0
        try:
            function_index = diff_output.index(function_name)  # find the function index in the diffOutput
        except ValueError as e:
            continue
        diff_function = diff_output[function_index:]
        diff_lines = diff_function.split('\n')
        left_parentheses = 0
        right_parentheses = 0
        add_line = 0
        del_line = 0
        for diff_line in diff_lines:
            if diff_line[0] == '-':
                del_line += 1
            elif diff_line[0] == '+':
                add_line += 1
            if '{' in diff_line:
                left_parentheses += 1
            elif '}' in diff_line:
                right_parentheses += 1
                if left_parentheses == right_parentheses:  # left Parentheses is equal to right Parentheses, function end
                    break
        if add_line == 0 and del_line == 0:
            add_line = 1
            del_line = 1
        add_lines += add_line
        del_lines += del_line
    os.chdir(runtime_dir)
    return [add_lines, del_lines, new_lines]

def extract_SOL(tuple):
    current_commit = tuple[0]#元组第一个成员是当前提交
    class_methods = tuple[1]#元组第二个成员是类方法
    class_methods = class_methods.split('#')

    runtime_dir = os.getcwd()#获取当前路径
    os.chdir(mysql_repo)#切换到目标路径
    checkout_cmd = "git checkout -f %s" % current_commit#强制转换到当前提交
    subprocess .getoutput(checkout_cmd)

    code_lines = 0

    for class_method in class_methods:
        class_path = class_method.split(':')[0]
        code_line_cmd = 'cloc %s | grep ^C' % class_path
        code_line_result = subprocess .getoutput(code_line_cmd)#计算给定目录或文件路径中用
        print(code_line_result )
        try:
            code_lines += int(code_line_result.split(' ')[-1])
        except ValueError as e:
            code_lines += 0
    number_methods = len(class_methods)
    os.chdir(runtime_dir)
    return [code_lines/number_methods, number_methods]#返回平均方法大小，方法数