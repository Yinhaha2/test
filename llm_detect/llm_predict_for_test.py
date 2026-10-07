import argparse
import json
import os
import subprocess
import time
import logging
from pathlib import Path
from tqdm import tqdm
import requests
from concurrent.futures import ThreadPoolExecutor, as_completed
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type
import threading

# 配置日志
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - [%(threadName)s] - %(message)s',
    handlers=[
        logging.FileHandler("commit_analysis_enhanced.log"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

class RetryableAPIError(Exception):
    """可重试的API错误"""
    pass

class CommitTooLargeError(Exception):
    """Commit内容过大错误"""
    pass

class CommitAnalyzerEnhanced:
    def __init__(self, max_workers=4, output_base_dir="commit_analysis_results"):
        """初始化增强版分析器
        
        Args:
            max_workers: 并发工作线程数，默认4
            output_base_dir: 输出基础目录
        """
        # 内网模型网关。ID、密钥和地址从环境变量读取，不要写进仓库。
        self.huawei_headers = {
            'X-HW-ID': os.environ.get('HW_APP_ID', ''),
            'X-HW-APPKEY': os.environ.get('HW_APPKEY', ''),
            'Content-Type': 'application/json',
        }
        
        # 支持的模型配置
        self.supported_models = {
            'Qwen-S-pro': os.environ.get('HW_QWEN_URL', ''),
            'DeepSeek-R1': os.environ.get('HW_DEEPSEEK_URL', ''),
        }
        
        self.default_model = 'Qwen-S-pro'
        self.max_workers = max_workers
        self.output_base_dir = output_base_dir
        
        # 内容限制配置
        self.MAX_FILES = 20  # 最大文件数
        self.MAX_LINES = 3000  # 最大行数
        self.MAX_TOKENS = 32000  # 最大token数（约128KB文本）
        
        # API超时配置
        self.API_TIMEOUT = 600  # 10分钟超时
        self.API_MAX_RETRIES = 3  # 最多重试3次
        
        # 线程安全的计数器
        self.lock = threading.Lock()
        self.processed_count = 0
        self.success_count = 0
        self.failed_count = 0
        self.skipped_count = 0
        
        # 创建输出目录
        os.makedirs(self.output_base_dir, exist_ok=True)
    
    def test_api_connection(self, model):
        """测试华为API是否可用"""
        if model not in self.supported_models:
            logger.error(f"不支持的模型: {model}. 支持的模型: {list(self.supported_models.keys())}")
            return False
        
        api_url = self.supported_models[model]
        
        test_data = {
            'model': model,
            'stream': False,
            'max_tokens': 50,
            'messages': [
                {
                    'role': 'user',
                    'content': '你好，这是一个API连接测试。',
                },
            ],
        }
        
        try:
            response = requests.post(
                api_url,
                headers=self.huawei_headers,
                json=test_data,
                timeout=30
            )
            
            if response.status_code == 200:
                logger.info(f"华为API连接测试成功，模型: {model}")
                return True
            else:
                logger.error(f"华为API连接测试失败，状态码: {response.status_code}, 响应: {response.text}")
                return False
                
        except Exception as e:
            logger.error(f"华为API连接测试异常: {str(e)}")
            return False
    
    def check_commit_size(self, repo_path, commit_id):
        """检查commit大小是否超过限制
        
        Returns:
            dict: {"valid": bool, "reason": str, "stats": dict}
        """
        try:
            # 获取变更文件数量
            files_cmd = ["git", "-C", repo_path, "diff-tree", "--no-commit-id", "--name-only", "-r", commit_id]
            process = subprocess.run(files_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, 
                                   text=True, encoding='utf-8')
            
            if process.returncode != 0:
                return {"valid": False, "reason": "无法获取变更文件列表", "stats": {}}
            
            changed_files = [f for f in process.stdout.strip().split('\n') if f]
            file_count = len(changed_files)
            
            # 检查文件数量
            if file_count > self.MAX_FILES:
                return {
                    "valid": False,
                    "reason": f"变更文件数量({file_count})超过限制({self.MAX_FILES})",
                    "stats": {"file_count": file_count}
                }
            
            # 获取变更行数
            stats_cmd = ["git", "-C", repo_path, "show", "--shortstat", commit_id]
            process = subprocess.run(stats_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   text=True, encoding='utf-8')
            
            if process.returncode == 0:
                stats_line = process.stdout.strip().split('\n')[-1]
                # 解析: "X files changed, Y insertions(+), Z deletions(-)"
                insertions = 0
                deletions = 0
                
                if 'insertion' in stats_line:
                    parts = stats_line.split(',')
                    for part in parts:
                        if 'insertion' in part:
                            insertions = int(part.strip().split()[0])
                        elif 'deletion' in part:
                            deletions = int(part.strip().split()[0])
                
                total_lines = insertions + deletions
                
                # 检查行数
                if total_lines > self.MAX_LINES:
                    return {
                        "valid": False,
                        "reason": f"变更行数({total_lines})超过限制({self.MAX_LINES})",
                        "stats": {
                            "file_count": file_count,
                            "insertions": insertions,
                            "deletions": deletions,
                            "total_lines": total_lines
                        }
                    }
            
            # 获取diff内容并估算token数
            diff_cmd = ["git", "-C", repo_path, "show", "--patch", commit_id]
            process = subprocess.run(diff_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   text=True, encoding='utf-8')
            
            if process.returncode == 0:
                diff_content = process.stdout
                # 粗略估算: 1 token ≈ 4 字符
                estimated_tokens = len(diff_content) // 4
                
                if estimated_tokens > self.MAX_TOKENS:
                    return {
                        "valid": False,
                        "reason": f"内容token数({estimated_tokens})超过限制({self.MAX_TOKENS})",
                        "stats": {
                            "file_count": file_count,
                            "estimated_tokens": estimated_tokens
                        }
                    }
            
            return {
                "valid": True,
                "reason": "通过大小检查",
                "stats": {
                    "file_count": file_count,
                    "insertions": insertions if 'insertions' in locals() else 0,
                    "deletions": deletions if 'deletions' in locals() else 0,
                    "total_lines": total_lines if 'total_lines' in locals() else 0
                }
            }
            
        except Exception as e:
            logger.error(f"检查commit大小时出错: {str(e)}")
            return {"valid": False, "reason": f"检查失败: {str(e)}", "stats": {}}
    
    def extract_commit_info(self, repo_path, commit_id):
        """从仓库中提取commit的详细信息"""
        if not (repo_path and commit_id):
            return None
        
        result = {
            "commit_id": commit_id,
            "repo_path": repo_path,
            "exists": False,
            "author": None,
            "author_email": None,
            "date": None,
            "timestamp": None,
            "message": None,
            "full_message": None,
            "changed_files": [],
            "stats": None,
            "diff": None,
            "error": None
        }
        
        try:
            # 确保是有效的Git仓库
            if not os.path.isdir(os.path.join(repo_path, ".git")):
                result["error"] = f"'{repo_path}' 不是一个有效的Git仓库"
                return result
            
            # 检查commit是否存在
            check_cmd = ["git", "-C", repo_path, "cat-file", "-e", commit_id]
            process = subprocess.run(check_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            
            if process.returncode != 0:
                result["error"] = f"Commit {commit_id} 不存在于仓库中"
                return result
            
            result["exists"] = True
            
            # 获取基本commit信息
            info_cmd = ["git", "-C", repo_path, "show", "-s", 
                       "--format=%an||||%ae||||%ad||||%at||||%s||||%B", commit_id]
            process = subprocess.run(info_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, 
                                   text=True, encoding='utf-8')
            
            if process.returncode == 0:
                parts = process.stdout.strip().split("||||", 5)
                if len(parts) >= 5:
                    result["author"] = parts[0]
                    result["author_email"] = parts[1]
                    result["date"] = parts[2]
                    try:
                        result["timestamp"] = int(parts[3])
                    except ValueError:
                        pass
                    result["message"] = parts[4]
                    if len(parts) > 5:
                        result["full_message"] = parts[5].strip()
            
            # 获取变更统计信息
            stats_cmd = ["git", "-C", repo_path, "show", "--stat", commit_id]
            process = subprocess.run(stats_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, 
                                   text=True, encoding='utf-8')
            
            if process.returncode == 0:
                result["stats"] = process.stdout
            
            # 获取变更文件列表和状态
            files_cmd = ["git", "-C", repo_path, "show", "--name-status", commit_id]
            process = subprocess.run(files_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, 
                                   text=True, encoding='utf-8')
            
            if process.returncode == 0:
                files = []
                for line in process.stdout.strip().split('\n'):
                    if line and not line.startswith('commit '):
                        parts = line.split('\t')
                        if len(parts) >= 2:
                            status = parts[0]
                            if status.startswith('R') or status.startswith('C'):
                                if len(parts) >= 3:
                                    files.append({
                                        "status": status,
                                        "old_file": parts[1],
                                        "new_file": parts[2]
                                    })
                            else:
                                files.append({
                                    "status": status,
                                    "file": parts[1]
                                })
                
                result["changed_files"] = files
            
            # 获取完整的diff
            diff_cmd = ["git", "-C", repo_path, "show", "--patch", commit_id]
            process = subprocess.run(diff_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, 
                                   text=True, encoding='utf-8')
            
            if process.returncode == 0:
                result["diff"] = process.stdout
            
            return result
            
        except Exception as e:
            result["error"] = str(e)
            logger.error(f"提取commit信息时出错: {str(e)}")
            return result
    
    def build_analysis_prompt(self, commit_info, base_prompt):
        """构建用于大模型分析的prompt"""
        if not commit_info or not commit_info.get("exists", False):
            return None
        
        context = f"""
仓库路径: {commit_info.get('repo_path', '未知')}
Commit ID: {commit_info.get('commit_id', '未知')}
作者: {commit_info.get('author', '未知')} <{commit_info.get('author_email', '未知')}>
提交时间: {commit_info.get('date', '未知')}
提交信息: {commit_info.get('message', '未知')}

"""
        
        if commit_info.get('full_message'):
            context += f"完整提交信息:\n{commit_info.get('full_message')}\n\n"
        
        context += "变更文件:\n"
        for file_entry in commit_info.get("changed_files", []):
            if file_entry.get("status") in ["R", "C"]:
                context += f"- [{file_entry.get('status')}] {file_entry.get('old_file')} -> {file_entry.get('new_file')}\n"
            else:
                status_desc = {
                    "A": "新增",
                    "M": "修改", 
                    "D": "删除"
                }.get(file_entry.get('status', ''), file_entry.get('status', ''))
                context += f"- [{status_desc}] {file_entry.get('file')}\n"
        
        if commit_info.get('stats'):
            context += f"\n变更统计:\n{commit_info.get('stats')}\n"
        
        if commit_info.get('diff'):
            context += f"\n代码变更详情:\n```diff\n{commit_info.get('diff')}\n```\n"
        
        full_prompt = base_prompt + "\n\n" + context
        return full_prompt
    
    @retry(
        retry=retry_if_exception_type(RetryableAPIError),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=2, min=4, max=30),
        reraise=True
    )
    def _call_huawei_api_with_retry(self, api_url, request_data):
        """带重试机制的API调用"""
        try:
            response = requests.post(
                api_url,
                headers=self.huawei_headers,
                json=request_data,
                timeout=self.API_TIMEOUT
            )
            
            if response.status_code == 200:
                return response.json()
            elif response.status_code == 429:
                # 速率限制，可重试
                logger.warning(f"触发速率限制(429)，等待后重试")
                raise RetryableAPIError(f"速率限制: {response.status_code}")
            elif response.status_code >= 500:
                # 服务器错误，可重试
                logger.warning(f"服务器错误({response.status_code})，将重试")
                raise RetryableAPIError(f"服务器错误: {response.status_code}")
            else:
                # 其他错误，不重试
                error_msg = f"API请求失败: {response.status_code}, {response.text}"
                logger.error(error_msg)
                raise Exception(error_msg)
                
        except requests.Timeout:
            logger.warning("请求超时，将重试")
            raise RetryableAPIError("请求超时")
        except requests.ConnectionError as e:
            logger.warning(f"网络连接失败: {e}，将重试")
            raise RetryableAPIError(f"网络连接失败: {e}")
    
    def analyze_with_huawei_api(self, commit_info, base_prompt, model):
        """使用华为API分析commit"""
        if model not in self.supported_models:
            raise ValueError(f"不支持的模型: {model}. 支持的模型: {list(self.supported_models.keys())}")
        
        full_prompt = self.build_analysis_prompt(commit_info, base_prompt)
        if not full_prompt:
            return {"error": "无法构建分析prompt", "successful": False}
        
        api_url = self.supported_models[model]
        
        request_data = {
            'model': model,
            'stream': False,
            'max_tokens': 2000,
            'messages': [
                {
                    'role': 'system',
                    'content': '你是一个软件工程中的性能问题分析专家，尤其擅长Linux内核的性能问题分析和研究。'
                },
                {
                    'role': 'user',
                    'content': full_prompt,
                },
            ],
        }
        
        try:
            response_data = self._call_huawei_api_with_retry(api_url, request_data)
            
            if 'choices' in response_data and len(response_data['choices']) > 0:
                analysis = response_data['choices'][0]['message']['content']
                
                result = {
                    "analysis": analysis,
                    "successful": True
                }
                
                if 'usage' in response_data:
                    result["token_usage"] = {
                        "prompt_tokens": response_data['usage'].get('prompt_tokens', 0),
                        "completion_tokens": response_data['usage'].get('completion_tokens', 0),
                        "total_tokens": response_data['usage'].get('total_tokens', 0)
                    }
                
                return result
            else:
                return {"error": "API响应格式异常", "successful": False}
                
        except Exception as e:
            logger.error(f"华为API调用最终失败: {str(e)}")
            return {"error": str(e), "successful": False, "exception_type": type(e).__name__}
    
    def analyze_with_ollama(self, commit_info, base_prompt, model="qwen2.5:32b", 
                           ollama_url="http://localhost:11434"):
        """使用Ollama分析commit"""
        full_prompt = self.build_analysis_prompt(commit_info, base_prompt)
        if not full_prompt:
            return {"error": "无法构建分析prompt", "successful": False}
        
        try:
            response = requests.post(
                f"{ollama_url}/api/generate",
                json={
                    "model": model,
                    "prompt": full_prompt,
                    "stream": False,
                    "temperature": 0.001
                },
                timeout=self.API_TIMEOUT
            )
            
            if response.status_code == 200:
                result = response.json()
                analysis = result.get("response", "无分析结果")
                return {
                    "analysis": analysis,
                    "successful": True
                }
            else:
                return {
                    "error": f"Ollama API请求失败: {response.status_code}",
                    "successful": False
                }
                
        except Exception as e:
            logger.error(f"Ollama API调用失败: {str(e)}")
            return {"error": str(e), "successful": False, "exception_type": type(e).__name__}
    
    def analyze_single_commit(self, repo_path, commit_id, base_prompt, output_dir,
                            use_huawei=True, model=None, ollama_url="http://localhost:11434"):
        """分析单个commit"""
        if model is None:
            model = self.default_model if use_huawei else "qwen2.5:32b"
        
        repo_name = os.path.basename(repo_path)
        
        try:
            # 1. 检查commit大小
            size_check = self.check_commit_size(repo_path, commit_id)
            
            if not size_check["valid"]:
                with self.lock:
                    self.skipped_count += 1
                
                logger.warning(f"⚠️ Commit {commit_id[:8]} 被跳过: {size_check['reason']}")
                
                # 保存跳过记录
                skip_file = os.path.join(output_dir, f"skipped_{repo_name}_{commit_id[:8]}.json")
                with open(skip_file, 'w', encoding='utf-8') as f:
                    json.dump({
                        "commit_id": commit_id,
                        "repo_path": repo_path,
                        "repo_name": repo_name,
                        "status": "skipped",
                        "reason": size_check["reason"],
                        "stats": size_check["stats"],
                        "timestamp": time.strftime('%Y-%m-%d %H:%M:%S')
                    }, f, ensure_ascii=False, indent=2)
                
                return {
                    "commit_id": commit_id,
                    "repo_path": repo_path,
                    "repo_name": repo_name,
                    "successful": False,
                    "status": "skipped",
                    "reason": size_check["reason"],
                    "stats": size_check["stats"]
                }
            
            # 2. 提取commit信息
            commit_info = self.extract_commit_info(repo_path, commit_id)
            
            if not commit_info or not commit_info.get("exists", False):
                error_msg = commit_info.get("error", "无法提取commit信息") if commit_info else "无法提取commit信息"
                
                with self.lock:
                    self.failed_count += 1
                
                logger.error(f"❌ Commit {commit_id[:8]} 分析失败: {error_msg}")
                
                return {
                    "commit_id": commit_id,
                    "repo_path": repo_path,
                    "repo_name": repo_name,
                    "successful": False,
                    "status": "failed",
                    "error": error_msg
                }
            
            # 3. 调用API分析
            if use_huawei:
                analysis_result = self.analyze_with_huawei_api(commit_info, base_prompt, model)
            else:
                analysis_result = self.analyze_with_ollama(commit_info, base_prompt, model, ollama_url)
            
            # 4. 处理结果
            if analysis_result.get("successful", False):
                with self.lock:
                    self.success_count += 1
                
                # 保存分析结果
                output_file = os.path.join(output_dir, f"commit_analysis_{repo_name}_{commit_id[:8]}.md")
                
                with open(output_file, 'w', encoding='utf-8') as f:
                    f.write(f"# Commit 分析报告\n\n")
                    f.write(f"**仓库**: {repo_name}\n")
                    f.write(f"**仓库路径**: {repo_path}\n")
                    f.write(f"**Commit ID**: {commit_id}\n")
                    f.write(f"**作者**: {commit_info.get('author', '未知')} <{commit_info.get('author_email', '未知')}>\n")
                    f.write(f"**提交时间**: {commit_info.get('date', '未知')}\n")
                    f.write(f"**分析时间**: {time.strftime('%Y-%m-%d %H:%M:%S')}\n")
                    f.write(f"**使用模型**: {model}\n")
                    
                    if size_check.get("stats"):
                        stats = size_check["stats"]
                        f.write(f"**变更统计**: {stats.get('file_count', 0)} 文件, "
                               f"{stats.get('total_lines', 0)} 行 "
                               f"(+{stats.get('insertions', 0)}/-{stats.get('deletions', 0)})\n")
                    
                    f.write(f"\n## 分析结果\n\n")
                    f.write(analysis_result["analysis"])
                
                result = {
                    "commit_id": commit_id,
                    "repo_path": repo_path,
                    "repo_name": repo_name,
                    "output_file": output_file,
                    "successful": True,
                    "status": "success",
                    "model": model,
                    "size_stats": size_check.get("stats", {})
                }
                
                if "token_usage" in analysis_result:
                    result["token_usage"] = analysis_result["token_usage"]
                
                logger.info(f"✅ Commit {commit_id[:8]} 分析完成")
                return result
            else:
                with self.lock:
                    self.failed_count += 1
                
                error_msg = analysis_result.get("error", "分析失败")
                exception_type = analysis_result.get("exception_type", "Unknown")
                
                logger.error(f"❌ Commit {commit_id[:8]} 分析失败: {error_msg}")
                
                # 保存错误报告
                error_file = os.path.join(output_dir, f"error_{repo_name}_{commit_id[:8]}.json")
                with open(error_file, 'w', encoding='utf-8') as f:
                    json.dump({
                        "commit_id": commit_id,
                        "repo_path": repo_path,
                        "repo_name": repo_name,
                        "status": "failed",
                        "error": error_msg,
                        "exception_type": exception_type,
                        "commit_info": {
                            "author": commit_info.get('author'),
                            "date": commit_info.get('date'),
                            "message": commit_info.get('message')
                        },
                        "timestamp": time.strftime('%Y-%m-%d %H:%M:%S')
                    }, f, ensure_ascii=False, indent=2)
                
                return {
                    "commit_id": commit_id,
                    "repo_path": repo_path,
                    "repo_name": repo_name,
                    "successful": False,
                    "status": "failed",
                    "error": error_msg,
                    "exception_type": exception_type,
                    "error_file": error_file
                }
        
        except Exception as e:
            with self.lock:
                self.failed_count += 1
            
            logger.error(f"❌ 处理 commit {commit_id[:8]} 时发生未预期异常: {str(e)}")
            
            return {
                "commit_id": commit_id,
                "repo_path": repo_path,
                "repo_name": repo_name,
                "successful": False,
                "status": "exception",
                "error": str(e),
                "exception_type": type(e).__name__
            }
        finally:
            with self.lock:
                self.processed_count += 1
    
    def analyze_repo_commits(self, repo_path, commit_count, prompt_file, 
                           use_huawei=True, model=None, ollama_url="http://localhost:11434",
                           branch="HEAD", skip_merges=False):
        """分析单个仓库的最近N个commits
        
        Args:
            repo_path: 仓库路径
            commit_count: 要分析的commit数量
            prompt_file: prompt文件路径
            use_huawei: 是否使用华为API
            model: 模型名称
            ollama_url: Ollama服务URL
            branch: 分支名
            skip_merges: 是否跳过合并提交
        
        Returns:
            dict: 分析结果摘要
        """
        if model is None:
            model = self.default_model if use_huawei else "qwen2.5:32b"
        
        # 验证是否为Git仓库
        if not os.path.isdir(os.path.join(repo_path, ".git")):
            logger.error(f"'{repo_path}' 不是一个有效的Git仓库")
            return {
                "repo_path": repo_path,
                "status": "error",
                "error": "不是有效的Git仓库"
            }
        
        # 读取prompt
        try:
            with open(prompt_file, 'r', encoding='utf-8') as f:
                base_prompt = f.read()
        except Exception as e:
            logger.error(f"读取prompt文件失败: {e}")
            return {
                "repo_path": repo_path,
                "status": "error",
                "error": f"读取prompt文件失败: {e}"
            }
        
        # 获取commits
        commit_list = get_recent_commits(repo_path, commit_count, branch, skip_merges)
        
        if not commit_list:
            logger.warning(f"仓库 {repo_path} 未找到commits")
            return {
                "repo_path": repo_path,
                "status": "warning",
                "error": "未找到commits"
            }
        
        repo_name = os.path.basename(repo_path)
        output_dir = os.path.join(self.output_base_dir, repo_name)
        os.makedirs(output_dir, exist_ok=True)
        
        logger.info(f"📊 开始分析仓库: {repo_name}, 共 {len(commit_list)} 个commits")
        
        # API连接测试
        if use_huawei:
            logger.info(f"测试华为API连接，模型: {model}")
            if not self.test_api_connection(model):
                logger.error("华为API连接测试失败")
                return {
                    "repo_path": repo_path,
                    "repo_name": repo_name,
                    "status": "error",
                    "error": "华为API连接测试失败"
                }
        
        # 重置计数器
        with self.lock:
            self.processed_count = 0
            self.success_count = 0
            self.failed_count = 0
            self.skipped_count = 0
        
        results = []
        start_time = time.time()
        
        # 并发处理
        with ThreadPoolExecutor(max_workers=self.max_workers) as executor:
            future_to_commit = {
                executor.submit(
                    self.analyze_single_commit,
                    repo_path,
                    commit_id,
                    base_prompt,
                    output_dir,
                    use_huawei,
                    model,
                    ollama_url
                ): commit_id for commit_id in commit_list
            }
            
            # 使用tqdm显示进度
            with tqdm(total=len(commit_list), desc=f"分析 {repo_name}", unit="commit") as pbar:
                for future in as_completed(future_to_commit):
                    commit_id = future_to_commit[future]
                    try:
                        result = future.result()
                        results.append(result)
                    except Exception as e:
                        logger.error(f"处理commit {commit_id[:8]} 的future时出错: {e}")
                        results.append({
                            "commit_id": commit_id,
                            "repo_path": repo_path,
                            "repo_name": repo_name,
                            "successful": False,
                            "status": "exception",
                            "error": str(e),
                            "exception_type": type(e).__name__
                        })
                    finally:
                        pbar.update(1)
        
        end_time = time.time()
        duration = end_time - start_time
        
        # 生成摘要
        summary = {
            "repo_path": repo_path,
            "repo_name": repo_name,
            "branch": branch,
            "分析时间": time.strftime('%Y-%m-%d %H:%M:%S'),
            "耗时(秒)": round(duration, 2),
            "使用模型": model,
            "分析方式": "华为API" if use_huawei else "Ollama",
            "并发数": self.max_workers,
            "总commit数": len(commit_list),
            "成功数量": self.success_count,
            "失败数量": self.failed_count,
            "跳过数量": self.skipped_count,
            "处理数量": self.processed_count,
            "详细结果": results
        }
        
        # 计算token使用
        if use_huawei:
            total_tokens = sum(r.get("token_usage", {}).get("total_tokens", 0) 
                             for r in results if r.get("token_usage"))
            if total_tokens > 0:
                summary["总Token使用量"] = total_tokens
        
        # 保存摘要
        summary_file = os.path.join(output_dir, f"summary_{repo_name}.json")
        with open(summary_file, 'w', encoding='utf-8') as f:
            json.dump(summary, f, ensure_ascii=False, indent=2)
        
        logger.info(f"✅ 仓库 {repo_name} 分析完成! "
                   f"成功: {self.success_count}, 失败: {self.failed_count}, 跳过: {self.skipped_count}")
        logger.info(f"摘要保存到: {summary_file}")
        
        return summary
    
    def analyze_multiple_repos(self, parent_dir, commit_count, prompt_file,
                              use_huawei=True, model=None, ollama_url="http://localhost:11434",
                              branch="HEAD", skip_merges=False):
        """分析包含多个Git仓库的父目录
        
        Args:
            parent_dir: 包含多个Git仓库的父目录
            commit_count: 每个仓库分析的commit数量
            prompt_file: prompt文件路径
            其他参数同 analyze_repo_commits
        
        Returns:
            dict: 总体分析结果
        """
        if not os.path.isdir(parent_dir):
            logger.error(f"目录不存在: {parent_dir}")
            return {
                "status": "error",
                "error": "目录不存在"
            }
        
        # 查找所有Git仓库
        git_repos = []
        for item in os.listdir(parent_dir):
            item_path = os.path.join(parent_dir, item)
            if os.path.isdir(item_path) and os.path.isdir(os.path.join(item_path, ".git")):
                git_repos.append(item_path)
        
        if not git_repos:
            logger.warning(f"在 {parent_dir} 中未找到Git仓库")
            return {
                "parent_dir": parent_dir,
                "status": "warning",
                "error": "未找到Git仓库"
            }
        
        logger.info(f"🔍 在 {parent_dir} 中找到 {len(git_repos)} 个Git仓库")
        
        all_results = []
        start_time = time.time()
        
        for repo_path in git_repos:
            logger.info(f"\n{'='*60}")
            logger.info(f"开始处理仓库: {os.path.basename(repo_path)}")
            logger.info(f"{'='*60}")
            
            try:
                result = self.analyze_repo_commits(
                    repo_path=repo_path,
                    commit_count=commit_count,
                    prompt_file=prompt_file,
                    use_huawei=use_huawei,
                    model=model,
                    ollama_url=ollama_url,
                    branch=branch,
                    skip_merges=skip_merges
                )
                all_results.append(result)
                
                # 仓库之间添加延迟
                time.sleep(2)
                
            except Exception as e:
                logger.error(f"处理仓库 {repo_path} 时出错: {e}")
                all_results.append({
                    "repo_path": repo_path,
                    "repo_name": os.path.basename(repo_path),
                    "status": "exception",
                    "error": str(e),
                    "exception_type": type(e).__name__
                })
        
        end_time = time.time()
        total_duration = end_time - start_time
        
        # 生成总体摘要
        total_summary = {
            "parent_dir": parent_dir,
            "分析时间": time.strftime('%Y-%m-%d %H:%M:%S'),
            "总耗时(秒)": round(total_duration, 2),
            "总耗时(分钟)": round(total_duration / 60, 2),
            "使用模型": model or (self.default_model if use_huawei else "qwen2.5:32b"),
            "分析方式": "华为API" if use_huawei else "Ollama",
            "并发数": self.max_workers,
            "每仓库commit数": commit_count,
            "仓库总数": len(git_repos),
            "成功仓库数": sum(1 for r in all_results if r.get("status") != "error"),
            "失败仓库数": sum(1 for r in all_results if r.get("status") == "error"),
            "总成功commit数": sum(r.get("成功数量", 0) for r in all_results),
            "总失败commit数": sum(r.get("失败数量", 0) for r in all_results),
            "总跳过commit数": sum(r.get("跳过数量", 0) for r in all_results),
            "仓库详细结果": all_results
        }
        
        # 保存总体摘要
        summary_file = os.path.join(self.output_base_dir, "total_summary.json")
        with open(summary_file, 'w', encoding='utf-8') as f:
            json.dump(total_summary, f, ensure_ascii=False, indent=2)
        
        logger.info(f"\n{'='*60}")
        logger.info(f"🎉 全部分析完成!")
        logger.info(f"总耗时: {round(total_duration / 60, 2)} 分钟")
        logger.info(f"成功仓库: {total_summary['成功仓库数']}/{total_summary['仓库总数']}")
        logger.info(f"成功commits: {total_summary['总成功commit数']}")
        logger.info(f"失败commits: {total_summary['总失败commit数']}")
        logger.info(f"跳过commits: {total_summary['总跳过commit数']}")
        logger.info(f"总摘要保存到: {summary_file}")
        logger.info(f"{'='*60}")
        
        return total_summary

def get_recent_commits(repo_path, count, branch="HEAD", skip_merges=False):
    """获取仓库中最近的N个commit ID"""
    try:
        if not os.path.isdir(os.path.join(repo_path, ".git")):
            logger.error(f"'{repo_path}' 不是一个有效的Git仓库")
            return []
        
        cmd = ["git", "-C", repo_path, "log", "--format=%H", f"-{count}", branch]
        
        if skip_merges:
            cmd.append("--no-merges")
        
        process = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, 
                               text=True, encoding='utf-8')
        
        if process.returncode != 0:
            logger.error(f"获取commit列表失败: {process.stderr}")
            return []
        
        commit_ids = [line.strip() for line in process.stdout.strip().split('\n') if line.strip()]
        return commit_ids
    except Exception as e:
        logger.error(f"获取最近commits时出错: {str(e)}")
        return []

def main():
    parser = argparse.ArgumentParser(
        description="Git Commit 性能问题分析工具 (增强版)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
使用示例:
  # 分析单个commit
  python llm_predict_enhanced.py single --repo-path /path/to/repo --commit-id abc123 --prompt-file prompt.txt
  
  # 分析单个仓库的最近500个commits
  python llm_predict_enhanced.py repo --repo-path /path/to/repo --prompt-file prompt.txt
  
  # 分析文件夹下所有仓库的最近500个commits
  python llm_predict_enhanced.py multi --parent-dir /path/to/repos --prompt-file prompt.txt
  
  # 自定义参数
  python llm_predict_enhanced.py repo --repo-path /path/to/repo --prompt-file prompt.txt \\
      --count 1000 --workers 8 --output-dir my_results --model DeepSeek-R1
        """
    )
    
    # 全局参数
    parser.add_argument("--prompt-file", type=str, required=True, help="分析prompt文件路径")
    parser.add_argument("--output-dir", type=str, default="commit_analysis_results", 
                       help="输出目录 (默认: commit_analysis_results)")
    parser.add_argument("--model", type=str, 
                       help="使用的模型名称 (华为API: Qwen-S-pro(默认), DeepSeek-R1; Ollama: qwen2.5:32b等)")
    parser.add_argument("--use-ollama", action="store_true", help="使用Ollama而不是华为API")
    parser.add_argument("--ollama-url", type=str, default="http://localhost:11434", 
                       help="Ollama服务URL")
    parser.add_argument("--workers", type=int, default=4, 
                       help="并发工作线程数 (默认: 4)")
    
    # 子命令
    subparsers = parser.add_subparsers(dest="mode", help="分析模式")
    
    # 单个commit分析
    single_parser = subparsers.add_parser("single", help="分析单个commit")
    single_parser.add_argument("--repo-path", type=str, required=True, help="Git仓库路径")
    single_parser.add_argument("--commit-id", type=str, required=True, help="要分析的commit ID")
    
    # 单个仓库分析
    repo_parser = subparsers.add_parser("repo", help="分析单个仓库的最近N个commits")
    repo_parser.add_argument("--repo-path", type=str, required=True, help="Git仓库路径")
    repo_parser.add_argument("--count", type=int, default=500, 
                            help="要分析的最近commit数量 (默认: 500)")
    repo_parser.add_argument("--branch", type=str, default="HEAD", 
                            help="分析的分支 (默认: HEAD)")
    repo_parser.add_argument("--skip-merges", action="store_true", help="跳过合并提交")
    
    # 多仓库分析
    multi_parser = subparsers.add_parser("multi", help="分析文件夹下所有Git仓库")
    multi_parser.add_argument("--parent-dir", type=str, required=True, 
                             help="包含多个Git仓库的父目录")
    multi_parser.add_argument("--count", type=int, default=500,
                             help="每个仓库分析的commit数量 (默认: 500)")
    multi_parser.add_argument("--branch", type=str, default="HEAD",
                             help="分析的分支 (默认: HEAD)")
    multi_parser.add_argument("--skip-merges", action="store_true", help="跳过合并提交")
    
    # API测试
    test_parser = subparsers.add_parser("test", help="测试API连接")
    test_parser.add_argument("--test-model", type=str, help="要测试的模型")
    
    args = parser.parse_args()
    
    if not args.mode:
        parser.print_help()
        return
    
    # 创建分析器
    analyzer = CommitAnalyzerEnhanced(
        max_workers=args.workers,
        output_base_dir=args.output_dir
    )
    
    # API测试模式
    if args.mode == "test":
        test_model = args.test_model or analyzer.default_model
        print(f"正在测试华为API连接，模型: {test_model}")
        
        if analyzer.test_api_connection(test_model):
            print(f"✅ 华为API连接测试成功! 模型 {test_model} 可用")
        else:
            print(f"❌ 华为API连接测试失败! 模型 {test_model} 不可用")
        return
    
    # 检查prompt文件
    if not os.path.exists(args.prompt_file):
        logger.error(f"Prompt文件不存在: {args.prompt_file}")
        print(f"错误: Prompt文件不存在: {args.prompt_file}")
        return
    
    # 单个commit分析
    if args.mode == "single":
        print(f"开始分析单个commit: {args.commit_id}")
        
        with open(args.prompt_file, 'r', encoding='utf-8') as f:
            base_prompt = f.read()
        
        repo_name = os.path.basename(args.repo_path)
        output_dir = os.path.join(args.output_dir, repo_name)
        os.makedirs(output_dir, exist_ok=True)
        
        result = analyzer.analyze_single_commit(
            repo_path=args.repo_path,
            commit_id=args.commit_id,
            base_prompt=base_prompt,
            output_dir=output_dir,
            use_huawei=not args.use_ollama,
            model=args.model,
            ollama_url=args.ollama_url
        )
        
        if result.get("successful", False):
            print(f"✅ 分析成功! 结果保存到: {result['output_file']}")
        elif result.get("status") == "skipped":
            print(f"⚠️ Commit被跳过: {result['reason']}")
        else:
            print(f"❌ 分析失败: {result.get('error', '未知错误')}")
    
    # 单个仓库分析
    elif args.mode == "repo":
        print(f"开始分析仓库: {args.repo_path}")
        print(f"分析最近 {args.count} 个commits")
        print(f"并发数: {args.workers}")
        
        result = analyzer.analyze_repo_commits(
            repo_path=args.repo_path,
            commit_count=args.count,
            prompt_file=args.prompt_file,
            use_huawei=not args.use_ollama,
            model=args.model,
            ollama_url=args.ollama_url,
            branch=args.branch,
            skip_merges=args.skip_merges
        )
        
        if result.get("status") != "error":
            print(f"\n✅ 分析完成!")
            print(f"成功: {result.get('成功数量', 0)}")
            print(f"失败: {result.get('失败数量', 0)}")
            print(f"跳过: {result.get('跳过数量', 0)}")
        else:
            print(f"❌ 分析失败: {result.get('error', '未知错误')}")
    
    # 多仓库分析
    elif args.mode == "multi":
        print(f"开始分析目录下的所有仓库: {args.parent_dir}")
        print(f"每个仓库分析最近 {args.count} 个commits")
        print(f"并发数: {args.workers}")
        
        result = analyzer.analyze_multiple_repos(
            parent_dir=args.parent_dir,
            commit_count=args.count,
            prompt_file=args.prompt_file,
            use_huawei=not args.use_ollama,
            model=args.model,
            ollama_url=args.ollama_url,
            branch=args.branch,
            skip_merges=args.skip_merges
        )
        
        if result.get("status") != "error":
            print(f"\n🎉 全部分析完成!")
            print(f"成功仓库: {result.get('成功仓库数', 0)}/{result.get('仓库总数', 0)}")
            print(f"总成功commits: {result.get('总成功commit数', 0)}")
            print(f"总失败commits: {result.get('总失败commit数', 0)}")
            print(f"总跳过commits: {result.get('总跳过commit数', 0)}")
        else:
            print(f"❌ 分析失败: {result.get('error', '未知错误')}")

if __name__ == "__main__":
    main()