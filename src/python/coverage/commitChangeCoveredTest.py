import json
import os
from src.python.metric.Constant import DATA_DIR

# method_coverage_file = '../../../data/file_func_covered_test.json'


def get_commit_change_methods(commit_change_file: str, method_coverage_file: str):#接受两个输入文件的路径。
    # commit changes
    commit_changes = open(commit_change_file).readlines()#读取 commit_change_file 的内容并将每一行存储在名为 commit_changes 的列表中
    # method covered by unit tests
    with open(method_coverage_file) as json_file:
        method_covered_unit_test_dict = json.load(json_file)#将json文件转化为一个python字典，该词典将每个源代码文件及其方法映射到涵盖这些方法的测试用例列表

    # tests that cover the changed methods dict
    tests_cover_methods_dict = {}
    commit = None
    parent_commit = None
    for commit_change in commit_changes:#遍历 commit_changes 中的每一行。
        commit = commit_change.split(',')[0]#提取提交哈希
        parent_commit = commit_change.split(',')[1]#提取父提交哈希

        file_path = commit_change.split(',')[2]#提取更改文件的文件路径
        changed_method_name = commit_change.split(',')[4]
        # print(changed_method_name.split('::'))
        # 直接提取最后一个
        changed_method_name = changed_method_name.split('::')[-1]#提取更改的方法的名称
        
        if file_path=='': # no file path
            continue
        # example
        # 'org.apache.hadoop:hadoop-hdfs:src/main/java/org/apache/hadoop/hdfs/server/namenode/NameNode.java'
        file_component_prefix = file_path.split('/src')[0].split('/')[-1]   # hadoop-hdfs
        file_temp_list=file_path.split(file_component_prefix)
        if len(file_temp_list)==2:
            file_component_suffix = file_temp_list[1][1:]  # src/main/java/org/apache/hadoop/hdfs/server/namenode/NameNode.java
        elif len(file_temp_list)==3:  # hadoop-common-project/hadoop-common/src/main/java/org/apache/hadoop/fs/permission/FsPermission.java
            file_component_suffix = file_temp_list[2][1:]
        else:
            raise ValueError("length of file_temp_list is neither 2 or 3")
        # construct file key
        file_component_prefix = "org.apache.hadoop:{}".format(file_component_prefix)  # org.apache.hadoop:hadoop-hdfs
        file_component_key = "{}:{}".format(file_component_prefix, file_component_suffix)#根据文件的路径和包名称的前缀为文件构造一个唯一键
#。它通过查找 method_covered_unit_test_dict 中的文件键来检查是否有任何测试覆盖该文件。如果没有测试，它会跳到下一个提交。否则，它会提取覆盖该文件的测试列表
        # get tests that cover the changed file
        if method_covered_unit_test_dict.get(file_component_key) is None:#跳过未出现在method_covered_unit_test_dict中的文件
            continue
        file_covered_tests_dict = method_covered_unit_test_dict[file_component_key]
        # iterate the methods in the changed file
        for method_name, covered_tests in file_covered_tests_dict.items():#对于文件中的每个方法，检查它是否与更改后的方法的名称相匹配。
            method_name = ''.join([i for i in method_name if not i.isdigit()])
            if method_name == changed_method_name:#如果是，它会遍历覆盖该方法的测试列表并提取测试用例的名称（忽略特定测试方法的名称）。
                # print('当前的:',method_name,file_covered_tests_dict)
                for covered_test in covered_tests:#根据文件路径和方法名称为更改的方法构造一个唯一键。
                    # remove the test case method name, keep the test
                    covered_test = covered_test.split('#')[0]
                    changed_path_method = "{}:{}".format(file_path, changed_method_name)
                    if tests_cover_methods_dict.get(covered_test) is None:#如果测试用例还不在字典中，它会为其创建一个新条目并使用当前方法键对其进行初始化。
                        tests_cover_methods_dict[covered_test] = [changed_path_method]
                    else:
                        tests_cover_methods_dict[covered_test].append(changed_path_method)#否则，它将当前方法键附加到测试用例已经覆盖的方法列表中。

    code_change_covered_test_file = os.path.join(DATA_DIR, "hadoop_code_change_covered_test.csv")
    with open(code_change_covered_test_file, 'w') as f:
        for covered_test, covered_change_methods in tests_cover_methods_dict.items():
            covered_change_methods = set(covered_change_methods)   # unique the covered methods
            covered_change_methods = '#'.join(covered_change_methods)
            f.write("{},{},{},{}\n".format(
                commit, parent_commit, covered_test, covered_change_methods)
            )#将结果写入输出文件，每一行包含提交哈希、父提交哈希、测试用例的名称以及测试用例更改和覆盖的方法列表

hadoop_code_change_file = os.path.join(DATA_DIR, "hadoop_code_change_java_cleaned.csv")
file_func_covered_test_file = os.path.join(DATA_DIR, "file_func_covered_test.json")
get_commit_change_methods(
    commit_change_file=hadoop_code_change_file, 
    method_coverage_file=file_func_covered_test_file
)
