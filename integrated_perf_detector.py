#!/usr/bin/env python3
"""
性能问题检测集成工具
集成以下检测功能:
1. 模型预测 (ML-based detection)
2. 静态代码扫描 - One by One
3. 静态代码扫描 - 循环不变检测
4. LLM代码扫描

所有结果统一输出到一个目录下的单个结果文件中
"""

import os
import sys
import json
import argparse
import logging
import subprocess
import time
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Any, Optional

# 添加项目根路径到sys.path
PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, PROJECT_ROOT)

from src.python.metric.Constant import (
    PREDICT_TARGET_REPOS_DIR,
    PROJECT_ROOT_PATH,
    STATIC_CHECK_DIR,
)

# 配置日志
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler("integrated_detection.log"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)


class IntegratedPerfDetector:
    """集成性能检测器"""
    
    def __init__(self, output_dir: str = "detection_results"):
        """
        初始化集成检测器
        
        Args:
            output_dir: 统一输出目录
        """
        self.output_dir = os.path.abspath(output_dir)
        os.makedirs(self.output_dir, exist_ok=True)
        logger.info(f"检测结果将保存到: {self.output_dir}")
        
    def _get_repo_name(self, repo_path: str) -> str:
        """从仓库路径获取仓库名称"""
        return os.path.basename(os.path.abspath(repo_path))
    
    def _run_model_prediction(self, repo_path: str, commit_id: Optional[str] = None) -> Dict[str, Any]:
        """
        运行模型预测
        
        Args:
            repo_path: 仓库路径
            commit_id: 提交ID,如果为None则使用HEAD
            
        Returns:
            预测结果字典
        """
        logger.info("=" * 80)
        logger.info("开始执行: 模型预测")
        logger.info("=" * 80)
        
        try:
            # 预检查: 模型文件是否存在
            model_dir = os.path.join(PROJECT_ROOT_PATH, 'final_model_and_processors')
            required_files = ['feature_columns.json', 'imputer.pkl', 'scaler.pkl']
            for req_file in required_files:
                if not os.path.exists(os.path.join(model_dir, req_file)):
                    raise FileNotFoundError(f"模型文件缺失: {req_file}")
            
            models_dir = os.path.join(model_dir, 'models')
            if not os.path.isdir(models_dir) or not any(f.endswith('.pkl') for f in os.listdir(models_dir)):
                raise FileNotFoundError("模型目录不存在或为空")
            
            # 导入模型预测模块
            from src.python.model.predict_data import predict_single_commit
            
            # 执行预测
            commit = commit_id or 'HEAD'
            result = predict_single_commit(commit_id=commit, repo_path=repo_path)
            
            if "error" not in result:
                logger.info(f"✓ 模型预测完成: {result['final_prediction']} "
                          f"({result['votes_for']}/{result['total_votes']} 票)")
            else:
                logger.error(f"✗ 模型预测失败: {result['error']}")
                
            return result
            
        except Exception as e:
            logger.error(f"模型预测执行出错: {str(e)}", exc_info=True)
            return {
                "error": str(e),
                "detector": "model_prediction"
            }
    
    def _run_static_check_onebyone(self, repo_path: str) -> Dict[str, Any]:
        """
        运行静态代码扫描 - One by One
        
        Args:
            repo_path: 仓库路径
            
        Returns:
            检测结果字典
        """
        logger.info("=" * 80)
        logger.info("开始执行: 静态代码扫描 - One by One")
        logger.info("=" * 80)
        
        try:
            # 预检查: tree-sitter库文件是否存在
            java_so_path = os.path.join(PROJECT_ROOT_PATH, 'static_check', 'tree_sitter', 'my-languages.so')
            if not os.path.exists(java_so_path):
                raise FileNotFoundError(f"tree-sitter Java语言库不存在: {java_so_path}")
            
            from static_check.onebyone import main as onebyone_main
            
            # 准备输出文件路径
            repo_name = self._get_repo_name(repo_path)
            output_file = os.path.join(self.output_dir, f"{repo_name}_onebyone.json")
            
            # 执行检测
            onebyone_main(
                project_dir=repo_path,
                output_report=output_file
            )
            
            # 读取结果
            if os.path.exists(output_file):
                with open(output_file, 'r', encoding='utf-8') as f:
                    result = json.load(f)
                
                direct_count = len(result.get('direct_target_calls_in_nested_loops', []))
                indirect_count = len(result.get('indirect_target_calls_in_nested_loops', []))
                
                logger.info(f"✓ One by One检测完成: 直接调用 {direct_count} 个, 间接调用 {indirect_count} 个")
                
                # 添加元数据
                result['detector'] = 'static_onebyone'
                result['output_file'] = output_file
                
                return result
            else:
                # 检查是否是因为没有Java文件
                java_files_exist = any(
                    f.endswith('.java') 
                    for root, dirs, files in os.walk(repo_path) 
                    for f in files
                )
                if not java_files_exist:
                    logger.warning("项目中未找到Java文件，跳过OneByOne检测")
                    return {
                        "detector": "static_onebyone",
                        "warning": "项目中未找到Java文件",
                        "direct_target_calls_in_nested_loops": [],
                        "indirect_target_calls_in_nested_loops": []
                    }
                else:
                    raise Exception("检测完成但未生成结果文件")
                
        except Exception as e:
            logger.error(f"One by One检测执行出错: {str(e)}", exc_info=True)
            return {
                "error": str(e),
                "detector": "static_onebyone"
            }
    
    def _run_loop_invariant_detection(self, repo_path: str) -> Dict[str, Any]:
        """
        运行循环不变检测
        
        Args:
            repo_path: 仓库路径
            
        Returns:
            检测结果字典
        """
        logger.info("=" * 80)
        logger.info("开始执行: 循环不变检测")
        logger.info("=" * 80)
        
        try:
            # 预检查: tree-sitter库文件是否存在
            java_so_path = os.path.join(PROJECT_ROOT_PATH, 'static_check', 'tree_sitter', 'my-languages.so')
            if not os.path.exists(java_so_path):
                raise FileNotFoundError(f"tree-sitter Java语言库不存在: {java_so_path}")
            
            from static_check.loop_invariant_queries_new import main as loop_main
            
            # 准备输出目录
            repo_name = self._get_repo_name(repo_path)
            temp_output_dir = os.path.join(self.output_dir, "temp_loop_invariant")
            os.makedirs(temp_output_dir, exist_ok=True)
            
            # 执行检测
            issues = loop_main(project_path=repo_path, output_dir=temp_output_dir)
            
            # 读取生成的markdown报告
            md_file = os.path.join(temp_output_dir, f"{repo_name}_loop_invariant_query_report.md")
            
            result = {
                "detector": "loop_invariant",
                "issues_count": len(issues) if issues else 0,
                "issues": issues if issues else [],
                "report_file": md_file if os.path.exists(md_file) else None
            }
            
            logger.info(f"✓ 循环不变检测完成: 发现 {result['issues_count']} 个问题")
            
            return result
            
        except Exception as e:
            logger.error(f"循环不变检测执行出错: {str(e)}", exc_info=True)
            return {
                "error": str(e),
                "detector": "loop_invariant"
            }
    
    def _run_llm_detection(self, repo_path: str, commit_id: Optional[str] = None,
                          model: str = "Qwen-S-pro", prompt_file: Optional[str] = None) -> Dict[str, Any]:
        """
        运行LLM代码扫描
        
        Args:
            repo_path: 仓库路径
            commit_id: 提交ID,如果为None则使用HEAD
            model: 使用的LLM模型
            prompt_file: Prompt文件路径
            
        Returns:
            检测结果字典
        """
        logger.info("=" * 80)
        logger.info("开始执行: LLM代码扫描")
        logger.info("=" * 80)
        
        try:
            from llm_detect.llm_predict import CommitAnalyzer
            
            # 准备参数
            commit = commit_id or 'HEAD'
            if prompt_file is None:
                prompt_file = os.path.join(PROJECT_ROOT_PATH, 'llm_detect', 'perf_detect_prompt.md')
            
            # 创建分析器
            analyzer = CommitAnalyzer()
            
            # 执行分析
            result = analyzer.analyze_single_commit(
                repo_path=repo_path,
                commit_id=commit,
                prompt_file=prompt_file,
                output_dir=self.output_dir,
                use_huawei=True,
                model=model
            )
            
            if result.get("successful", False):
                logger.info(f"✓ LLM检测完成: {result.get('output_file')}")
            else:
                logger.error(f"✗ LLM检测失败: {result.get('error')}")
            
            result['detector'] = 'llm_analysis'
            return result
            
        except Exception as e:
            logger.error(f"LLM检测执行出错: {str(e)}", exc_info=True)
            return {
                "error": str(e),
                "detector": "llm_analysis"
            }
    
    def detect_single_repo(self, repo_path: str, commit_id: Optional[str] = None,
                          enable_model: bool = True,
                          enable_static_onebyone: bool = True,
                          enable_loop_invariant: bool = True,
                          enable_llm: bool = True,
                          llm_model: str = "Qwen-S-pro") -> Dict[str, Any]:
        """
        对单个仓库执行完整的性能检测
        
        Args:
            repo_path: 仓库路径
            commit_id: 要检测的提交ID (可选)
            enable_model: 是否启用模型预测
            enable_static_onebyone: 是否启用静态检测-OneByOne
            enable_loop_invariant: 是否启用循环不变检测
            enable_llm: 是否启用LLM检测
            llm_model: LLM模型名称
            
        Returns:
            整合的检测结果
        """
        repo_name = self._get_repo_name(repo_path)
        start_time = time.time()
        
        logger.info("*" * 80)
        logger.info(f"开始对仓库进行完整性能检测: {repo_name}")
        logger.info(f"仓库路径: {repo_path}")
        logger.info(f"提交ID: {commit_id or 'HEAD'}")
        logger.info("*" * 80)
        
        # 检查仓库路径
        if not os.path.exists(repo_path):
            error_msg = f"仓库路径不存在: {repo_path}"
            logger.error(error_msg)
            return {"error": error_msg}
        
        # 整合结果
        integrated_result = {
            "repo_name": repo_name,
            "repo_path": repo_path,
            "commit_id": commit_id or 'HEAD',
            "detection_time": datetime.now().isoformat(),
            "detectors_enabled": {
                "model_prediction": enable_model,
                "static_onebyone": enable_static_onebyone,
                "loop_invariant": enable_loop_invariant,
                "llm_analysis": enable_llm
            },
            "results": {}
        }
        
        # 1. 模型预测
        if enable_model:
            model_result = self._run_model_prediction(repo_path, commit_id)
            integrated_result['results']['model_prediction'] = model_result
        
        # 2. 静态检测 - One by One
        if enable_static_onebyone:
            onebyone_result = self._run_static_check_onebyone(repo_path)
            integrated_result['results']['static_onebyone'] = onebyone_result
        
        # 3. 循环不变检测
        if enable_loop_invariant:
            loop_result = self._run_loop_invariant_detection(repo_path)
            integrated_result['results']['loop_invariant'] = loop_result
        
        # 4. LLM检测
        if enable_llm:
            llm_result = self._run_llm_detection(repo_path, commit_id, model=llm_model)
            integrated_result['results']['llm_analysis'] = llm_result
        
        # 计算耗时
        elapsed_time = time.time() - start_time
        integrated_result['elapsed_time_seconds'] = round(elapsed_time, 2)
        
        # 保存整合结果
        output_file = os.path.join(self.output_dir, f"{repo_name}_integrated_result.json")
        with open(output_file, 'w', encoding='utf-8') as f:
            json.dump(integrated_result, f, ensure_ascii=False, indent=2)
        
        logger.info("*" * 80)
        logger.info(f"✓ 完整检测完成! 总耗时: {elapsed_time:.2f} 秒")
        logger.info(f"✓ 整合结果已保存到: {output_file}")
        logger.info("*" * 80)
        
        # 生成摘要
        self._print_summary(integrated_result)
        
        return integrated_result
    
    def detect_multiple_repos(self, parent_dir: str, **kwargs) -> List[Dict[str, Any]]:
        """
        对目录下的多个仓库执行检测
        
        Args:
            parent_dir: 包含多个仓库的父目录
            **kwargs: 传递给detect_single_repo的其他参数
            
        Returns:
            所有仓库的检测结果列表
        """
        if not os.path.exists(parent_dir):
            logger.error(f"父目录不存在: {parent_dir}")
            return []
        
        results = []
        repos_found = False
        
        for item in os.listdir(parent_dir):
            repo_path = os.path.join(parent_dir, item)
            if os.path.isdir(repo_path):
                git_dir = os.path.join(repo_path, '.git')
                if os.path.exists(git_dir):
                    repos_found = True
                    logger.info(f"\n发现仓库: {item}")
                    result = self.detect_single_repo(repo_path, **kwargs)
                    results.append(result)
        
        if not repos_found:
            logger.warning(f"在 {parent_dir} 下未找到任何Git仓库")
        
        # 保存所有结果的汇总
        summary_file = os.path.join(self.output_dir, "all_repos_summary.json")
        with open(summary_file, 'w', encoding='utf-8') as f:
            json.dump({
                "total_repos": len(results),
                "detection_time": datetime.now().isoformat(),
                "results": results
            }, f, ensure_ascii=False, indent=2)
        
        logger.info(f"\n所有仓库检测完成! 汇总结果保存到: {summary_file}")
        
        return results
    
    def _print_summary(self, result: Dict[str, Any]):
        """打印检测结果摘要"""
        print("\n" + "=" * 80)
        print("检测结果摘要")
        print("=" * 80)
        print(f"仓库: {result['repo_name']}")
        print(f"提交: {result['commit_id']}")
        print(f"总耗时: {result['elapsed_time_seconds']} 秒")
        print("\n检测结果:")
        print("-" * 80)
        
        results = result.get('results', {})
        
        # 模型预测结果
        if 'model_prediction' in results:
            model_res = results['model_prediction']
            if 'error' not in model_res:
                print(f"[模型预测] 预测结果: {model_res.get('final_prediction')}, "
                      f"投票: {model_res.get('votes_for')}/{model_res.get('total_votes')}")
            else:
                print(f"[模型预测] 错误: {model_res['error']}")
        
        # 静态检测-OneByOne结果
        if 'static_onebyone' in results:
            onebyone_res = results['static_onebyone']
            if 'error' not in onebyone_res:
                direct = len(onebyone_res.get('direct_target_calls_in_nested_loops', []))
                indirect = len(onebyone_res.get('indirect_target_calls_in_nested_loops', []))
                print(f"[静态检测-OneByOne] 直接调用: {direct}, 间接调用: {indirect}")
            else:
                print(f"[静态检测-OneByOne] 错误: {onebyone_res['error']}")
        
        # 循环不变检测结果
        if 'loop_invariant' in results:
            loop_res = results['loop_invariant']
            if 'error' not in loop_res:
                issues = loop_res.get('issues_count', 0)
                print(f"[循环不变检测] 发现问题: {issues} 个")
            else:
                print(f"[循环不变检测] 错误: {loop_res['error']}")
        
        # LLM检测结果
        if 'llm_analysis' in results:
            llm_res = results['llm_analysis']
            if 'error' not in llm_res:
                if llm_res.get('successful'):
                    print(f"[LLM检测] 成功, 结果文件: {llm_res.get('output_file')}")
                else:
                    print(f"[LLM检测] 失败: {llm_res.get('error')}")
            else:
                print(f"[LLM检测] 错误: {llm_res['error']}")
        
        print("=" * 80 + "\n")


