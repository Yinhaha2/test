import subprocess
import os
from src.python.metric.Constant import DESIGNITE_TEMP_FILEPATH, DESIGNITE_PATH
import csv


# class_path mall-portal/src/main/java/com/macro/mall/portal/service/impl/UmsMemberCouponServiceImpl.java
def extract_cc_fan(class_path, new_or_old_file='new'):
    print(f'this CC is{new_or_old_file}')
    if class_path=="" or class_path is None:
        print("Complexity No find!",class_path+"_no find,because is "+new_or_old_file)
        # 如果没有找到匹配的行，返回None
        return None
    with open(os.path.join(DESIGNITE_TEMP_FILEPATH, 'typeMetrics.csv'), mode='r', encoding='utf-8') as file:
        reader = csv.DictReader(file)
        
        # 遍历CSV文件的每一行
        for row in reader:
            # 比较Package Name + Type Name（即类路径）是否匹配
            file_path = f"{row['Type Name']}"  # 拼接成完整的类路径
            # print(row)
            if file_path in class_path:
                # 提取WMC, FANIN, FANOUT
                wmc = row['WMC']
                fanin = row['FANIN']
                fanout = row['FANOUT']
                
                # 返回结果
                return wmc, fanin, fanout
    print("Complexity No find!",class_path)
    # 如果没有找到匹配的行，返回None
    return None

def extract_complexity(hadoop_repo,current_commit,parent_commit,class_methods):
    runtime_path = os.getcwd()
    #sh.cd(hadoop_repo)
    os.chdir(hadoop_repo)

    checkout_cmd = "git checkout -f %s" % current_commit  # checkout to the child commit
    subprocess.getoutput(checkout_cmd)
    
    wmc_sum=0
    fanin_sum=0
    fanout_sum=0
    
    all_change_class_set=set()
    all_old_class_set=set()
    
    for class_method in class_methods:
        if class_method['new_file_path'] is None or class_method['new_file_path']=="":
            continue
        all_change_class_set.add(class_method['new_file_path'])
        all_old_class_set.add(class_method['old_file_path'])
    
    for class_path in all_change_class_set:
        command = 'java -jar %s -i %s -o %s' % (
                DESIGNITE_PATH,
                os.path.join(hadoop_repo, '/'.join(class_path.split('/')[:-1])),
                DESIGNITE_TEMP_FILEPATH
            )  # 只使用当前文件夹会导致fin fout提取不完全
        subprocess.getoutput(command)
        res=extract_cc_fan(class_path)
        if res is None:
            print(class_path,'can not extract!')
            continue
        wmc, fanin, fanout=res
        wmc_sum+=int(wmc)
        fanin_sum+=int(fanin)
        fanout_sum+=int(fanout)

    checkout_cmd = "git checkout -f %s" % parent_commit  # checkout to the parent commit
    subprocess.getoutput(checkout_cmd)

    for class_path in all_old_class_set:
        command = 'java -jar %s -i %s -o %s' % (
                DESIGNITE_PATH,
                os.path.join(hadoop_repo, '/'.join(class_path.split('/')[:-1])),
                DESIGNITE_TEMP_FILEPATH
            )  # 只使用当前文件夹会导致fin fout提取不完全
        subprocess.getoutput(command)
        
        res=extract_cc_fan(class_path,new_or_old_file='old')
        if res is None:
            print(class_path,'can not extract!')
            continue
        wmc, fanin, fanout=res
        wmc_sum-=int(wmc)
        fanin_sum-=int(fanin)
        fanout_sum-=int(fanout)
    #sh.cd(runtime_path)
    os.chdir(runtime_path)
    return [wmc_sum,fanin_sum,fanout_sum]
    
