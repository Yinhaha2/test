import argparse
import json
import os
import subprocess
import time
import logging
from pathlib import Path
from tqdm import tqdm
import requests

# ==================== 路径设置 ====================
# 添加scripts目录到路径，以便从根目录导入Constant
_SCRIPTS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _SCRIPTS_DIR)

# 从根目录的Constant导入路径常量
from cpp.scripts.Constant import data_dir as DATA_DIR, result_dir as RESULT_DIR, log_dir as LOG_DIR, \
    commit_file as COMMIT_FILE, code_changes_file as CODE_CHANGES_FILE, bmk_file as BMK_FILE, \
    repo_path as REPO_PATH, log_file as LOG_FILE

# 配置日志
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler(LOG_FILE),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

# 需要配置API_KEY = '------------'
class TestRecommendationAnalyzer:
    def __init__(self):
        """初始化分析器"""
        # LLM提供方配置
        self.provider_configs = {
            'deepseek': {
                'api_key': '-----',
                'base_url': 'https://api.deepseek.com/v1',
                'models': {
                    'DeepSeek-R1': 'deepseek-reasoner',
                    'DeepSeek-Chat': 'deepseek-chat'
                },
                'default_model': 'DeepSeek-Chat',
                'max_tokens': 4096,
                'temperature': 0.1
            },
            'qianwen': {
                'api_key': '----',
                'base_url': 'https://dashscope.aliyuncs.com/compatible-mode/v1',
                'models': {
                    'Qwen-Plus': 'qwen-plus',
                    'Qwen-Turbo': 'qwen-turbo',
                    'Qwen-Max': 'qwen-max'
                },
                'default_model': 'Qwen-Plus',
                'max_tokens': 8192,
                'temperature': 0.1
            }
        }
        self.default_provider = 'deepseek'
        
        # 数据路径（从Constant导入）
        self.repo_path = REPO_PATH
        self.commit_file = COMMIT_FILE
        self.code_changes_file = CODE_CHANGES_FILE
        self.bmk_file = BMK_FILE
    
    def get_provider_config(self, provider):
        if provider not in self.provider_configs:
            raise ValueError(f"不支持的LLM提供方: {provider}，可选: {list(self.provider_configs.keys())}")
        return self.provider_configs[provider]
    
    def get_supported_models(self, provider):
        config = self.get_provider_config(provider)
        return list(config['models'].keys())
    
    def get_default_model(self, provider):
        config = self.get_provider_config(provider)
        return config['default_model']
    
    def build_headers(self, provider):
        config = self.get_provider_config(provider)
        return {
            'Authorization': f"Bearer {config['api_key']}",
            'Content-Type': 'application/json'
        }
    
    def load_test_commits(self):
        """从bmk_commit.txt加载第41-60个commit（后20个）"""
        try:
            with open(self.commit_file, 'r', encoding='utf-8') as f:
                all_commits = [line.strip() for line in f if line.strip()]
            
            # 获取第41-60个（索引40-59）
            test_commits = all_commits[40:60]
            logger.info(f"从 {self.commit_file} 加载了 {len(test_commits)} 个测试commits (第41-60个)")
            return test_commits
        except Exception as e:
            logger.error(f"加载commit列表失败: {str(e)}")
            return []
    
    def load_code_changes(self):
        """加载代码变更信息"""
        code_changes = {}
        try:
            logger.info(f"尝试从 {self.code_changes_file} 加载代码变更信息...")
            with open(self.code_changes_file, 'r', encoding='utf-8') as f:
                changes_list = json.load(f)
            
            for change in changes_list:
                commit_hash = change.get('commit_hash', '')
                if commit_hash:
                    code_changes[commit_hash] = change.get('commit_changes', [])
            
            logger.info(f"从JSON文件加载了 {len(code_changes)} 个commit的代码变更信息")
            return code_changes
        except Exception as e:
            logger.warning(f"从JSON文件加载代码变更失败: {str(e)}，将使用git命令实时获取")
            return {}
    
    def load_bmk_list(self):
        """加载BMK测试用例列表"""
        try:
            with open(self.bmk_file, 'r', encoding='utf-8') as f:
                bmk_list = [line.strip() for line in f if line.strip()]
            # 去掉.sh后缀
            bmk_list = [bmk.replace('.sh', '') if bmk.endswith('.sh') else bmk for bmk in bmk_list]
            logger.info(f"从 {self.bmk_file} 加载了 {len(bmk_list)} 个BMK测试用例")
            return bmk_list
        except Exception as e:
            logger.error(f"加载BMK列表失败: {str(e)}")
            return []
    
    def get_code_changes_from_git(self, commit_id):
        """使用git命令获取commit的代码变更信息"""
        try:
            # 获取变更文件列表
            files_cmd = ["git", "-C", self.repo_path, "show", "--name-status", "--pretty=format:", commit_id]
            process = subprocess.run(files_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, 
                                   text=True, encoding='utf-8')
            
            if process.returncode != 0:
                return []
            
            changes = []
            for line in process.stdout.strip().split('\n'):
                if line and not line.startswith('commit '):
                    parts = line.split('\t')
                    if len(parts) >= 2:
                        status = parts[0]
                        file_path = parts[1]
                        changes.append({
                            "change_file_path": file_path,
                            "change_file_name": os.path.basename(file_path),
                            "status": status
                        })
            
            return changes
        except Exception as e:
            logger.error(f"使用git获取代码变更失败: {str(e)}")
            return []
    
    def get_commit_diff(self, commit_id):
        """获取commit的diff内容"""
        try:
            diff_cmd = ["git", "-C", self.repo_path, "show", "--patch", commit_id]
            process = subprocess.run(diff_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, 
                                   text=True, encoding='utf-8')
            
            if process.returncode == 0:
                return process.stdout
            return None
        except Exception as e:
            logger.error(f"获取diff失败: {str(e)}")
            return None
    
    def get_commit_info(self, commit_id):
        """获取commit的基本信息"""
        try:
            info_cmd = ["git", "-C", self.repo_path, "show", "-s", 
                       "--format=%an||||%ae||||%ad||||%s||||%B", commit_id]
            process = subprocess.run(info_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, 
                                   text=True, encoding='utf-8')
            
            if process.returncode == 0:
                parts = process.stdout.strip().split("||||", 4)
                if len(parts) >= 4:
                    return {
                        "author": parts[0],
                        "author_email": parts[1],
                        "date": parts[2],
                        "message": parts[3],
                        "full_message": parts[4] if len(parts) > 4 else parts[3]
                    }
            return None
        except Exception as e:
            logger.error(f"获取commit信息失败: {str(e)}")
            return None
    
    def get_commit_file_content(self, commit_id, file_path, max_lines=200):
        """获取commit中指定文件的最终内容"""
        if not file_path:
            return None
        try:
            show_cmd = ["git", "-C", self.repo_path, "show", f"{commit_id}:{file_path}"]
            process = subprocess.run(
                show_cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding='utf-8',
                errors='replace'
            )
            if process.returncode != 0:
                return None
            content = process.stdout
            lines = content.splitlines()
            if max_lines is not None and len(lines) > max_lines:
                truncated = "\n".join(lines[:max_lines])
                truncated += f"\n... (内容已截断，原始共{len(lines)}行)\n"
                return truncated
            return content
        except Exception as e:
            logger.error(f"获取文件内容失败: {file_path} @ {commit_id}，错误: {str(e)}")
            return None
    
    def build_recommendation_prompt(self, commit_id, code_changes, bmk_list, commit_info=None, diff=None):
        """构建测试用例推荐的prompt"""
        prompt = """你是一个MySQL数据库性能测试专家。根据给定的代码变更信息，你需要从测试用例列表中推荐最可能受到影响的测试用例，并按照影响程度进行排序。

任务要求：
1. 仔细分析代码变更的内容和位置
2. 理解每个变更可能影响的数据库功能模块
3. 从提供的测试用例列表中，选择最可能受到影响且会产生性能退化的测试用例
4. 按照影响程度或者退化风险从高到低排序
5. 对于每个推荐的测试用例，简要说明推荐理由

输出格式严格要求（JSON格式）：
{
  "recommendations": [
    {
      "rank": 1,
      "test_case": "测试用例名称",
      "reason": "推荐理由（简要说明为什么这个测试用例可能受到影响，或者为什么会产生性能退化）"
    },
    ...
  ]
}

请确保：
- 只推荐列表中存在的测试用例
- 推荐数量视情况而定，可以综合考虑变更规模覆盖范围等因素
- 按照影响程度或者退化风险从高到低排序

"""
        
        # 添加commit信息
        if commit_info:
            prompt += f"\n## Commit信息\n"
            prompt += f"Commit ID: {commit_id}\n"
            prompt += f"作者: {commit_info.get('author', '未知')} <{commit_info.get('author_email', '未知')}>\n"
            prompt += f"提交时间: {commit_info.get('date', '未知')}\n"
            prompt += f"提交信息: {commit_info.get('message', '未知')}\n"
            if commit_info.get('full_message') and commit_info.get('full_message') != commit_info.get('message'):
                prompt += f"完整提交信息:\n{commit_info.get('full_message')}\n"
        
        # 添加代码变更信息
        prompt += f"\n## 代码变更信息\n"
        if code_changes:
            for i, change in enumerate(code_changes, 1):
                prompt += f"\n变更 {i}:\n"
                prompt += f"- 文件路径: {change.get('change_file_path', '未知')}\n"
                prompt += f"- 文件名: {change.get('change_file_name', '未知')}\n"
                if change.get('function_name'):
                    prompt += f"- 函数名: {change.get('function_name')}\n"
                if change.get('function_start_line'):
                    prompt += f"- 函数起始行: {change.get('function_start_line')}\n"
                if change.get('function_end_line'):
                    prompt += f"- 函数结束行: {change.get('function_end_line')}\n"
                if change.get('status'):
                    prompt += f"- 变更类型: {change.get('status')}\n"
        else:
            prompt += "无代码变更信息\n"
        
        # 添加diff内容（如果太长则截取）
        if diff:
            prompt += f"\n## 代码变更详情（Diff）\n"
            # 限制diff长度，避免超过token限制
            if len(diff) > 8000:
                prompt += "```diff\n" + diff[:8000] + "\n...(diff内容过长，已截取)\n```\n"
            else:
                prompt += f"```diff\n{diff}\n```\n"
        
        # 添加修改后的代码内容
        included_files = set()
        for change in code_changes:
            file_path = change.get('change_file_path')
            if not file_path or file_path in included_files:
                continue
            file_content = self.get_commit_file_content(commit_id, file_path)
            if file_content:
                if len(included_files) == 0:
                    prompt += "\n## 修改后的代码内容（仅显示部分，可能已截断）\n"
                prompt += f"\n文件: {file_path}\n"
                prompt += "```cpp\n" + file_content + "\n```\n"
                included_files.add(file_path)
        
        # 添加测试用例列表
        prompt += f"\n## 可用的测试用例列表（共{len(bmk_list)}个）\n"
        prompt += "请从以下测试用例中选择并排序：\n"
        for i, bmk in enumerate(bmk_list, 1):
            prompt += f"{i}. {bmk}\n"
        
        prompt += "\n请根据代码变更信息，推荐最可能受到影响或产生性能退化的测试用例，并按照JSON格式输出。"
        
        return prompt
    
    def test_api_connection(self, provider, model):
        """测试指定提供方和模型的API是否可用"""
        try:
            config = self.get_provider_config(provider)
        except ValueError as e:
            logger.error(str(e))
            return False
        
        supported_models = self.get_supported_models(provider)
        if model not in supported_models:
            logger.error(f"模型 {model} 不支持 (提供方: {provider})。支持的模型: {supported_models}")
            return False
        
        api_url = f"{config['base_url'].rstrip('/')}/chat/completions"
        headers = self.build_headers(provider)
        actual_model = config['models'][model]
        max_tokens = min(200, config.get('max_tokens', 200))
        temperature = config.get('temperature', 0.1)
        
        test_data = {
            'model': actual_model,
            'stream': False,
            'max_tokens': max_tokens,
            'temperature': temperature,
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
                headers=headers,
                json=test_data,
                timeout=30
            )
            
            if response.status_code == 200:
                logger.info(f"{provider} API连接测试成功，模型: {model} ({actual_model})")
                return True
            else:
                error_msg = response.text[:200] if response.text else "无错误信息"
                logger.error(f"{provider} API连接测试失败，状态码: {response.status_code}, 错误: {error_msg}")
                return False
                
        except Exception as e:
            logger.error(f"{provider} API连接测试异常: {str(e)}")
            return False
    
    def recommend_with_llm_api(self, provider, commit_id, code_changes, bmk_list, commit_info=None, diff=None, model=None):
        """调用指定提供方的LLM进行测试用例推荐"""
        config = self.get_provider_config(provider)
        if model is None:
            model = config['default_model']
        
        supported_models = self.get_supported_models(provider)
        if model not in supported_models:
            raise ValueError(f"模型 {model} 不支持 (提供方: {provider})。支持的模型: {supported_models}")
        
        actual_model = config['models'][model]
        prompt = self.build_recommendation_prompt(commit_id, code_changes, bmk_list, commit_info, diff)
        api_url = f"{config['base_url'].rstrip('/')}/chat/completions"
        headers = self.build_headers(provider)
        max_tokens = config.get('max_tokens', 4000)
        temperature = config.get('temperature', 0.1)
        
        request_data = {
            'model': actual_model,
            'stream': False,
            'max_tokens': max_tokens,
            'temperature': temperature,
            'messages': [
                {
                    'role': 'system',
                    'content': '你是一个MySQL数据库性能测试专家，擅长根据代码变更分析可能受影响的测试用例。请严格按照JSON格式输出推荐结果。'
                },
                {
                    'role': 'user',
                    'content': prompt,
                },
            ],
        }
        
        try:
            response = requests.post(
                api_url,
                headers=headers,
                json=request_data,
                timeout=300
            )
            
            if response.status_code == 200:
                response_data = response.json()
                
                # 直接保存完整响应和原始文本内容
                result = {
                    "provider": provider,
                    "model": model,
                    "api_model": actual_model,
                    "raw_response": "",  # 大模型的原始文本输出
                    "full_response": response_data,  # 完整的API响应JSON
                    "successful": True
                }
                
                # 提取响应内容（支持多种可能的响应格式）
                content = ""
                if 'choices' in response_data and len(response_data['choices']) > 0:
                    choice = response_data['choices'][0]
                    # 标准OpenAI格式
                    if 'message' in choice and 'content' in choice['message']:
                        content = choice['message']['content']
                    # 其他可能的格式
                    elif 'text' in choice:
                        content = choice['text']
                    elif 'delta' in choice and 'content' in choice['delta']:
                        content = choice['delta']['content']
                
                cleaned_content = ""
                parsed_json = None
                if content:
                    cleaned_content = content.strip()
                    # 去掉可能的代码块包装
                    if cleaned_content.startswith("```"):
                        cleaned_lines = cleaned_content.splitlines()
                        if cleaned_lines:
                            # 移除首尾 ```xxx
                            if cleaned_lines[0].startswith("```"):
                                cleaned_lines = cleaned_lines[1:]
                            if cleaned_lines and cleaned_lines[-1].startswith("```"):
                                cleaned_lines = cleaned_lines[:-1]
                            cleaned_content = "\n".join(cleaned_lines).strip()
                    # 尝试提取JSON片段
                    try:
                        json_start = cleaned_content.index("{")
                        json_end = cleaned_content.rfind("}") + 1
                        json_str = cleaned_content[json_start:json_end]
                        parsed_json = json.loads(json_str)
                        cleaned_content = json.dumps(parsed_json, ensure_ascii=False, indent=2)
                    except (ValueError, json.JSONDecodeError):
                        # 保留原始文本
                        pass
                else:
                    cleaned_content = json.dumps(response_data, ensure_ascii=False, indent=2)
                    logger.warning(f"[{provider}] 未找到标准content字段，保存完整响应JSON")
                
                result["raw_response"] = cleaned_content
                if parsed_json is not None:
                    result["recommendations_json"] = parsed_json
                
                # 保存token使用信息
                if 'usage' in response_data:
                    result["token_usage"] = {
                        "prompt_tokens": response_data['usage'].get('prompt_tokens', 0),
                        "completion_tokens": response_data['usage'].get('completion_tokens', 0),
                        "total_tokens": response_data['usage'].get('total_tokens', 0)
                    }
                
                logger.info(f"[{provider}] 获取到响应内容，长度: {len(content)} 字符")
                return result
            else:
                error_msg = response.text[:500] if response.text else "无错误信息"
                logger.error(f"[{provider}] API请求失败: {response.status_code}, {error_msg}")
                return {"error": f"API请求失败: {response.status_code}", "successful": False, "provider": provider}
                
        except Exception as e:
            logger.error(f"[{provider}] API调用失败: {str(e)}")
            return {"error": str(e), "successful": False, "provider": provider}
    
    def analyze_single_commit(self, commit_id, code_changes_data, bmk_list, provider, model=None):
        """分析单个commit并生成测试用例推荐"""
        logger.info(f"[{provider}] 开始分析commit: {commit_id[:8]}")
        
        # 获取代码变更信息
        code_changes = code_changes_data.get(commit_id, [])
        if not code_changes:
            logger.info(f"[{provider}] 从JSON中未找到代码变更，使用git命令获取...")
            code_changes = self.get_code_changes_from_git(commit_id)
        
        # 获取commit信息和diff
        commit_info = self.get_commit_info(commit_id)
        diff = self.get_commit_diff(commit_id)
        
        # 调用API进行推荐
        result = self.recommend_with_llm_api(provider, commit_id, code_changes, bmk_list, commit_info, diff, model)
        
        if result.get("successful", False):
            result["commit_id"] = commit_id
            result["code_changes"] = code_changes
            result["commit_info"] = commit_info
            result["provider"] = provider
            return result
        else:
            logger.error(f"[{provider}] Commit {commit_id[:8]} 分析失败: {result.get('error', '未知错误')}")
            return {
                "commit_id": commit_id,
                "successful": False,
                "error": result.get("error", "分析失败"),
                "provider": provider
            }
    
    def analyze_batch_commits(self, provider, model=None, use_cache=True):
        """批量分析commits（第41-60个）"""
        try:
            provider_config = self.get_provider_config(provider)
        except ValueError as e:
            logger.error(str(e))
            return []
        
        # 加载数据
        test_commits = self.load_test_commits()
        if not test_commits:
            logger.error("无法加载测试commits")
            return []
        
        code_changes_data = self.load_code_changes() if use_cache else {}
        bmk_list = self.load_bmk_list()
        if not bmk_list:
            logger.error("无法加载BMK列表")
            return []
        
        # 设置默认模型
        if model is None:
            model = provider_config['default_model']
        
        logger.info(f"使用提供方: {provider}，模型: {model}")
        if not self.test_api_connection(provider, model):
            logger.error(f"{provider} API连接测试失败，终止批量分析")
            return []
        
        # 创建输出目录（按提供方分组）
        output_dir = os.path.join(RESULT_DIR, provider)
        os.makedirs(output_dir, exist_ok=True)
        
        results = []
        
        for i, commit_id in enumerate(tqdm(test_commits, desc="分析进度"), 1):
            try:
                result = self.analyze_single_commit(commit_id, code_changes_data, bmk_list, provider, model)
                results.append(result)
                
                # 保存单个commit的结果（直接保存LLM的原始输出为TXT）
                if result.get("successful", False):
                    output_file = os.path.join(output_dir, f"llm_recommendation_{commit_id[:8]}.txt")
                    raw_content = result.get("raw_response", "")
                    with open(output_file, 'w', encoding='utf-8') as f:
                        f.write(raw_content)
                    logger.info(f"结果已保存: {output_file} (长度: {len(raw_content)} 字符)")
                    result["output_file"] = output_file
                else:
                    result["output_file"] = None
                
                # 添加延迟避免API限制
                time.sleep(2)  # 不同提供方可根据需要调整
                
            except Exception as e:
                logger.error(f"处理commit {commit_id[:8]} 时出错: {str(e)}")
                results.append({
                    "commit_id": commit_id,
                    "successful": False,
                    "error": str(e),
                    "provider": provider,
                    "output_file": None
                })
        
        # 保存批量分析摘要
        summary_file = os.path.join(output_dir, "llm_batch_recommendation_summary.json")
        successful_count = sum(1 for r in results if r.get("successful", False))
        
        summary = {
            "分析时间": time.strftime('%Y-%m-%d %H:%M:%S'),
            "LLM提供方": provider,
            "使用模型": model,
            "总数量": len(test_commits),
            "成功数量": successful_count,
            "失败数量": len(test_commits) - successful_count,
            "详细结果": results
        }
        
        total_tokens = sum(r.get("token_usage", {}).get("total_tokens", 0) for r in results if r.get("token_usage"))
        if total_tokens > 0:
            summary["总Token使用量"] = total_tokens
        
        with open(summary_file, 'w', encoding='utf-8') as f:
            json.dump(summary, f, ensure_ascii=False, indent=2)
        
        logger.info(f"批量分析完成! 成功: {successful_count}/{len(test_commits)}")
        logger.info(f"摘要保存到: {summary_file}")
        
        return results