def main():
    """主函数"""
    parser = argparse.ArgumentParser(
        description='性能问题检测集成工具 - 整合模型预测、静态检测和LLM检测',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
使用示例:
  # 检测单个仓库(所有检测器)
  python integrated_perf_detector.py --repo-path /path/to/repo
  
  # 检测单个仓库的指定commit
  python integrated_perf_detector.py --repo-path /path/to/repo --commit-id abc123
  
  # 检测多个仓库
  python integrated_perf_detector.py --parent-dir /path/to/repos
  
  # 只启用特定检测器
  python integrated_perf_detector.py --repo-path /path/to/repo --disable-llm --disable-loop-invariant
  
  # 指定输出目录
  python integrated_perf_detector.py --repo-path /path/to/repo --output-dir ./my_results
        """
    )
    
    # 基本参数
    parser.add_argument('--repo-path', type=str, help='单个仓库路径')
    parser.add_argument('--parent-dir', type=str, help='包含多个仓库的父目录(优先级低于--repo-path)')
    parser.add_argument('--commit-id', type=str, help='要检测的提交ID (默认: HEAD)')
    parser.add_argument('--output-dir', type=str, default='detection_results', 
                       help='结果输出目录 (默认: detection_results)')
    
    # 检测器开关
    parser.add_argument('--disable-model', action='store_true', help='禁用模型预测')
    parser.add_argument('--disable-static-onebyone', action='store_true', help='禁用静态检测-OneByOne')
    parser.add_argument('--disable-loop-invariant', action='store_true', help='禁用循环不变检测')
    parser.add_argument('--disable-llm', action='store_true', help='禁用LLM检测')
    
    # LLM参数
    parser.add_argument('--llm-model', type=str, default='Qwen-S-pro',
                       help='LLM模型名称 (默认: Qwen-S-pro, 可选: DeepSeek-R1)')
    
    args = parser.parse_args()
    
    # 参数验证
    if not args.repo_path and not args.parent_dir:
        # 使用默认目录
        args.parent_dir = PREDICT_TARGET_REPOS_DIR
        logger.info(f"未指定仓库路径,使用默认目录: {args.parent_dir}")
    
    # 创建集成检测器
    detector = IntegratedPerfDetector(output_dir=args.output_dir)
    
    # 执行检测
    if args.repo_path:
        # 单个仓库检测
        detector.detect_single_repo(
            repo_path=args.repo_path,
            commit_id=args.commit_id,
            enable_model=not args.disable_model,
            enable_static_onebyone=not args.disable_static_onebyone,
            enable_loop_invariant=not args.disable_loop_invariant,
            enable_llm=not args.disable_llm,
            llm_model=args.llm_model
        )
    else:
        # 多个仓库检测
        detector.detect_multiple_repos(
            parent_dir=args.parent_dir,
            commit_id=args.commit_id,
            enable_model=not args.disable_model,
            enable_static_onebyone=not args.disable_static_onebyone,
            enable_loop_invariant=not args.disable_loop_invariant,
            enable_llm=not args.disable_llm,
            llm_model=args.llm_model
        )


if __name__ == "__main__":
    main()
