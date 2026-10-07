import re
import os
import subprocess


def extract_option_value():
    """
    extract config file' options and values
    :return:
    """

    find_config_file_cmd = 'find /Users/jinfu/Documents/workspace/Git/HiveCoreV3 -name "*.config"'
    config_files = subprocess.getoutput(find_config_file_cmd)

    config_files = config_files.split('\n')

    for config_file in config_files:
        with open(config_file, 'r') as f:
            for config_line in f:
                if "name=" in config_line and "value" in config_line:
                    pass


    # for workload in workload_type:
    #     buffer_log = ""
    #
    #     walks = os.walk(workload)
    #     for path, dir_list, file_list in walks:
    #         for file_name in file_list:
    #             print file_name
    #             path_file_name = os.path.join(path, file_name)
    #             with open(path_file_name, 'r') as f:
    #                 log_lines = f.readlines()
    #                 for log_line in log_lines:
    #                     if "#####" in log_line:
    #                         log_id = re.match(r'.*\[#####([0-9]+)#####\].*', log_line)
    #                         # file name : TEST-org.apache.cassandra.cql3.ViewTest.log
    #                         buffer_log += workload + ',' + log_id.group(1) + '\n'
    #
    #     with open("hadoop-load-test-event.csv", 'a') as f:
    #         f.write(buffer_log)