def main():
    parser = argparse.ArgumentParser(description="基于LLM的MySQL测试用例推荐工具")
    parser.add_argument("--provider", type=str, default="deepseek", choices=["deepseek", "qianwen"],
                       help="选择LLM提供方 (默认: deepseek)")
    parser.add_argument("--model", type=str, default=None,
                       help="使用的模型名称 (默认根据提供方自动选择)")
    parser.add_argument("--no-cache", action="store_true", 
                       help="不使用缓存的代码变更数据，全部使用git命令获取")
    parser.add_argument("--test", action="store_true", 
                       help="仅测试API连接")
    
    args = parser.parse_args()
    provider = args.provider
    
    analyzer = TestRecommendationAnalyzer()
    
    # 根据提供方获取默认模型
    try:
        default_model = analyzer.get_default_model(provider)
        if args.model is None:
            model = default_model
        else:
            model = args.model
    except ValueError as e:
        print(str(e))
        return
    
    if args.test:
        print(f"正在测试{provider} API连接，模型: {model}")
        if analyzer.test_api_connection(provider, model):
            print(f"✅ {provider} API连接测试成功! 模型 {model} 可用")
        else:
            print(f"❌ {provider} API连接测试失败! 模型 {model} 不可用")
        return
    
    output_dir = os.path.join(RESULT_DIR, provider)
    
    print("="*80)
    print("基于LLM的MySQL测试用例推荐工具")
    print("="*80)
    print(f"将分析第41-60个commits（共20个）")
    print(f"使用提供方: {provider}，模型: {model}")
    print(f"输出目录: {output_dir}")
    print("="*80)
    
    results = analyzer.analyze_batch_commits(provider=provider, model=model, use_cache=not args.no_cache)
    
    if results:
        successful_count = sum(1 for r in results if r.get("successful", False))
        print(f"\n✅ 批量分析完成! 成功: {successful_count}/{len(results)}")
    else:
        print("\n⚠️ 批量分析未生成任何结果，请检查日志")
    print(f"结果保存在: {output_dir}")

if __name__ == "__main__":
    main()
