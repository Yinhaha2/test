#!/usr/bin/env python3
"""
BMK Commit Metric Extractor
用于为特定的commit_hash列表提取代码指标
"""

import os
import sys
import pandas as pd
import json
import subprocess
import math
from datetime import datetime
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[3]))

# 导入现有的常量配置，但不导入所有模块以避免依赖问题
try:
    from cpp.scripts.Constant import ns
except ImportError:
    # 如果导入失败，定义基本的命名空间
    ns = {"src": "http://www.srcML.org/srcML/src"}

class BMKCommitMetricExtractor:
    def __init__(self, mysql_repo_path, data_dir, output_dir):
        """
        初始化提取器
        
        Args:
            mysql_repo_path: MySQL服务器代码库路径
            data_dir: 数据目录路径
            output_dir: 输出目录路径
        """
        self.mysql_repo_path = mysql_repo_path
        self.data_dir = data_dir
        self.output_dir = output_dir
        self.current_dir = os.getcwd()
        
        # 确保输出目录存在
        os.makedirs(output_dir, exist_ok=True)
        
        # 日志文件
        self.log_file = os.path.join(output_dir, 'extraction_log.txt')
        
    def log(self, message):
        """记录日志"""
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        log_message = f"[{timestamp}] {message}"
        print(log_message)
        with open(self.log_file, 'a', encoding='utf-8') as f:
            f.write(log_message + '\n')
    
    def load_commit_list(self, commit_file):
        """从文件加载commit列表"""
        commits = []
        with open(commit_file, 'r') as f:
            for line in f:
                commit = line.strip()
                if commit:
                    commits.append(commit)
        return commits
    
    def check_commit_exists(self, commit_hash):
        """检查commit是否在仓库中存在"""
        try:
            os.chdir(self.mysql_repo_path)
            result = subprocess.run(['git', 'cat-file', '-e', commit_hash], 
                                  capture_output=True, text=True)
            return result.returncode == 0
        except Exception as e:
            self.log(f"Error checking commit {commit_hash}: {e}")
            return False
        finally:
            os.chdir(self.current_dir)
    
    def get_commit_info(self, commit_hash):
        """获取commit的基本信息"""
        try:
            os.chdir(self.mysql_repo_path)
            
            # 获取commit信息
            cmd = ['git', 'show', '--format=%H|%P|%an|%ae|%ad|%s', '--no-patch', commit_hash]
            result = subprocess.run(cmd, capture_output=True, text=True)
            
            if result.returncode != 0:
                return None
                
            info = result.stdout.strip().split('|')
            if len(info) >= 6:
                return {
                    'commit': info[0],
                    'parent_commit': info[1].split()[0] if info[1] else '',
                    'author': info[2],
                    'author_email': info[3],
                    'date': info[4],
                    'message': '|'.join(info[5:])
                }
        except Exception as e:
            self.log(f"Error getting commit info for {commit_hash}: {e}")
            return None
        finally:
            os.chdir(self.current_dir)
    
    def get_changed_files(self, commit_hash, parent_commit):
        """获取commit中修改的文件列表"""
        try:
            os.chdir(self.mysql_repo_path)
            
            if not parent_commit:
                # 如果没有父commit（可能是初始commit），使用空树
                cmd = ['git', 'diff', '--name-only', '4b825dc642cb6eb9a060e54bf8d69288fbee4904', commit_hash]
            else:
                cmd = ['git', 'diff', '--name-only', parent_commit, commit_hash]
            
            result = subprocess.run(cmd, capture_output=True, text=True)
            
            if result.returncode != 0:
                return []
                
            files = [f.strip() for f in result.stdout.strip().split('\n') if f.strip()]
            # 过滤出C/C++文件
            cpp_files = [f for f in files if f.endswith(('.c', '.cc', '.cpp', '.h', '.hpp'))]
            return cpp_files
            
        except Exception as e:
            self.log(f"Error getting changed files for {commit_hash}: {e}")
            return []
        finally:
            os.chdir(self.current_dir)
    
    def extract_basic_metrics(self, commit_hash, parent_commit, changed_files):
        """提取基础指标"""
        metrics = {
            'commit': commit_hash,
            'parent_commit': parent_commit,
            'impacted_test': '',  # 这个需要根据实际情况填写
            'NS': 0,  # Number of changed subsystems
            'ND': 0,  # Number of changed directories
            'NF': len(changed_files),  # Number of changed files
            'Entropy': 0,
            'LA': 0,  # Lines added
            'LD': 0,  # Lines deleted
            'LT': 0,  # Total lines
            'SOL': 0, # Source lines of code
            'NTM': 0, # Number of test methods (暂时设为0)
            'FN': len(changed_files), # File count (same as NF for now)
            'NDEV': 1, # Number of developers (simplified)
            'AGE': 0,
            'EXP': 0,
            'REXP': 0,
            'Complexity': 0,
            'FANIN': 0,
            'FANOUT': 0
        }
        
        # 计算NS (subsystems) 和 ND (directories)
        subsystems = set()
        directories = set()
        
        for file_path in changed_files:
            if '/' in file_path:
                directories.add(os.path.dirname(file_path))
                # 将顶级目录作为subsystem
                subsystems.add(file_path.split('/')[0])
        
        metrics['NS'] = len(subsystems)
        metrics['ND'] = len(directories)
        
        return metrics
    
    def extract_size_metrics(self, commit_hash, parent_commit, changed_files):
        """提取大小相关指标"""
        try:
            os.chdir(self.mysql_repo_path)
            
            total_added = 0
            total_deleted = 0
            
            for file_path in changed_files:
                try:
                    if not parent_commit:
                        # 新文件，所有行都是新增的
                        cmd = ['git', 'show', f'{commit_hash}:{file_path}']
                        result = subprocess.run(cmd, capture_output=True, text=True)
                        if result.returncode == 0:
                            lines = len(result.stdout.splitlines())
                            total_added += lines
                    else:
                        # 获取文件的diff统计
                        cmd = ['git', 'diff', '--numstat', parent_commit, commit_hash, '--', file_path]
                        result = subprocess.run(cmd, capture_output=True, text=True)
                        
                        if result.returncode == 0 and result.stdout.strip():
                            parts = result.stdout.strip().split('\t')
                            if len(parts) >= 2 and parts[0] != '-' and parts[1] != '-':
                                total_added += int(parts[0])
                                total_deleted += int(parts[1])
                except Exception as e:
                    self.log(f"Error processing file {file_path}: {e}")
                    continue
            
            return total_added, total_deleted, total_added + total_deleted
            
        except Exception as e:
            self.log(f"Error extracting size metrics for {commit_hash}: {e}")
            return 0, 0, 0
        finally:
            os.chdir(self.current_dir)
    
    def calculate_entropy(self, changed_files):
        """计算文件修改的熵值"""
        if not changed_files:
            return 0
        
        # 简化的熵计算：基于文件分布
        file_types = {}
        for file_path in changed_files:
            ext = os.path.splitext(file_path)[1]
            if ext in file_types:
                file_types[ext] += 1
            else:
                file_types[ext] = 1
        
        total_files = len(changed_files)
        entropy = 0
        
        for count in file_types.values():
            if count > 0:
                p = count / total_files
                entropy -= p * math.log2(p)
        
        return entropy
    
    def extract_commit_metrics(self, commit_hash):
        """为单个commit提取完整指标"""
        self.log(f"开始提取commit {commit_hash} 的指标...")
        
        # 检查commit是否存在
        if not self.check_commit_exists(commit_hash):
            self.log(f"Commit {commit_hash} 不存在于仓库中")
            return None
        
        # 获取commit信息
        commit_info = self.get_commit_info(commit_hash)
        if not commit_info:
            self.log(f"无法获取commit {commit_hash} 的信息")
            return None
        
        parent_commit = commit_info['parent_commit']
        
        # 获取修改的文件
        changed_files = self.get_changed_files(commit_hash, parent_commit)
        self.log(f"Commit {commit_hash} 修改了 {len(changed_files)} 个C/C++文件")
        
        # 提取基础指标
        metrics = self.extract_basic_metrics(commit_hash, parent_commit, changed_files)
        
        # 提取大小指标
        la, ld, lt = self.extract_size_metrics(commit_hash, parent_commit, changed_files)
        metrics['LA'] = la
        metrics['LD'] = ld
        metrics['LT'] = lt
        
        # 计算熵值
        metrics['Entropy'] = self.calculate_entropy(changed_files)
        
        # 获取commit时间戳 (AGE相关)
        try:
            os.chdir(self.mysql_repo_path)
            cmd = ['git', 'show', '-s', '--format=%ct', commit_hash]
            result = subprocess.run(cmd, capture_output=True, text=True)
            if result.returncode == 0:
                metrics['AGE'] = int(result.stdout.strip())
        except:
            pass
        finally:
            os.chdir(self.current_dir)
        
        # 初始化其他性能相关指标为0（可以后续扩展）
        perf_metrics = ['if_add', 'if_del', 'if_chg', 'elseif_add', 'elseif_del', 'elseif_chg',
                       'else_add', 'else_del', 'else_chg', 'for_add', 'for_del', 'for_chg',
                       'while_add', 'while_del', 'while_chg', 'do_add', 'do_del', 'do_chg',
                       'break_add', 'break_del', 'break_chg', 'continue_add', 'continue_del', 'continue_chg',
                       'label_add', 'label_del', 'label_chg', 'switch_add', 'switch_del', 'switch_chg',
                       'case_add', 'case_del', 'case_chg', 'default_add', 'default_del', 'default_chg',
                       'assert_add', 'assert_del', 'assert_chg', 'return_add', 'return_del', 'return_chg',
                       'try_add', 'try_del', 'try_chg', 'catch_add', 'catch_del', 'catch_chg',
                       'throw_add', 'throw_del', 'throw_chg', 'throws_add', 'throws_del', 'throws_chg',
                       'finally_add', 'finally_del', 'finally_chg', 'final_add', 'final_del', 'final_chg',
                       'static_add', 'static_del', 'static_chg', 'synchronized_add', 'synchronized_del', 'synchronized_chg',
                       'condition_add', 'condition_del', 'condition_chg', 'loop_add', 'loop_del', 'loop_chg',
                       'expVariable_add', 'expVariable_del', 'expVariable_chg', 'expParameter_add', 'expParameter_del', 'expParameter_chg',
                       'externalCall_add', 'externalCall_del', 'externalCall_chg']
        
        for metric in perf_metrics:
            metrics[metric] = 0
        
        self.log(f"成功提取commit {commit_hash} 的指标")
        return metrics
    
    def batch_extract(self, commit_list_file, output_file):
        """批量提取commit指标"""
        self.log("开始批量提取commit指标...")
        
        # 加载commit列表
        commits = self.load_commit_list(commit_list_file)
        self.log(f"需要处理 {len(commits)} 个commits")
        
        # 提取所有commit的指标
        all_metrics = []
        failed_commits = []
        
        for i, commit in enumerate(commits, 1):
            self.log(f"正在处理第 {i}/{len(commits)} 个commit: {commit}")
            
            try:
                metrics = self.extract_commit_metrics(commit)
                if metrics:
                    all_metrics.append(metrics)
                    self.log(f"✓ 成功处理commit {commit}")
                else:
                    failed_commits.append(commit)
                    self.log(f"✗ 处理commit {commit} 失败")
            except Exception as e:
                failed_commits.append(commit)
                self.log(f"✗ 处理commit {commit} 时发生异常: {e}")
        
        # 保存结果
        if all_metrics:
            # 转换为DataFrame并保存
            df = pd.DataFrame(all_metrics)
            
            # 确保列顺序与原始文件一致
            original_columns = ['commit', 'parent_commit', 'impacted_test', 'NS', 'ND', 'NF', 'Entropy', 
                              'LA', 'LD', 'SOL', 'NTM', 'FN', 'NDEV', 'AGE', 'EXP', 'REXP', 'Complexity', 'FANIN', 'FANOUT']
            
            # 添加性能指标列
            perf_columns = ['if_add', 'if_del', 'if_chg', 'elseif_add', 'elseif_del', 'elseif_chg',
                           'else_add', 'else_del', 'else_chg', 'for_add', 'for_del', 'for_chg',
                           'while_add', 'while_del', 'while_chg', 'do_add', 'do_del', 'do_chg',
                           'break_add', 'break_del', 'break_chg', 'continue_add', 'continue_del', 'continue_chg',
                           'label_add', 'label_del', 'label_chg', 'switch_add', 'switch_del', 'switch_chg',
                           'case_add', 'case_del', 'case_chg', 'default_add', 'default_del', 'default_chg',
                           'assert_add', 'assert_del', 'assert_chg', 'return_add', 'return_del', 'return_chg',
                           'try_add', 'try_del', 'try_chg', 'catch_add', 'catch_del', 'catch_chg',
                           'throw_add', 'throw_del', 'throw_chg', 'throws_add', 'throws_del', 'throws_chg',
                           'finally_add', 'finally_del', 'finally_chg', 'final_add', 'final_del', 'final_chg',
                           'static_add', 'static_del', 'static_chg', 'synchronized_add', 'synchronized_del', 'synchronized_chg',
                           'condition_add', 'condition_del', 'condition_chg', 'loop_add', 'loop_del', 'loop_chg',
                           'expVariable_add', 'expVariable_del', 'expVariable_chg', 'expParameter_add', 'expParameter_del', 'expParameter_chg',
                           'externalCall_add', 'externalCall_del', 'externalCall_chg']
            
            all_columns = original_columns + perf_columns
            
            # 确保所有列都存在
            for col in all_columns:
                if col not in df.columns:
                    df[col] = 0
            
            # 重新排序列
            df = df[all_columns]
            
            # 保存为CSV
            df.to_csv(output_file, index=False)
            self.log(f"✓ 成功保存 {len(all_metrics)} 个commit的指标到 {output_file}")
        
        # 保存失败的commit列表
        if failed_commits:
            failed_file = os.path.join(self.output_dir, 'failed_commits.txt')
            with open(failed_file, 'w') as f:
                for commit in failed_commits:
                    f.write(commit + '\n')
            self.log(f"✗ {len(failed_commits)} 个commits处理失败，列表保存到 {failed_file}")
        
        self.log("批量提取完成!")
        return len(all_metrics), len(failed_commits)


def main():
    """主函数"""
    import math
    
    # 配置路径
    mysql_repo_path = '/home/yzy/test/perfJIT/src/python/staticdetect/mysql-server'
    data_dir = '/home/yzy/test/perfJIT/data'
    output_dir = '/home/yzy/test/perfJIT/data/bmk_commit_metric'
    
    # 创建提取器
    extractor = BMKCommitMetricExtractor(mysql_repo_path, data_dir, output_dir)
    
    # 输入和输出文件
    commit_list_file = os.path.join(output_dir, 'missing_commits.txt')
    output_file = os.path.join(output_dir, 'bmk_commit_metrics.csv')
    
    if not os.path.exists(commit_list_file):
        print(f"错误: commit列表文件不存在: {commit_list_file}")
        return
    
    # 批量提取
    success_count, failed_count = extractor.batch_extract(commit_list_file, output_file)
    
    print(f"\n提取完成:")
    print(f"成功: {success_count} 个commits")
    print(f"失败: {failed_count} 个commits")
    print(f"结果保存到: {output_file}")


if __name__ == "__main__":
    main()
