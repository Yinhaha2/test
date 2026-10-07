import os
import json
import argparse
from tree_sitter import Language, Parser
import sys
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
import threading

# Add project path
sys.path.append(str(Path(__file__).resolve().parents[4]))

# 尝试导入 tree-sitter-languages
# FIXME: 使用项目的环境配置后，是不需要依赖 tree-sitter-languages 包的
try:
    from tree_sitter_languages import get_language
    USE_TREE_SITTER_LANGUAGES = True
except ImportError:
    # 回退到单独的 tree_sitter_c 和 tree_sitter_cpp 包
    try:
        import tree_sitter_c
        import tree_sitter_cpp
        USE_TREE_SITTER_LANGUAGES = False
    except ImportError:
        raise ImportError(
            "需要安装 tree-sitter 语言包。请运行以下命令之一：\n"
            "  pip install tree-sitter-languages  # 推荐\n"
            "  或\n"
            "  pip install tree-sitter-c tree-sitter-cpp"
        )

from cpp.scripts.staticdetect.detect.loop_memory_access import detect as loop_memory_detect
from cpp.scripts.staticdetect.detect.loop_invariant_code import detect as loop_invariant_detect
from cpp.scripts.staticdetect.detect.detect_call_cycle import (
    detect as call_cycle_detect,
    clear_call_graph,
    detect_call_cycles
) 

# ==================== 配置开关 ====================
# 循环不变代码检测开关（默认禁用，因为误报较多）
# True = 启用，False = 禁用
ENABLE_INVARIANT_CODE_DETECTION = False
# =================================================

# 支持的C/C++文件扩展名
EXTENSIONS = ['.c', '.cpp', '.cc', '.cxx', '.h', '.hpp', '.hxx']

# 路径设置（从根目录的Constant导入统一路径）
from cpp.scripts.Constant import (
    target_dir as TARGET_DIR,
    detection_results_file as RESULT_PATH,
    staticmetric_dir as DATA_DIR
)

# 加载C和C++语言（优先使用 tree-sitter-languages，回退到单独的包）
if USE_TREE_SITTER_LANGUAGES:
    C_LANGUAGE = get_language('c')
    CPP_LANGUAGE = get_language('cpp')
else:
    C_LANGUAGE = Language(tree_sitter_c.language())
    CPP_LANGUAGE = Language(tree_sitter_cpp.language())

# 文件扩展名到tree-sitter语言的映射
def get_language(filename):
    ext = os.path.splitext(filename)[1].lower()
    if ext in ['.c', '.h']: return C_LANGUAGE
    if ext in ['.cpp', '.cc', '.cxx', '.hpp', '.hxx']: return CPP_LANGUAGE
    return None

def parse_file(filepath, language):
    """
    解析文件，每个线程使用独立的 Parser 实例以确保线程安全
    """
    parser = Parser(language)
    try:
        with open(filepath, 'r', encoding='utf-8', errors='ignore') as f:
            code = f.read()
        tree = parser.parse(bytes(code, 'utf8'))
        if tree is None:
            raise ValueError("Parsing returned None")
        return tree, code
    except Exception as e:
        # 提供更详细的错误信息
        raise ValueError(f"Parsing failed for {filepath}: {str(e)}") from e

def node_to_dict(node, code):
    d = {
        'type': node.type,
        'start_point': node.start_point,
        'end_point': node.end_point,
        'children': [node_to_dict(child, code) for child in node.children]
    }
    return d

# 线程锁，用于保护共享资源
stats_lock = threading.Lock()
results_lock = threading.Lock()

