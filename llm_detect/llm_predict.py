import argparse
import json
import os
import subprocess
import time
import logging
from pathlib import Path
from tqdm import tqdm
import requests

# 配置日志
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler("commit_analysis.log"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

class CommitAnalyzer:
    def __init__(self):
        """初始化分析器"""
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
    
    def test_api_connection(self, model):
        """测试华为API是否可用"""
        if model not in self.supported_models:
            logger.error(f"不支持的模型: {model}. 支持的模型: {list(self.supported_models.keys())}")
            return False
        
        api_url = self.supported_models[model]
        
        # 发送测试请求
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
                            if status.startswith('R') or status.startswith('C'):  # 重命名或复制
                                if len(parts) >= 3:
                                    files.append({
                                        "status": status,
                                        "old_file": parts[1],
                                        "new_file": parts[2]
                                    })
                            else:  # 添加、修改或删除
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
        
        # 构建详细的context信息
        context = f"""
仓库路径: {commit_info.get('repo_path', '未知')}
Commit ID: {commit_info.get('commit_id', '未知')}
作者: {commit_info.get('author', '未知')} <{commit_info.get('author_email', '未知')}>
提交时间: {commit_info.get('date', '未知')}
提交信息: {commit_info.get('message', '未知')}

"""
        
        # 添加完整提交信息（如果有的话）
        if commit_info.get('full_message'):
            context += f"完整提交信息:\n{commit_info.get('full_message')}\n\n"
        
        # 添加变更文件信息
        context += "变更文件:\n"
        for file_entry in commit_info.get("changed_files", []):
            if file_entry.get("status") in ["R", "C"]:  # 重命名或复制
                context += f"- [{file_entry.get('status')}] {file_entry.get('old_file')} -> {file_entry.get('new_file')}\n"
            else:
                status_desc = {
                    "A": "新增",
                    "M": "修改", 
                    "D": "删除"
                }.get(file_entry.get('status', ''), file_entry.get('status', ''))
                context += f"- [{status_desc}] {file_entry.get('file')}\n"
        
        # 添加统计信息
        if commit_info.get('stats'):
            context += f"\n变更统计:\n{commit_info.get('stats')}\n"
        
        # 添加diff内容
        if commit_info.get('diff'):
            context += f"\n代码变更详情:\n```diff\n{commit_info.get('diff')}\n```\n"
        
        # 组合完整prompt
        full_prompt = base_prompt + "\n\n" + context
        return full_prompt
    
    def analyze_with_huawei_api(self, commit_info, base_prompt, model):
        """使用华为API分析commit"""
        if model not in self.supported_models:
            raise ValueError(f"不支持的模型: {model}. 支持的模型: {list(self.supported_models.keys())}")
        
        full_prompt = self.build_analysis_prompt(commit_info, base_prompt)
        if not full_prompt:
            return {"error": "无法构建分析prompt"}
        
        # 首先测试API连接
        if not self.test_api_connection(model):
            return {"error": "华为API连接测试失败，无法进行分析", "successful": False}
        
        api_url = self.supported_models[model]
        
        # 准备API请求数据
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
            response = requests.post(
                api_url,
                headers=self.huawei_headers,
                json=request_data,
                timeout=300
            )
            
            if response.status_code == 200:
                response_data = response.json()
                
                # 解析响应内容
                if 'choices' in response_data and len(response_data['choices']) > 0:
                    analysis = response_data['choices'][0]['message']['content']
                    
                    result = {
                        "analysis": analysis,
                        "successful": True
                    }
                    
                    # 如果有token使用信息，也包含进来
                    if 'usage' in response_data:
                        result["token_usage"] = {
                            "prompt_tokens": response_data['usage'].get('prompt_tokens', 0),
                            "completion_tokens": response_data['usage'].get('completion_tokens', 0),
                            "total_tokens": response_data['usage'].get('total_tokens', 0)
                        }
                    
                    return result
                else:
                    return {"error": "API响应格式异常", "successful": False}
            else:
                logger.error(f"华为API请求失败: {response.status_code}, {response.text}")
                return {"error": f"华为API请求失败: {response.status_code}", "successful": False}
                
        except Exception as e:
            logger.error(f"华为API调用失败: {str(e)}")
            return {"error": str(e), "successful": False}
    
    def analyze_with_ollama(self, commit_info, base_prompt, model="qwen2.5:32b", 
                           ollama_url="http://localhost:11434"):
        """使用Ollama分析commit"""
        full_prompt = self.build_analysis_prompt(commit_info, base_prompt)
        if not full_prompt:
            return {"error": "无法构建分析prompt"}
        
        try:
            response = requests.post(
                f"{ollama_url}/api/generate",
                json={
                    "model": model,
                    "prompt": full_prompt,
                    "stream": False,
                    "temperature": 0.001
                },
                timeout=300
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
            return {"error": str(e), "successful": False}
    
    def analyze_single_commit(self, repo_path, commit_id, prompt_file, output_dir,
                            use_huawei=True, model=None, ollama_url="http://localhost:11434"):
        """分析单个commit"""
        # 设置默认模型
        if model is None:
            model = self.default_model if use_huawei else "qwen2.5:32b"
        
        # 读取prompt文件
        with open(prompt_file, 'r', encoding='utf-8') as f:
            base_prompt = f.read()
        
        # 创建输出目录
        os.makedirs(output_dir, exist_ok=True)
        
        logger.info(f"开始分析commit: {commit_id}")
        
        # 提取commit信息
        commit_info = self.extract_commit_info(repo_path, commit_id)
        
        if not commit_info or not commit_info.get("exists", False):
            error_msg = commit_info.get("error", "无法提取commit信息") if commit_info else "无法提取commit信息"
            logger.error(f"Commit {commit_id} 分析失败: {error_msg}")
            return {
                "commit_id": commit_id,
                "successful": False,
                "error": error_msg
            }
        
        # 选择分析方式
        if use_huawei:
            analysis_result = self.analyze_with_huawei_api(commit_info, base_prompt, model)
        else:
            analysis_result = self.analyze_with_ollama(commit_info, base_prompt, model, ollama_url)
        
        if analysis_result.get("successful", False):
            # 保存分析结果
            repo_name = os.path.basename(repo_path)
            output_file = os.path.join(output_dir, f"commit_analysis_{repo_name}_{commit_id[:8]}.md")
            
            with open(output_file, 'w', encoding='utf-8') as f:
                f.write(f"# Commit 分析报告\n\n")
                f.write(f"**仓库路径**: {repo_path}\n")
                f.write(f"**Commit ID**: {commit_id}\n")
                f.write(f"**作者**: {commit_info.get('author', '未知')} <{commit_info.get('author_email', '未知')}>\n")
                f.write(f"**提交时间**: {commit_info.get('date', '未知')}\n")
                f.write(f"**分析时间**: {time.strftime('%Y-%m-%d %H:%M:%S')}\n")
                f.write(f"**使用模型**: {model}\n\n")
                f.write(f"## 分析结果\n\n")
                f.write(analysis_result["analysis"])
            
            result = {
                "commit_id": commit_id,
                "repo_path": repo_path,
                "output_file": output_file,
                "successful": True,
                "commit_info": commit_info,
                "model": model
            }
            
            if "token_usage" in analysis_result:
                result["token_usage"] = analysis_result["token_usage"]
            
            logger.info(f"分析完成，结果保存到: {output_file}")
            return result
        else:
            logger.error(f"分析失败: {analysis_result.get('error', '未知错误')}")
            return {
                "commit_id": commit_id,
                "successful": False,
                "error": analysis_result.get("error", "分析失败")
            }
    
    def analyze_commit_batch(self, commit_list, prompt_file, output_dir,
                           use_huawei=True, model=None, ollama_url="http://localhost:11434"):
        """批量分析commits
        
        Args:
            commit_list: [(repo_path, commit_id), ...] 或 [{"repo_path": "", "commit_id": ""}, ...]
            prompt_file: prompt文件路径
            output_dir: 输出目录
            use_huawei: 是否使用华为API
            model: 模型名称
            ollama_url: Ollama服务URL
        """
        # 设置默认模型
        if model is None:
            model = self.default_model if use_huawei else "qwen2.5:32b"
            
        results = []
        
        # 标准化输入格式
        if isinstance(commit_list[0], tuple):
            commit_data = [{"repo_path": repo, "commit_id": commit} for repo, commit in commit_list]
        else:
            commit_data = commit_list
        
        logger.info(f"开始批量分析 {len(commit_data)} 个commits")
        
        # 如果使用华为API，先进行连接测试
        if use_huawei:
            logger.info(f"使用华为API，模型: {model}")
            if not self.test_api_connection(model):
                logger.error("华为API连接测试失败，终止批量分析")
                return [{
                    "commit_id": item["commit_id"],
                    "repo_path": item["repo_path"],
                    "successful": False,
                    "error": "华为API连接测试失败"
                } for item in commit_data]
        
        for i, item in enumerate(tqdm(commit_data, desc="分析进度")):
            repo_path = item["repo_path"]
            commit_id = item["commit_id"]
            
            try:
                result = self.analyze_single_commit(
                    repo_path=repo_path,
                    commit_id=commit_id,
                    prompt_file=prompt_file,
                    output_dir=output_dir,
                    use_huawei=use_huawei,
                    model=model,
                    ollama_url=ollama_url
                )
                results.append(result)
                
                # 添加延迟避免API限制
                if use_huawei:
                    time.sleep(3)  # 华为API可能需要更长延迟
                else:
                    time.sleep(1)
                    
            except Exception as e:
                logger.error(f"处理commit {commit_id} 时出错: {str(e)}")
                results.append({
                    "commit_id": commit_id,
                    "repo_path": repo_path,
                    "successful": False,
                    "error": str(e)
                })
        
        # 保存批量分析摘要
        summary_file = os.path.join(output_dir, "batch_analysis_summary.json")
        successful_count = sum(1 for r in results if r.get("successful", False))
        
        summary = {
            "分析时间": time.strftime('%Y-%m-%d %H:%M:%S'),
            "使用模型": model,
            "分析方式": "华为API" if use_huawei else "Ollama",
            "总数量": len(commit_data),
            "成功数量": successful_count,
            "失败数量": len(commit_data) - successful_count,
            "详细结果": results
        }
        
        if use_huawei:
            total_tokens = sum(r.get("token_usage", {}).get("total_tokens", 0) for r in results if r.get("token_usage"))
            if total_tokens > 0:
                summary["总Token使用量"] = total_tokens
        
        with open(summary_file, 'w', encoding='utf-8') as f:
            json.dump(summary, f, ensure_ascii=False, indent=2)
        
        logger.info(f"批量分析完成! 成功: {successful_count}/{len(commit_data)}")
        logger.info(f"摘要保存到: {summary_file}")
        
        return results

def get_recent_commits(repo_path, count, branch="HEAD", skip_merges=False):
    """获取仓库中最近的N个commit ID"""
    try:
        # 检查是否是有效的Git仓库
        if not os.path.isdir(os.path.join(repo_path, ".git")):
            logger.error(f"'{repo_path}' 不是一个有效的Git仓库")
            return []
        
        # 构建git log命令
        cmd = ["git", "-C", repo_path, "log", "--format=%H", f"-{count}", branch]
        
        if skip_merges:
            cmd.append("--no-merges")
        
        # 执行命令
        process = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, 
                               text=True, encoding='utf-8')
        
        if process.returncode != 0:
            logger.error(f"获取commit列表失败: {process.stderr}")
            return []
        
        # 解析commit ID列表
        commit_ids = [line.strip() for line in process.stdout.strip().split('\n') if line.strip()]
        logger.info(f"从 {repo_path} 获取到 {len(commit_ids)} 个commits")
        
        return commit_ids
    except Exception as e:
        logger.error(f"获取最近commits时出错: {str(e)}")
        return []

def main():
    # 创建命令行参数解析器
    parser = argparse.ArgumentParser(description="Git Commit 性能问题分析工具")
    parser.add_argument("--prompt-file", type=str, required=True, help="分析prompt文件路径")
    parser.add_argument("--output-dir", type=str, default="commit_analysis_results", help="输出目录 (默认: commit_analysis_results)")
    parser.add_argument("--model", type=str, default="Qwen-S-pro", help="使用的模型名称 (华为API: Qwen-S-pro(默认), DeepSeek-R1; Ollama: qwen2.5:32b等)")
    parser.add_argument("--use-ollama", action="store_true", help="使用Ollama而不是华为API")
    parser.add_argument("--ollama-url", type=str, default="http://localhost:11434", help="Ollama服务URL")
    
    # 创建子命令
    subparsers = parser.add_subparsers(dest="mode", help="分析模式")
    
    # 单个commit分析模式
    single_parser = subparsers.add_parser("single", help="分析单个commit")
    single_parser.add_argument("--repo-path", type=str, required=True, help="Git仓库路径")
    single_parser.add_argument("--commit-id", type=str, required=True, help="要分析的commit ID")
    
    # 最近commits分析模式
    recent_parser = subparsers.add_parser("recent", help="分析仓库中最近的N个commits")
    recent_parser.add_argument("--repo-path", type=str, required=True, help="Git仓库路径")
    recent_parser.add_argument("--count", type=int, required=True, help="要分析的最近commit数量")
    recent_parser.add_argument("--branch", type=str, default="HEAD", help="分析的分支 (默认: HEAD)")
    recent_parser.add_argument("--skip-merges", action="store_true", help="跳过合并提交")
    
    # API测试模式
    test_parser = subparsers.add_parser("test", help="测试API连接")
    test_parser.add_argument("--test-model", type=str, help="要测试的模型 (默认: Qwen-S-pro)")
    
    args = parser.parse_args()
    
    # 检查是否指定了分析模式
    if not args.mode:
        parser.print_help()
        return
    
    # 创建分析器
    analyzer = CommitAnalyzer()
    
    # API测试模式
    if args.mode == "test":
        test_model = args.test_model or analyzer.default_model
        print(f"正在测试华为API连接，模型: {test_model}")
        
        if analyzer.test_api_connection(test_model):
            print(f"✅ 华为API连接测试成功! 模型 {test_model} 可用")
        else:
            print(f"❌ 华为API连接测试失败! 模型 {test_model} 不可用")
        return
    
    # 检查prompt文件是否存在
    if not os.path.exists(args.prompt_file):
        logger.error(f"Prompt文件不存在: {args.prompt_file}")
        print(f"错误: Prompt文件不存在: {args.prompt_file}")
        return
    
    # 根据模式执行相应操作
    if args.mode == "single":
        # 单个commit分析
        print(f"开始分析单个commit: {args.commit_id}")
        result = analyzer.analyze_single_commit(
            repo_path=args.repo_path,
            commit_id=args.commit_id,
            prompt_file=args.prompt_file,
            output_dir=args.output_dir,
            use_huawei=not args.use_ollama,
            model=args.model,
            ollama_url=args.ollama_url
        )
        
        if result.get("successful", False):
            print(f"✅ 分析成功! 结果保存到: {result['output_file']}")
            print(f"使用模型: {result.get('model', '未知')}")
            if "token_usage" in result:
                print(f"Token使用量: {result['token_usage']['total_tokens']}")
        else:
            print(f"❌ 分析失败: {result.get('error', '未知错误')}")
    
    elif args.mode == "recent":
        # 最近commits分析
        print(f"开始分析仓库 {args.repo_path} 最近的 {args.count} 个commits")
        
        # 获取最近的commit列表
        commit_list = get_recent_commits(
            repo_path=args.repo_path,
            count=args.count,
            branch=args.branch,
            skip_merges=args.skip_merges
        )
        
        if not commit_list:
            print("❌ 无法获取commit列表或列表为空")
            return
        
        print(f"找到 {len(commit_list)} 个commits，开始批量分析...")
        
        # 转换为批量分析格式
        commit_data = [{"repo_path": args.repo_path, "commit_id": commit_id} for commit_id in commit_list]
        
        results = analyzer.analyze_commit_batch(
            commit_list=commit_data,
            prompt_file=args.prompt_file,
            output_dir=args.output_dir,
            use_huawei=not args.use_ollama,
            model=args.model,
            ollama_url=args.ollama_url
        )
        
        successful_count = sum(1 for r in results if r.get("successful", False))
        print(f"✅ 批量分析完成! 成功: {successful_count}/{len(results)}")

if __name__ == "__main__":
    main()