def process_single_file(fpath, fname, min_loop_depth, enable_invariant_code):
    """
    处理单个文件的线程安全函数
    
    Returns:
        tuple: (results, stats_update, success)
    """
    results = []
    stats_update = {
        'processed': False,
        'skipped': False,
        'issues_count': 0,
        'loop_memory_issues': 0,
        'loop_invariant_issues': 0,
        'nesting_levels': {}
    }
    
    lang = get_language(fname)
    if lang is None:
        print(f"⚠️  跳过不支持的文件: {fname}")
        stats_update['skipped'] = True
        return results, stats_update, False
    
    try:
        tree, code = parse_file(fpath, lang)
        ast_dict = node_to_dict(tree.root_node, code)
        
        # 调用性能反模式检测（支持嵌套循环），传入循环深度配置
        file_results = loop_memory_detect(ast_dict, code, fpath, min_loop_depth=min_loop_depth)
        
        # 可选：循环不变代码检测（通过代码开关控制）
        if enable_invariant_code:
            invariant_results = loop_invariant_detect(ast_dict, code, fpath, min_loop_depth=min_loop_depth)
            if invariant_results:
                stats_update['loop_invariant_issues'] = len(invariant_results)
                file_results.extend(invariant_results)
        
        # 收集调用关系（使用 JSONL append 模式，无需锁保护）
        call_cycle_detect(ast_dict, code, fpath)  # 这里只收集，不返回结果
        
        # 统计检测结果
        if file_results:
            stats_update['processed'] = True
            stats_update['issues_count'] = len(file_results)
            stats_update['loop_memory_issues'] = len(file_results)
            
            # 统计嵌套层级
            for result in file_results:
                if 'details' in result and 'nesting_level' in result['details']:
                    level = result['details']['nesting_level']
                    stats_update['nesting_levels'][level] = stats_update['nesting_levels'].get(level, 0) + 1
            
            print(f"⚠️ {fname}: 检测到 {len(file_results)} 个性能问题")
            results.extend(file_results)
        else:
            stats_update['processed'] = True
            print(f"✅ {fname}: 无性能问题")
        
        return results, stats_update, True
        
    except Exception as e:
        # 使用锁保护错误输出，避免混乱
        error_msg = str(e)
        # 如果错误信息太长，截断
        if len(error_msg) > 200:
            error_msg = error_msg[:200] + "..."
        print(f"❌ 处理文件 {fname} 时出错: {error_msg}")
        stats_update['skipped'] = True
        return results, stats_update, False

def main(args=None):
    """
    主函数
    
    Args:
        args: 可选的参数列表（用于从其他脚本调用时传递参数）
              如果为None，则从sys.argv解析命令行参数
    """
    # 解析命令行参数
    parser = argparse.ArgumentParser(
        description='静态性能反模式检测工具',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
循环深度配置说明:
  --min-loop-depth 1  : 检测所有循环（单层及以上）- 全面检查
  --min-loop-depth 2  : 检测双重循环及以上（默认）- 性能优化推荐
  --min-loop-depth 3  : 检测三重循环及以上 - 关键瓶颈排查

循环不变代码检测:
  在代码开头修改 ENABLE_INVARIANT_CODE_DETECTION 开关
  True = 启用, False = 禁用（默认）
  
示例:
  python3 detectmain.py                    # 使用默认配置（双重循环及以上，自动检测CPU核心数）
  python3 detectmain.py --min-loop-depth 1 # 检测所有循环
  python3 detectmain.py --min-loop-depth 3 # 只检测三重循环及以上
  python3 detectmain.py --threads 4       # 使用4个线程并行处理
  python3 detectmain.py --threads 1        # 禁用多线程，使用单线程模式
        """
    )
    parser.add_argument(
        '--min-loop-depth',
        type=int,
        default=2,
        choices=[1, 2, 3, 4, 5, 6, 7, 8, 9, 10],
        help='最小循环嵌套深度 (默认: 2 = 双重循环及以上)'
    )
    parser.add_argument(
        '--threads',
        type=int,
        default=None,
        help='并行处理的线程数 (默认: 自动检测CPU核心数，设为1则禁用多线程)'
    )
    # 如果提供了args参数，使用它；否则从sys.argv解析
    if args is None:
        args = parser.parse_args()
    else:
        args = parser.parse_args(args)
    
    # 使用代码中配置的开关（不再通过命令行参数）
    enable_invariant_code = ENABLE_INVARIANT_CODE_DETECTION
    
    all_results = []
    detection_stats = {
        'total_files': 0,
        'processed_files': 0,
        'skipped_files': 0,
        'total_issues': 0,
        'loop_memory_issues': 0,
        'loop_invariant_issues': 0,
        'call_cycle_issues': 0,
        'nesting_levels': {},
        'config': {
            'min_loop_depth': args.min_loop_depth,
            'enable_invariant_code': enable_invariant_code
        }
    }
    
    # 1. 清空之前的调用关系文件（由run_detection.py统一处理，这里只做保险清理）
    clear_call_graph()
    
    # 确定线程数
    if args.threads is None:
        import os as os_module
        max_workers = int(os_module.cpu_count() / 2) or 4
    elif args.threads == 1:
        max_workers = 1  # 禁用多线程
    else:
        max_workers = max(1, args.threads)
    
    print("🔍 开始性能反模式检测...")
    print("=" * 60)
    print(f"📋 配置信息:")
    print(f"  - 最小循环深度: {args.min_loop_depth} 层")
    print(f"  - 循环不变代码检测: {'启用' if enable_invariant_code else '禁用'}")
    print(f"  - 并行线程数: {max_workers}")
    print("=" * 60)
    
    # 2. 收集所有需要处理的文件
    file_list = []
    for root, _, files in os.walk(TARGET_DIR):
        for fname in files:
            if any(fname.lower().endswith(ext) for ext in EXTENSIONS):
                detection_stats['total_files'] += 1
                fpath = os.path.join(root, fname)
                file_list.append((fpath, fname))
    
    # 3. 使用多线程或单线程处理文件
    if max_workers == 1:
        # 单线程模式（保持原有逻辑）
        for fpath, fname in file_list:
            file_results, stats_update, success = process_single_file(
                fpath, fname, args.min_loop_depth, enable_invariant_code
            )
            
            # 更新统计信息
            if stats_update['skipped']:
                detection_stats['skipped_files'] += 1
            elif stats_update['processed']:
                detection_stats['processed_files'] += 1
                detection_stats['total_issues'] += stats_update['issues_count']
                detection_stats['loop_memory_issues'] += stats_update['loop_memory_issues']
                detection_stats['loop_invariant_issues'] += stats_update['loop_invariant_issues']
                
                # 更新嵌套层级统计
                for level, count in stats_update['nesting_levels'].items():
                    detection_stats['nesting_levels'][level] = detection_stats['nesting_levels'].get(level, 0) + count
            
            # 添加结果
            if file_results:
                all_results.extend(file_results)
    else:
        # 多线程模式
        print(f"🚀 使用 {max_workers} 个线程并行处理 {len(file_list)} 个文件...\n")
        
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            # 提交所有任务
            future_to_file = {
                executor.submit(process_single_file, fpath, fname, args.min_loop_depth, enable_invariant_code): (fpath, fname)
                for fpath, fname in file_list
            }
            
            # 处理完成的任务
            completed = 0
            for future in as_completed(future_to_file):
                completed += 1
                fpath, fname = future_to_file[future]
                
                try:
                    file_results, stats_update, success = future.result()
                    
                    # 线程安全地更新统计信息
                    with stats_lock:
                        if stats_update['skipped']:
                            detection_stats['skipped_files'] += 1
                        elif stats_update['processed']:
                            detection_stats['processed_files'] += 1
                            detection_stats['total_issues'] += stats_update['issues_count']
                            detection_stats['loop_memory_issues'] += stats_update['loop_memory_issues']
                            detection_stats['loop_invariant_issues'] += stats_update['loop_invariant_issues']
                            
                            # 更新嵌套层级统计
                            for level, count in stats_update['nesting_levels'].items():
                                detection_stats['nesting_levels'][level] = detection_stats['nesting_levels'].get(level, 0) + count
                    
                    # 线程安全地添加结果
                    if file_results:
                        with results_lock:
                            all_results.extend(file_results)
                    
                    # 显示进度
                    if completed % max(1, len(file_list) // 10) == 0 or completed == len(file_list):
                        print(f"📊 进度: {completed}/{len(file_list)} 文件已处理")
                            
                except Exception as e:
                    print(f"❌ 处理文件 {fname} 时发生异常: {e}")
                    with stats_lock:
                        detection_stats['skipped_files'] += 1

    # 3. 所有文件处理完成后，统一进行循环检测
    print("\n🔄 检测调用循环...")
    cycle_results = detect_call_cycles()
    if cycle_results:
        detection_stats['call_cycle_issues'] = len(cycle_results)
        detection_stats['total_issues'] += len(cycle_results)
        print(f"⚠️ 检测到 {len(cycle_results)} 个调用循环问题")
    all_results.extend(cycle_results)
    
    # 4. 输出检测统计信息
    print("\n📊 检测统计:")
    print("=" * 60)
    print(f"配置: 最小循环深度 = {args.min_loop_depth} 层")
    print(f"总文件数: {detection_stats['total_files']}")
    print(f"处理文件数: {detection_stats['processed_files']}")
    print(f"跳过文件数: {detection_stats['skipped_files']}")
    print(f"总问题数: {detection_stats['total_issues']}")
    print(f"循环访存问题: {detection_stats['loop_memory_issues']}")
    if enable_invariant_code:
        print(f"循环不变代码问题: {detection_stats['loop_invariant_issues']}")
    print(f"调用循环问题: {detection_stats['call_cycle_issues']}")
    
    if detection_stats['nesting_levels']:
        print(f"\n🏗️  嵌套循环统计:")
        for level, count in sorted(detection_stats['nesting_levels'].items()):
            print(f"  第{level}层循环: {count} 个问题")
    
    # 5. 输出所有检测结果到result/detection_results.jsonl
    if all_results:
        os.makedirs(os.path.dirname(RESULT_PATH), exist_ok=True)
        with open(RESULT_PATH, 'w', encoding='utf-8') as rf:  # 使用'w'模式覆盖之前的结果
            for item in all_results:
                rf.write(json.dumps(item, ensure_ascii=False) + '\n')
        print(f"\n💾 检测结果已保存到: {RESULT_PATH}")
    else:
        print("\n✅ 未检测到性能反模式。")

if __name__ == '__main__':
    main() 
