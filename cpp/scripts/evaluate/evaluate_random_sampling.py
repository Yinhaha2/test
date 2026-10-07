#!/usr/bin/env python3
"""
随机抽样性能退化检测评估脚本
评估随机抽样30个测试用例检测性能退化的效果
针对后20个commit，每个commit进行10次独立实验
"""

import json
import pandas as pd
import numpy as np
import os
import random
import csv
from datetime import datetime
from collections import defaultdict

# ==================== 路径设置 ====================
# 添加scripts目录到路径，以便从根目录导入Constant
_SCRIPTS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _SCRIPTS_DIR)

# 从根目录的Constant导入路径常量
from cpp.scripts.Constant import performance_file as PERFORMANCE_FILE, bmk_file as BMK_FILE, evaluate_result_dir as RESULT_DIR, recommend_result_dir as RECOMMEND_RESULT_DIR

# ==================== 配置常量 ====================
TRAIN_COMMITS_COUNT = 35  # 前35个commit作为训练集
TEST_COMMITS_COUNT = 20   # 后20个commit作为测试集
SAMPLE_SIZE = 30          # 每次随机抽样的测试用例数量
NUM_EXPERIMENTS = 10      # 每个commit的独立实验次数

# Top-N统计的N值列表
TOP_N_LIST = [3, 5, 10, 15, 20, 25]
# 耗时排序统计的N值列表
RUNTIME_TOP_N_LIST = [3, 5, 10, 15, 20, 25, 30]

# 性能退化标准（参考analyze_commit_comprehensive.py）
SEVERE_DEGRADATION_THRESHOLD = -20.0  # 严重退化: events_change ≤ -20%
MILD_DEGRADATION_THRESHOLD = -10.0    # 轻度退化: -20% < events_change < -10%


def load_bmk_list(bmk_file):
    """加载BMK测试用例列表"""
    with open(bmk_file, 'r') as f:
        bmk_list = [line.strip() for line in f if line.strip()]
    # 去掉.sh后缀以匹配性能文件中的test_case名称
    bmk_list = [bmk.replace('.sh', '') if bmk.endswith('.sh') else bmk for bmk in bmk_list]
    return bmk_list


def load_performance_data():
    """加载性能数据"""
    performance_data = pd.read_csv(PERFORMANCE_FILE)
    return performance_data


def load_model_results(filename):
    """加载模型推荐结果"""
    # 从recommend模块的result目录加载模型结果
    model_file = os.path.join(RECOMMEND_RESULT_DIR, filename)
    if not os.path.exists(model_file):
        raise FileNotFoundError(f"模型结果文件不存在: {model_file}")
    with open(model_file, 'r', encoding='utf-8') as f:
        model_data = json.load(f)
    return model_data


def get_available_commits(performance_data):
    """获取可用的commit列表"""
    available_commits = list(performance_data['commit_hash'].unique())
    return available_commits


def get_test_commits(available_commits):
    """获取后20个测试commits"""
    test_commits = available_commits[TRAIN_COMMITS_COUNT:TRAIN_COMMITS_COUNT+TEST_COMMITS_COUNT]
    return test_commits


def get_baseline_commit(available_commits):
    """获取基线commit（第一个commit）"""
    return available_commits[0]


def calculate_events_change(current_events_per_sec, baseline_events_per_sec):
    """计算events_change百分比"""
    if pd.isna(baseline_events_per_sec) or baseline_events_per_sec <= 0:
        return None  # 无法计算
    
    if pd.isna(current_events_per_sec):
        return None  # 当前性能数据缺失
    
    events_change = (current_events_per_sec - baseline_events_per_sec) / baseline_events_per_sec * 100
    return events_change


def classify_performance_change(events_change):
    """分类性能变化"""
    if events_change is None:
        return 'no_degradation'  # 数据缺失认定为无退化
    
    if events_change <= SEVERE_DEGRADATION_THRESHOLD:
        return 'severe_degradation'  # 严重退化 (≤-20%)
    elif events_change < MILD_DEGRADATION_THRESHOLD:
        return 'mild_degradation'  # 轻度退化 (-20% to -10%)
    else:
        return 'no_degradation'  # 无退化 (≥-10%)


def has_degradation(events_change):
    """判断是否存在性能退化（严重或轻度）"""
    if events_change is None:
        return False  # 数据缺失认定为无退化
    return events_change < MILD_DEGRADATION_THRESHOLD


def calculate_runtime_overhead(test_cases, commit_performance, baseline_performance, first_degradation_position):
    """
    计算运行开销百分比：找到第一个性能退化的时间占全量时间的占比
    
    Args:
        test_cases: 测试用例列表
        commit_performance: 该commit的性能数据DataFrame
        baseline_performance: 基线性能字典
        first_degradation_position: 第一个性能退化的位置（1-based），None表示未发现
    
    Returns:
        float: 运行开销百分比（0-1之间），如果没有性能退化则返回1.0（100%）
    """
    if not test_cases:
        return 1.0  # 如果没有测试用例，返回100%
    
    # 如果没有找到性能退化，返回100%
    if first_degradation_position is None:
        return 1.0
    
    # 计算每个测试用例的运行时间（使用latency_95th_percentile）
    total_time = 0.0
    time_to_first_degradation = 0.0
    
    for position, test_case in enumerate(test_cases, start=1):
        # 查找该测试用例的性能数据
        test_perf = commit_performance[commit_performance['test_case'] == test_case]
        
        if len(test_perf) == 0:
            # 如果没有性能数据，跳过（不计入时间）
            continue
        
        # 获取运行时间（latency_95th_percentile）
        latency_95th = test_perf['latency_95th_percentile'].iloc[0]
        if pd.isna(latency_95th) or latency_95th <= 0:
            # 如果延迟数据无效，跳过
            continue
        
        total_time += latency_95th
        
        # 累计到第一个性能退化位置的时间
        if position <= first_degradation_position:
            time_to_first_degradation += latency_95th
    
    # 如果总时间为0，返回100%
    if total_time == 0:
        return 1.0
    
    # 计算运行开销百分比
    overhead = time_to_first_degradation / total_time
    return overhead


def get_sorted_predictions(commit_hash, model_data, model_type='basic'):
    """获取排序后的预测列表"""
    commit_info = model_data.get(commit_hash, {})
    
    if not commit_info:
        return []
    
    if model_type == 'benefit':
        all_preds = commit_info.get('all_predictions', [])
        if all_preds:
            if any('benefit_rank' in pred for pred in all_preds):
                preds = [pred for pred in all_preds if 'benefit_rank' in pred]
                preds.sort(key=lambda p: p.get('benefit_rank', float('inf')))
            else:
                preds = sorted(all_preds, key=lambda p: p.get('regression_risk', 0), reverse=True)
            return preds
    else:  # basic 模型默认使用all_predictions按风险排序
        all_preds = commit_info.get('all_predictions', [])
        if all_preds:
            preds = sorted(all_preds, key=lambda p: p.get('regression_risk', 0), reverse=True)
            return preds
        else:
            recs = commit_info.get('recommendations', [])
            if recs:
                recs = sorted(recs, key=lambda r: r.get('combined_score', 0), reverse=True)
                return recs
    
    return []


def find_first_degradation_rank(commit_hash, model_data, model_type='basic'):
    """找到第一个性能退化的测试用例排名（1-based）"""
    sorted_preds = get_sorted_predictions(commit_hash, model_data, model_type)
    
    for rank, pred in enumerate(sorted_preds, start=1):
        if pred.get('actual_regression', 0) == 1:
            return rank
    
    return None  # 没有找到性能退化


def find_first_degradation_rank_with_overhead(commit_hash, model_data, performance_data, baseline_performance, model_type='basic', top_n=None):
    """
    找到第一个性能退化的测试用例排名，并计算运行开销
    
    Args:
        commit_hash: commit hash
        model_data: 模型推荐结果
        performance_data: 性能数据DataFrame
        baseline_performance: 基线性能字典
        model_type: 模型类型
        top_n: 如果指定，只考虑前N个推荐
    
    Returns:
        tuple: (rank, overhead) rank是第一个退化的排名（1-based），overhead是运行开销百分比
    """
    sorted_preds = get_sorted_predictions(commit_hash, model_data, model_type)
    
    if top_n is not None:
        sorted_preds = sorted_preds[:top_n]
    
    # 获取该commit的性能数据
    commit_performance = performance_data[performance_data['commit_hash'] == commit_hash]
    
    # 找到第一个性能退化的位置
    first_degradation_position = None
    test_cases = []
    
    for rank, pred in enumerate(sorted_preds, start=1):
        test_case = pred.get('test_case', '')
        if not test_case:
            continue
        
        test_cases.append(test_case)
        
        # 检查是否有性能退化
        if pred.get('actual_regression', 0) == 1:
            if first_degradation_position is None:
                first_degradation_position = rank
    
    # 计算运行开销
    overhead = calculate_runtime_overhead(test_cases, commit_performance, baseline_performance, first_degradation_position)
    
    return first_degradation_position, overhead


def compute_model_topn_stats(commit_hash, model_data, performance_data, baseline_performance, top_n=30, model_type='basic'):
    """计算模型推荐Top-N的性能退化情况，包括运行开销"""
    sorted_preds = get_sorted_predictions(commit_hash, model_data, model_type)
    top_recommendations = sorted_preds[:top_n]
    total = len(top_recommendations)

    if total == 0:
        return {
            'count': 0,
            'total': 0,
            'rate': 0.0,
            'runtime_overhead': 1.0
        }
    
    degradation_count = sum(1 for rec in top_recommendations if rec.get('actual_regression', 0) == 1)
    
    # 找到第一个性能退化的位置
    first_degradation_position = None
    test_cases = []
    for rank, rec in enumerate(top_recommendations, start=1):
        test_case = rec.get('test_case', '')
        if test_case:
            test_cases.append(test_case)
            if rec.get('actual_regression', 0) == 1 and first_degradation_position is None:
                first_degradation_position = rank
    
    # 获取该commit的性能数据
    commit_performance = performance_data[performance_data['commit_hash'] == commit_hash]
    
    # 计算运行开销
    runtime_overhead = calculate_runtime_overhead(test_cases, commit_performance, baseline_performance, first_degradation_position)
    
    return {
        'count': degradation_count,
        'total': total,
        'rate': degradation_count / total if total > 0 else 0.0,
        'runtime_overhead': runtime_overhead
    }


def compute_model_multiple_topn_stats(commit_hash, model_data, performance_data, baseline_performance, top_n_list, model_type='basic'):
    """计算多个Top-N的性能退化情况，包括运行开销"""
    sorted_preds = get_sorted_predictions(commit_hash, model_data, model_type)
    results = {}
    
    # 获取该commit的性能数据
    commit_performance = performance_data[performance_data['commit_hash'] == commit_hash]
    
    for top_n in top_n_list:
        top_recommendations = sorted_preds[:top_n]
        total = len(top_recommendations)
        degradation_count = sum(1 for rec in top_recommendations if rec.get('actual_regression', 0) == 1)
        
        # 找到第一个性能退化的位置
        first_degradation_position = None
        test_cases = []
        for rank, rec in enumerate(top_recommendations, start=1):
            test_case = rec.get('test_case', '')
            if test_case:
                test_cases.append(test_case)
                if rec.get('actual_regression', 0) == 1 and first_degradation_position is None:
                    first_degradation_position = rank
        
        # 计算运行开销
        overhead = calculate_runtime_overhead(test_cases, commit_performance, baseline_performance, first_degradation_position)
        
        results[top_n] = {
            'count': degradation_count,
            'total': total,
            'rate': degradation_count / total if total > 0 else 0.0,
            'runtime_overhead': overhead
        }
    
    return results


def compute_runtime_based_stats(commit_hash, bmk_list, performance_data, baseline_performance, top_n_list, sort_order='max'):
    """
    按耗时最大/最小排序统计前N个测试用例的性能退化数量
    
    Args:
        commit_hash: commit hash
        bmk_list: 测试用例列表
        performance_data: 性能数据DataFrame
        baseline_performance: 基线性能字典
        top_n_list: Top-N列表
        sort_order: 'max' 表示耗时最大，'min' 表示耗时最小
    
    Returns:
        dict: {top_n: {'count': ..., 'total': ..., 'rate': ..., 'first_degradation_position': ...}}
    """
    # 获取该commit的性能数据
    commit_performance = performance_data[performance_data['commit_hash'] == commit_hash]
    
    # 构建测试用例耗时列表
    bmk_runtime_list = []
    for bmk in bmk_list:
        bmk_perf = commit_performance[commit_performance['test_case'] == bmk]
        if len(bmk_perf) > 0:
            runtime = bmk_perf['time_elapsed'].iloc[0]
            if not pd.isna(runtime):
                bmk_runtime_list.append({
                    'test_case': bmk,
                    'runtime': runtime
                })
    
    # 按耗时排序
    if sort_order == 'max':
        bmk_runtime_list.sort(key=lambda x: x['runtime'], reverse=True)
    else:  # min
        bmk_runtime_list.sort(key=lambda x: x['runtime'], reverse=False)
    
        # 计算每个Top-N的性能退化数量和第一个退化位置
    results = {}
    for top_n in top_n_list:
        top_bmks = bmk_runtime_list[:top_n]
        degradation_count = 0
        total_count = len(top_bmks)
        first_degradation_position = None  # 记录第一个性能退化的位置（1-based）
        test_cases = []  # 用于计算运行开销
        
        for position, bmk_info in enumerate(top_bmks, start=1):
            bmk = bmk_info['test_case']
            test_cases.append(bmk)
            bmk_perf = commit_performance[commit_performance['test_case'] == bmk]
            
            if len(bmk_perf) == 0:
                continue
            
            current_events_per_sec = bmk_perf['events_per_sec'].iloc[0]
            baseline_events_per_sec = baseline_performance.get(bmk)
            events_change = calculate_events_change(current_events_per_sec, baseline_events_per_sec)
            
            if has_degradation(events_change):
                degradation_count += 1
                # 记录第一个性能退化的位置
                if first_degradation_position is None:
                    first_degradation_position = position
        
        # 计算运行开销
        runtime_overhead = calculate_runtime_overhead(test_cases, commit_performance, baseline_performance, first_degradation_position)
        
        results[top_n] = {
            'count': degradation_count,
            'total': total_count,
            'rate': degradation_count / total_count if total_count > 0 else 0.0,
            'first_degradation_position': first_degradation_position,  # 第一个性能退化的位置，None表示未发现
            'runtime_overhead': runtime_overhead  # 运行开销百分比
        }
    
    return results


def evaluate_random_sampling_for_commit(commit_hash, bmk_list, performance_data, baseline_performance):
    """对单个commit进行随机抽样评估"""
    results = []
    
    # 获取该commit的性能数据
    commit_performance = performance_data[performance_data['commit_hash'] == commit_hash]
    
    for experiment_idx in range(NUM_EXPERIMENTS):
        # 随机抽样30个测试用例
        sampled_bmks = random.sample(bmk_list, min(SAMPLE_SIZE, len(bmk_list)))
        
        degradation_count = 0
        total_count = 0
        first_degradation_position = None  # 记录第一个性能退化的位置（1-based）
        
        for position, bmk in enumerate(sampled_bmks, start=1):
            # 查找该commit的该测试用例的性能数据
            bmk_perf = commit_performance[commit_performance['test_case'] == bmk]
            
            if len(bmk_perf) == 0:
                # 如果性能文件中没有该commit的某个测试性能信息，则认定无性能退化
                degradation_count += 0
                total_count += 1
                continue
            
            # 获取当前性能
            current_events_per_sec = bmk_perf['events_per_sec'].iloc[0]
            
            # 获取基线性能
            baseline_events_per_sec = baseline_performance.get(bmk)
            
            # 计算性能变化
            events_change = calculate_events_change(current_events_per_sec, baseline_events_per_sec)
            
            # 判断是否存在性能退化
            if has_degradation(events_change):
                degradation_count += 1
                # 记录第一个性能退化的位置
                if first_degradation_position is None:
                    first_degradation_position = position
            
            total_count += 1
        
        # 计算运行开销
        runtime_overhead = calculate_runtime_overhead(sampled_bmks, commit_performance, baseline_performance, first_degradation_position)
        
        # 计算该次实验的性能退化比例
        degradation_rate = degradation_count / total_count if total_count > 0 else 0
        results.append({
            'experiment': experiment_idx + 1,
            'degradation_count': degradation_count,
            'total_count': total_count,
            'degradation_rate': degradation_rate,
            'first_degradation_position': first_degradation_position,  # 第一个性能退化的位置，None表示未发现
            'runtime_overhead': runtime_overhead  # 运行开销百分比
        })
    
    return results


def evaluate_all_commits():
    """评估所有测试commits"""
    print("="*80)
    print("随机抽样性能退化检测评估")
    print("="*80)
    
    # 加载数据
    print("\n1. 加载数据...")
    bmk_list = load_bmk_list(BMK_FILE)
    print(f"   ✓ 加载了 {len(bmk_list)} 个BMK测试用例")
    
    performance_data = load_performance_data()
    print(f"   ✓ 加载了 {len(performance_data)} 条性能记录")
    
    # 获取commits
    available_commits = get_available_commits(performance_data)
    print(f"   ✓ 发现 {len(available_commits)} 个可用commits")
    
    test_commits = get_test_commits(available_commits)
    print(f"   ✓ 测试commits: 后 {len(test_commits)} 个commits")
    
    baseline_commit = get_baseline_commit(available_commits)
    print(f"   ✓ 基线commit: {baseline_commit[:8]}")
    
    # 计算基线性能
    print("\n2. 计算基线性能...")
    baseline_performance_data = performance_data[performance_data['commit_hash'] == baseline_commit]
    baseline_performance = {}
    for _, row in baseline_performance_data.iterrows():
        baseline_performance[row['test_case']] = row['events_per_sec']
    print(f"   ✓ 基线性能包含 {len(baseline_performance)} 个测试用例")
    
    # 加载模型推荐结果
    print("\n3. 加载模型推荐结果...")
    model_basic_data = load_model_results('final_bmk_basic_20.json')
    model_benefit_data = load_model_results('final_bmk_benefit_20.json')
    print(f"   ✓ 加载基础模型推荐结果: {len(model_basic_data)} 个commit")
    print(f"   ✓ 加载效益模型推荐结果: {len(model_benefit_data)} 个commit")

    # 评估每个commit
    print("\n4. 开始评估各commit...")
    all_results = {}
    
    for commit_idx, commit_hash in enumerate(test_commits, 1):
        print(f"\n   处理commit {commit_idx}/{len(test_commits)}: {commit_hash[:8]}...")
        
        results = evaluate_random_sampling_for_commit(
            commit_hash, bmk_list, performance_data, baseline_performance
        )
        
        # 计算平均性能退化比例
        avg_degradation_rate = np.mean([r['degradation_rate'] for r in results])
        
        # 计算平均发现第一个性能退化的位置
        first_degradation_positions = [r['first_degradation_position'] for r in results if r['first_degradation_position'] is not None]
        avg_first_degradation_position = np.mean(first_degradation_positions) if first_degradation_positions else None
        
        # 计算平均运行开销
        runtime_overheads = [r['runtime_overhead'] for r in results]
        avg_runtime_overhead = np.mean(runtime_overheads) if runtime_overheads else 1.0
        
        all_results[commit_hash] = {
            'results': results,
            'avg_degradation_rate': avg_degradation_rate,
            'avg_first_degradation_position': avg_first_degradation_position,
            'avg_runtime_overhead': avg_runtime_overhead
        }

        # 计算模型Top-N推荐的性能退化表现（包括运行开销）
        model_basic_stats = compute_model_topn_stats(commit_hash, model_basic_data, performance_data, baseline_performance, top_n=SAMPLE_SIZE, model_type='basic')
        model_benefit_stats = compute_model_topn_stats(commit_hash, model_benefit_data, performance_data, baseline_performance, top_n=SAMPLE_SIZE, model_type='benefit')
        all_results[commit_hash]['model_basic'] = model_basic_stats
        all_results[commit_hash]['model_benefit'] = model_benefit_stats
        
        # 找到第一个性能退化的排名
        first_degradation_rank_basic = find_first_degradation_rank(commit_hash, model_basic_data, model_type='basic')
        first_degradation_rank_benefit = find_first_degradation_rank(commit_hash, model_benefit_data, model_type='benefit')
        all_results[commit_hash]['first_degradation_rank_basic'] = first_degradation_rank_basic
        all_results[commit_hash]['first_degradation_rank_benefit'] = first_degradation_rank_benefit
        
        # 计算多个Top-N的性能退化统计（包括运行开销）
        model_basic_multiple_topn = compute_model_multiple_topn_stats(commit_hash, model_basic_data, performance_data, baseline_performance, TOP_N_LIST, model_type='basic')
        model_benefit_multiple_topn = compute_model_multiple_topn_stats(commit_hash, model_benefit_data, performance_data, baseline_performance, TOP_N_LIST, model_type='benefit')
        all_results[commit_hash]['model_basic_multiple_topn'] = model_basic_multiple_topn
        all_results[commit_hash]['model_benefit_multiple_topn'] = model_benefit_multiple_topn
        
        # 计算按耗时排序的性能退化统计（最大耗时）
        runtime_max_stats = compute_runtime_based_stats(
            commit_hash, bmk_list, performance_data, baseline_performance, 
            RUNTIME_TOP_N_LIST, sort_order='max'
        )
        all_results[commit_hash]['runtime_max_stats'] = runtime_max_stats
        
        # 计算按耗时排序的性能退化统计（最小耗时）
        runtime_min_stats = compute_runtime_based_stats(
            commit_hash, bmk_list, performance_data, baseline_performance, 
            RUNTIME_TOP_N_LIST, sort_order='min'
        )
        all_results[commit_hash]['runtime_min_stats'] = runtime_min_stats

        print(f"     随机抽样平均退化比例: {avg_degradation_rate:.2%}")
        if avg_first_degradation_position:
            print(f"     随机抽样平均发现第一个退化位置: {avg_first_degradation_position:.1f}")
        else:
            print(f"     随机抽样平均发现第一个退化位置: 未发现")
        print(f"     基础模型Top{SAMPLE_SIZE}退化比例: {model_basic_stats['rate']:.2%} ({model_basic_stats['count']}/{model_basic_stats['total']})")
        print(f"     效益模型Top{SAMPLE_SIZE}退化比例: {model_benefit_stats['rate']:.2%} ({model_benefit_stats['count']}/{model_benefit_stats['total']})")
        if first_degradation_rank_basic:
            print(f"     基础模型最早退化排名: {first_degradation_rank_basic}")
        if first_degradation_rank_benefit:
            print(f"     效益模型最早退化排名: {first_degradation_rank_benefit}")
    
    return all_results, test_commits


def generate_report(all_results, test_commits):
    """生成评估报告"""
    print("\n5. 生成评估报告...")
    
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    report_file = os.path.join(RESULT_DIR, f'baseline_evaluation_{timestamp}.md')
    
    with open(report_file, 'w', encoding='utf-8') as f:
        f.write("# 性能退化检测基线评估报告\n\n")
        f.write(f"**生成时间**: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n\n")
        
        f.write("## 评估说明\n\n")
        f.write("- **评估方法**: 对每个commit随机抽样30个测试用例，独立重复10次实验\n")
        f.write("- **性能退化标准**: \n")
        f.write("  - 严重退化: events_change ≤ -20%\n")
        f.write("  - 轻度退化: -20% < events_change < -10%\n")
        f.write("  - 无退化: events_change ≥ -10%\n")
        f.write("- **数据缺失处理**: 如果性能文件中没有该commit的某个测试性能信息，则认定无性能退化\n")
        f.write("- **平均发现第一个退化位置**: 统计每次随机抽样实验中，运行到第几个测试用例才发现第一个性能退化，然后计算所有实验的平均值\n")
        f.write("- **运行开销百分比**: 找到第一个性能退化的时间占全量时间的占比，使用latency_95th_percentile作为运行时间指标。如果没有性能退化，则运行开销为100%\n\n")
        
        # 1. 最早退化排名统计
        f.write("## 1. 最早性能退化排名统计\n\n")
        f.write("| Commit | 基础模型最早退化排名 | 效益模型最早退化排名 |\n")
        f.write("|--------|---------------------|---------------------|\n")
        for commit_hash in test_commits:
            result_data = all_results[commit_hash]
            rank_basic = result_data.get('first_degradation_rank_basic', None)
            rank_benefit = result_data.get('first_degradation_rank_benefit', None)
            rank_basic_str = str(rank_basic) if rank_basic else "N/A"
            rank_benefit_str = str(rank_benefit) if rank_benefit else "N/A"
            f.write(f"| {commit_hash[:8]} | {rank_basic_str} | {rank_benefit_str} |\n")
        
        # 计算平均最早退化排名
        basic_ranks = [all_results[commit].get('first_degradation_rank_basic') for commit in test_commits if all_results[commit].get('first_degradation_rank_basic') is not None]
        benefit_ranks = [all_results[commit].get('first_degradation_rank_benefit') for commit in test_commits if all_results[commit].get('first_degradation_rank_benefit') is not None]
        avg_rank_basic = np.mean(basic_ranks) if basic_ranks else None
        avg_rank_benefit = np.mean(benefit_ranks) if benefit_ranks else None
        avg_rank_basic_str = f"{avg_rank_basic:.1f}" if avg_rank_basic is not None else "N/A"
        avg_rank_benefit_str = f"{avg_rank_benefit:.1f}" if avg_rank_benefit is not None else "N/A"
        f.write(f"\n**平均最早退化排名**: 基础模型={avg_rank_basic_str} | 效益模型={avg_rank_benefit_str}\n\n")
        
        # 2. 多个Top-N的性能退化统计
        f.write("## 2. 模型推荐Top-N性能退化统计\n\n")
        f.write("### 2.1 基础模型Top-N性能退化统计\n\n")
        f.write("| Commit | Top3 | Top5 | Top10 | Top15 | Top20 | Top25 | Top25运行开销 |\n")
        f.write("|--------|------|------|-------|-------|-------|-------|-------------|\n")
        for commit_hash in test_commits:
            result_data = all_results[commit_hash]
            multiple_topn = result_data.get('model_basic_multiple_topn', {})
            row = f"| {commit_hash[:8]} |"
            for top_n in TOP_N_LIST:
                stats = multiple_topn.get(top_n, {'count': 0, 'total': 0})
                row += f" {stats['count']}/{stats['total']} |"
            # 添加Top25的运行开销
            top25_stats = multiple_topn.get(25, {})
            overhead = top25_stats.get('runtime_overhead', 1.0)
            row += f" {overhead:.2%} |"
            f.write(row + "\n")
        
        f.write("\n### 2.2 效益模型Top-N性能退化统计\n\n")
        f.write("| Commit | Top3 | Top5 | Top10 | Top15 | Top20 | Top25 | Top25运行开销 |\n")
        f.write("|--------|------|------|-------|-------|-------|-------|-------------|\n")
        for commit_hash in test_commits:
            result_data = all_results[commit_hash]
            multiple_topn = result_data.get('model_benefit_multiple_topn', {})
            row = f"| {commit_hash[:8]} |"
            for top_n in TOP_N_LIST:
                stats = multiple_topn.get(top_n, {'count': 0, 'total': 0})
                row += f" {stats['count']}/{stats['total']} |"
            # 添加Top25的运行开销
            top25_stats = multiple_topn.get(25, {})
            overhead = top25_stats.get('runtime_overhead', 1.0)
            row += f" {overhead:.2%} |"
            f.write(row + "\n")
        
        # 计算平均退化比例
        f.write("\n### 2.3 平均性能退化比例\n\n")
        f.write("| 模型 | Top3 | Top5 | Top10 | Top15 | Top20 | Top25 |\n")
        f.write("|------|------|------|-------|-------|-------|-------|\n")
        
        # 基础模型平均
        basic_avg_rates = {}
        for top_n in TOP_N_LIST:
            rates = [all_results[commit]['model_basic_multiple_topn'][top_n]['rate'] 
                    for commit in test_commits 
                    if all_results[commit]['model_basic_multiple_topn'][top_n]['total'] > 0]
            basic_avg_rates[top_n] = np.mean(rates) if rates else 0.0
        
        row_basic = "| 基础模型 |"
        for top_n in TOP_N_LIST:
            row_basic += f" {basic_avg_rates[top_n]:.2%} |"
        f.write(row_basic + "\n")
        
        # 效益模型平均
        benefit_avg_rates = {}
        for top_n in TOP_N_LIST:
            rates = [all_results[commit]['model_benefit_multiple_topn'][top_n]['rate'] 
                    for commit in test_commits 
                    if all_results[commit]['model_benefit_multiple_topn'][top_n]['total'] > 0]
            benefit_avg_rates[top_n] = np.mean(rates) if rates else 0.0
        
        row_benefit = "| 效益模型 |"
        for top_n in TOP_N_LIST:
            row_benefit += f" {benefit_avg_rates[top_n]:.2%} |"
        f.write(row_benefit + "\n")
        
        # 3. 按耗时排序的性能退化统计
        f.write("\n## 3. 按耗时排序的性能退化统计\n\n")
        f.write("### 3.1 耗时最大前N个测试用例性能退化统计\n\n")
        f.write("| Commit | Top3 | Top5 | Top10 | Top15 | Top20 | Top25 | Top30 | 第一个退化位置 | Top30运行开销 |\n")
        f.write("|--------|------|------|-------|-------|-------|-------|-------|----------------|-------------|\n")
        for commit_hash in test_commits:
            result_data = all_results[commit_hash]
            runtime_stats = result_data.get('runtime_max_stats', {})
            row = f"| {commit_hash[:8]} |"
            for top_n in RUNTIME_TOP_N_LIST:
                stats = runtime_stats.get(top_n, {'count': 0, 'total': 0})
                row += f" {stats['count']}/{stats['total']} |"
            # 添加第一个退化位置和运行开销（使用Top30的结果）
            top30_stats = runtime_stats.get(30, {})
            first_pos = top30_stats.get('first_degradation_position', None)
            first_pos_str = str(first_pos) if first_pos is not None else "N/A"
            overhead = top30_stats.get('runtime_overhead', 1.0)
            row += f" {first_pos_str} | {overhead:.2%} |"
            f.write(row + "\n")
        
        f.write("\n### 3.2 耗时最小前N个测试用例性能退化统计\n\n")
        f.write("| Commit | Top3 | Top5 | Top10 | Top15 | Top20 | Top25 | Top30 | 第一个退化位置 | Top30运行开销 |\n")
        f.write("|--------|------|------|-------|-------|-------|-------|-------|----------------|-------------|\n")
        for commit_hash in test_commits:
            result_data = all_results[commit_hash]
            runtime_stats = result_data.get('runtime_min_stats', {})
            row = f"| {commit_hash[:8]} |"
            for top_n in RUNTIME_TOP_N_LIST:
                stats = runtime_stats.get(top_n, {'count': 0, 'total': 0})
                row += f" {stats['count']}/{stats['total']} |"
            # 添加第一个退化位置和运行开销（使用Top30的结果）
            top30_stats = runtime_stats.get(30, {})
            first_pos = top30_stats.get('first_degradation_position', None)
            first_pos_str = str(first_pos) if first_pos is not None else "N/A"
            overhead = top30_stats.get('runtime_overhead', 1.0)
            row += f" {first_pos_str} | {overhead:.2%} |"
            f.write(row + "\n")
        
        # 计算平均退化比例
        f.write("\n### 3.3 平均性能退化比例\n\n")
        f.write("| 排序方式 | Top3 | Top5 | Top10 | Top15 | Top20 | Top25 | Top30 |\n")
        f.write("|----------|------|------|-------|-------|-------|-------|-------|\n")
        
        # 耗时最大平均
        runtime_max_avg_rates = {}
        for top_n in RUNTIME_TOP_N_LIST:
            rates = [all_results[commit]['runtime_max_stats'][top_n]['rate'] 
                    for commit in test_commits 
                    if all_results[commit]['runtime_max_stats'][top_n]['total'] > 0]
            runtime_max_avg_rates[top_n] = np.mean(rates) if rates else 0.0
        
        row_max = "| 耗时最大 |"
        for top_n in RUNTIME_TOP_N_LIST:
            row_max += f" {runtime_max_avg_rates[top_n]:.2%} |"
        f.write(row_max + "\n")
        
        # 耗时最小平均
        runtime_min_avg_rates = {}
        for top_n in RUNTIME_TOP_N_LIST:
            rates = [all_results[commit]['runtime_min_stats'][top_n]['rate'] 
                    for commit in test_commits 
                    if all_results[commit]['runtime_min_stats'][top_n]['total'] > 0]
            runtime_min_avg_rates[top_n] = np.mean(rates) if rates else 0.0
        
        row_min = "| 耗时最小 |"
        for top_n in RUNTIME_TOP_N_LIST:
            row_min += f" {runtime_min_avg_rates[top_n]:.2%} |"
        f.write(row_min + "\n")
        
        # 4. 随机抽样结果（保留原有内容）
        f.write("\n## 4. 随机抽样评估结果\n\n")
        f.write("| Commit | 随机平均退化比例 | 平均发现第一个退化位置 | 平均运行开销 | 实验1 | 实验2 | 实验3 | 实验4 | 实验5 | 实验6 | 实验7 | 实验8 | 实验9 | 实验10 | 基础模型Top30退化数 | 基础模型Top30退化比例 | 基础模型Top30运行开销 | 效益模型Top30退化数 | 效益模型Top30退化比例 | 效益模型Top30运行开销 |\n")
        f.write("|--------|------------------|----------------------|-------------|-------|-------|-------|-------|-------|-------|-------|-------|-------|--------|-----------------------|-----------------------|---------------------|-----------------------|-----------------------|---------------------|\n")
        
        for commit_hash in test_commits:
            result_data = all_results[commit_hash]
            avg_rate = result_data['avg_degradation_rate']
            avg_first_pos = result_data.get('avg_first_degradation_position', None)
            avg_first_pos_str = f"{avg_first_pos:.1f}" if avg_first_pos is not None else "N/A"
            avg_overhead = result_data.get('avg_runtime_overhead', 1.0)
            results = result_data['results']
            
            rates_str = " | ".join([f"{r['degradation_rate']:.2%}" for r in results])
            model_basic_stats = result_data.get('model_basic', {'count': 0, 'total': 0, 'rate': 0, 'runtime_overhead': 1.0})
            model_benefit_stats = result_data.get('model_benefit', {'count': 0, 'total': 0, 'rate': 0, 'runtime_overhead': 1.0})
            mb_count = model_basic_stats.get('count', 0)
            mb_total = model_basic_stats.get('total', 0)
            mb_rate = model_basic_stats.get('rate', 0)
            mb_overhead = model_basic_stats.get('runtime_overhead', 1.0)
            mf_count = model_benefit_stats.get('count', 0)
            mf_total = model_benefit_stats.get('total', 0)
            mf_rate = model_benefit_stats.get('rate', 0)
            mf_overhead = model_benefit_stats.get('runtime_overhead', 1.0)
            f.write(f"| {commit_hash[:8]} | {avg_rate:.2%} | {avg_first_pos_str} | {avg_overhead:.2%} | {rates_str} | {mb_count}/{mb_total} | {mb_rate:.2%} | {mb_overhead:.2%} | {mf_count}/{mf_total} | {mf_rate:.2%} | {mf_overhead:.2%} |\n")
        
        # 计算整体平均准确率
        all_avg_rates = [all_results[commit]['avg_degradation_rate'] for commit in test_commits]
        overall_avg_rate = np.mean(all_avg_rates)
        model_basic_rates = [all_results[commit]['model_basic']['rate'] for commit in test_commits if all_results[commit]['model_basic']['total'] > 0]
        overall_model_basic_rate = np.mean(model_basic_rates) if model_basic_rates else 0.0
        model_benefit_rates = [all_results[commit]['model_benefit']['rate'] for commit in test_commits if all_results[commit]['model_benefit']['total'] > 0]
        overall_model_benefit_rate = np.mean(model_benefit_rates) if model_benefit_rates else 0.0
        
        f.write("\n## 5. 整体统计\n\n")
        f.write(f"- **随机抽样平均性能退化比例**: {overall_avg_rate:.2%}\n")
        
        # 计算整体平均发现第一个退化的位置
        avg_first_positions = [all_results[commit].get('avg_first_degradation_position') 
                               for commit in test_commits 
                               if all_results[commit].get('avg_first_degradation_position') is not None]
        overall_avg_first_position = np.mean(avg_first_positions) if avg_first_positions else None
        if overall_avg_first_position:
            f.write(f"- **随机抽样平均发现第一个退化位置**: {overall_avg_first_position:.1f} 个测试用例\n")
        else:
            f.write(f"- **随机抽样平均发现第一个退化位置**: 未发现\n")
        
        # 计算整体平均运行开销
        avg_overheads = [all_results[commit].get('avg_runtime_overhead', 1.0) for commit in test_commits]
        overall_avg_overhead = np.mean(avg_overheads) if avg_overheads else 1.0
        f.write(f"- **随机抽样平均运行开销**: {overall_avg_overhead:.2%}\n")
        
        # 计算模型Top30的平均运行开销
        model_basic_overheads = [all_results[commit]['model_basic'].get('runtime_overhead', 1.0) for commit in test_commits if all_results[commit]['model_basic']['total'] > 0]
        overall_model_basic_overhead = np.mean(model_basic_overheads) if model_basic_overheads else 1.0
        model_benefit_overheads = [all_results[commit]['model_benefit'].get('runtime_overhead', 1.0) for commit in test_commits if all_results[commit]['model_benefit']['total'] > 0]
        overall_model_benefit_overhead = np.mean(model_benefit_overheads) if model_benefit_overheads else 1.0
        
        f.write(f"- **基础模型Top30平均性能退化比例**: {overall_model_basic_rate:.2%}\n")
        f.write(f"- **基础模型Top30平均运行开销**: {overall_model_basic_overhead:.2%}\n")
        f.write(f"- **效益模型Top30平均性能退化比例**: {overall_model_benefit_rate:.2%}\n")
        f.write(f"- **效益模型Top30平均运行开销**: {overall_model_benefit_overhead:.2%}\n")
        f.write(f"- **评估commits数量**: {len(test_commits)}\n")
        f.write(f"- **每次抽样数量**: {SAMPLE_SIZE} 个测试用例\n")
        f.write(f"- **每个commit实验次数**: {NUM_EXPERIMENTS} 次\n\n")
        
        f.write("## 6. 关键发现\n\n")
        f.write("1. **最早退化排名**: 反映了模型推荐的效率，排名越小说明越早发现性能退化\n")
        f.write("2. **Top-N性能退化统计**: 展示了不同推荐数量下的性能退化检测能力\n")
        f.write("3. **耗时排序统计**: 比较了按耗时排序和模型推荐的性能退化检测效果\n")
        f.write("4. **随机抽样效果**: 随机抽样30个测试用例能够检测到一定比例的性能退化\n")
        f.write("5. **commit差异**: 不同commit之间的性能退化比例存在差异\n")
    
    print(f"   ✓ 报告已保存: {report_file}")
    return report_file


def generate_csv_report(all_results, test_commits):
    """生成CSV格式的评估报告"""
    print("\n6. 生成CSV报告...")
    
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    csv_file = os.path.join(RESULT_DIR, f'baseline_evaluation_{timestamp}.csv')
    
    # 准备数据行
    rows = []
    
    for commit_hash in test_commits:
        result_data = all_results[commit_hash]
        
        # 基本信息
        row = {
            'commit_hash': commit_hash,
            'commit_hash_short': commit_hash[:8]
        }
        
        # 最早退化排名
        row['first_degradation_rank_basic'] = result_data.get('first_degradation_rank_basic', '')
        row['first_degradation_rank_benefit'] = result_data.get('first_degradation_rank_benefit', '')
        
        # 基础模型Top-N性能退化统计
        basic_multiple_topn = result_data.get('model_basic_multiple_topn', {})
        for top_n in TOP_N_LIST:
            stats = basic_multiple_topn.get(top_n, {'count': 0, 'total': 0, 'rate': 0.0, 'runtime_overhead': 1.0})
            row[f'basic_top{top_n}_count'] = stats['count']
            row[f'basic_top{top_n}_total'] = stats['total']
            row[f'basic_top{top_n}_rate'] = f"{stats['rate']:.4f}"
            row[f'basic_top{top_n}_runtime_overhead'] = f"{stats.get('runtime_overhead', 1.0):.4f}"
        
        # 效益模型Top-N性能退化统计
        benefit_multiple_topn = result_data.get('model_benefit_multiple_topn', {})
        for top_n in TOP_N_LIST:
            stats = benefit_multiple_topn.get(top_n, {'count': 0, 'total': 0, 'rate': 0.0, 'runtime_overhead': 1.0})
            row[f'benefit_top{top_n}_count'] = stats['count']
            row[f'benefit_top{top_n}_total'] = stats['total']
            row[f'benefit_top{top_n}_rate'] = f"{stats['rate']:.4f}"
            row[f'benefit_top{top_n}_runtime_overhead'] = f"{stats.get('runtime_overhead', 1.0):.4f}"
        
        # 耗时最大前N个测试用例性能退化统计
        runtime_max_stats = result_data.get('runtime_max_stats', {})
        for top_n in RUNTIME_TOP_N_LIST:
            stats = runtime_max_stats.get(top_n, {'count': 0, 'total': 0, 'rate': 0.0, 'first_degradation_position': None, 'runtime_overhead': 1.0})
            row[f'runtime_max_top{top_n}_count'] = stats['count']
            row[f'runtime_max_top{top_n}_total'] = stats['total']
            row[f'runtime_max_top{top_n}_rate'] = f"{stats['rate']:.4f}"
            first_pos = stats.get('first_degradation_position', None)
            row[f'runtime_max_top{top_n}_first_degradation_position'] = first_pos if first_pos is not None else ""
            row[f'runtime_max_top{top_n}_runtime_overhead'] = f"{stats.get('runtime_overhead', 1.0):.4f}"
        
        # 耗时最小前N个测试用例性能退化统计
        runtime_min_stats = result_data.get('runtime_min_stats', {})
        for top_n in RUNTIME_TOP_N_LIST:
            stats = runtime_min_stats.get(top_n, {'count': 0, 'total': 0, 'rate': 0.0, 'first_degradation_position': None, 'runtime_overhead': 1.0})
            row[f'runtime_min_top{top_n}_count'] = stats['count']
            row[f'runtime_min_top{top_n}_total'] = stats['total']
            row[f'runtime_min_top{top_n}_rate'] = f"{stats['rate']:.4f}"
            first_pos = stats.get('first_degradation_position', None)
            row[f'runtime_min_top{top_n}_first_degradation_position'] = first_pos if first_pos is not None else ""
            row[f'runtime_min_top{top_n}_runtime_overhead'] = f"{stats.get('runtime_overhead', 1.0):.4f}"
        
        # 随机抽样结果
        row['random_avg_degradation_rate'] = f"{result_data.get('avg_degradation_rate', 0.0):.4f}"
        avg_first_pos = result_data.get('avg_first_degradation_position', None)
        row['random_avg_first_degradation_position'] = f"{avg_first_pos:.2f}" if avg_first_pos is not None else ""
        row['random_avg_runtime_overhead'] = f"{result_data.get('avg_runtime_overhead', 1.0):.4f}"
        results = result_data.get('results', [])
        for i, exp_result in enumerate(results, 1):
            row[f'random_exp{i}_rate'] = f"{exp_result.get('degradation_rate', 0.0):.4f}"
            row[f'random_exp{i}_count'] = exp_result.get('degradation_count', 0)
            row[f'random_exp{i}_total'] = exp_result.get('total_count', 0)
            first_pos = exp_result.get('first_degradation_position', None)
            row[f'random_exp{i}_first_degradation_position'] = first_pos if first_pos is not None else ""
            row[f'random_exp{i}_runtime_overhead'] = f"{exp_result.get('runtime_overhead', 1.0):.4f}"
        
        # 模型Top30统计
        model_basic_stats = result_data.get('model_basic', {'count': 0, 'total': 0, 'rate': 0.0, 'runtime_overhead': 1.0})
        row['basic_top30_count'] = model_basic_stats.get('count', 0)
        row['basic_top30_total'] = model_basic_stats.get('total', 0)
        row['basic_top30_rate'] = f"{model_basic_stats.get('rate', 0.0):.4f}"
        row['basic_top30_runtime_overhead'] = f"{model_basic_stats.get('runtime_overhead', 1.0):.4f}"
        
        model_benefit_stats = result_data.get('model_benefit', {'count': 0, 'total': 0, 'rate': 0.0, 'runtime_overhead': 1.0})
        row['benefit_top30_count'] = model_benefit_stats.get('count', 0)
        row['benefit_top30_total'] = model_benefit_stats.get('total', 0)
        row['benefit_top30_rate'] = f"{model_benefit_stats.get('rate', 0.0):.4f}"
        row['benefit_top30_runtime_overhead'] = f"{model_benefit_stats.get('runtime_overhead', 1.0):.4f}"
        
        rows.append(row)
    
    # 定义CSV列的顺序
    fieldnames = ['commit_hash', 'commit_hash_short',
                  'first_degradation_rank_basic', 'first_degradation_rank_benefit']
    
    # 添加基础模型Top-N列
    for top_n in TOP_N_LIST:
        fieldnames.extend([f'basic_top{top_n}_count', f'basic_top{top_n}_total', f'basic_top{top_n}_rate', f'basic_top{top_n}_runtime_overhead'])
    
    # 添加效益模型Top-N列
    for top_n in TOP_N_LIST:
        fieldnames.extend([f'benefit_top{top_n}_count', f'benefit_top{top_n}_total', f'benefit_top{top_n}_rate', f'benefit_top{top_n}_runtime_overhead'])
    
    # 添加耗时最大Top-N列
    for top_n in RUNTIME_TOP_N_LIST:
        fieldnames.extend([f'runtime_max_top{top_n}_count', f'runtime_max_top{top_n}_total', f'runtime_max_top{top_n}_rate', f'runtime_max_top{top_n}_first_degradation_position', f'runtime_max_top{top_n}_runtime_overhead'])
    
    # 添加耗时最小Top-N列
    for top_n in RUNTIME_TOP_N_LIST:
        fieldnames.extend([f'runtime_min_top{top_n}_count', f'runtime_min_top{top_n}_total', f'runtime_min_top{top_n}_rate', f'runtime_min_top{top_n}_first_degradation_position', f'runtime_min_top{top_n}_runtime_overhead'])
    
    # 添加随机抽样列
    fieldnames.append('random_avg_degradation_rate')
    fieldnames.append('random_avg_first_degradation_position')
    fieldnames.append('random_avg_runtime_overhead')
    for i in range(1, NUM_EXPERIMENTS + 1):
        fieldnames.extend([f'random_exp{i}_rate', f'random_exp{i}_count', f'random_exp{i}_total', f'random_exp{i}_first_degradation_position', f'random_exp{i}_runtime_overhead'])
    
    # 添加模型Top30列
    fieldnames.extend(['basic_top30_count', 'basic_top30_total', 'basic_top30_rate', 'basic_top30_runtime_overhead',
                       'benefit_top30_count', 'benefit_top30_total', 'benefit_top30_rate', 'benefit_top30_runtime_overhead'])
    
    # 写入CSV文件
    with open(csv_file, 'w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    
    print(f"   ✓ CSV报告已保存: {csv_file}")
    return csv_file


def main():
    """主函数"""
    # 设置随机种子以确保可重复性（可选）
    random.seed(42)
    np.random.seed(42)
    
    # 评估所有commits
    all_results, test_commits = evaluate_all_commits()
    
    # 生成报告
    report_file = generate_report(all_results, test_commits)
    
    # 生成CSV报告
    csv_file = generate_csv_report(all_results, test_commits)
    
    # 输出汇总
    print("\n" + "="*80)
    print("评估完成!")
    print("="*80)
    
    all_avg_rates = [all_results[commit]['avg_degradation_rate'] for commit in test_commits]
    overall_avg_rate = np.mean(all_avg_rates)
    model_basic_rates = [all_results[commit]['model_basic']['rate'] for commit in test_commits if all_results[commit]['model_basic']['total'] > 0]
    overall_model_basic_rate = np.mean(model_basic_rates) if model_basic_rates else 0.0
    model_benefit_rates = [all_results[commit]['model_benefit']['rate'] for commit in test_commits if all_results[commit]['model_benefit']['total'] > 0]
    overall_model_benefit_rate = np.mean(model_benefit_rates) if model_benefit_rates else 0.0
    
    print(f"\n各Commit评估结果汇总:")
    for commit_hash in test_commits:
        result_data = all_results[commit_hash]
        avg_rate = result_data['avg_degradation_rate']
        avg_first_pos = result_data.get('avg_first_degradation_position', None)
        avg_first_pos_str = f", 平均第{avg_first_pos:.1f}个发现" if avg_first_pos else ", 未发现"
        avg_overhead = result_data.get('avg_runtime_overhead', 1.0)
        model_basic_stats = result_data['model_basic']
        mb_rate = model_basic_stats.get('rate', 0)
        mb_count = model_basic_stats.get('count', 0)
        mb_total = model_basic_stats.get('total', 0)
        model_benefit_stats = result_data['model_benefit']
        mf_rate = model_benefit_stats.get('rate', 0)
        mf_count = model_benefit_stats.get('count', 0)
        mf_total = model_benefit_stats.get('total', 0)
        rank_basic = result_data.get('first_degradation_rank_basic', None)
        rank_benefit = result_data.get('first_degradation_rank_benefit', None)
        rank_basic_str = f"排名{rank_basic}" if rank_basic else "无退化"
        rank_benefit_str = f"排名{rank_benefit}" if rank_benefit else "无退化"
        print(f"  {commit_hash[:8]}: 随机 {avg_rate:.2%}{avg_first_pos_str}, 运行开销{avg_overhead:.2%} | 基础 {mb_rate:.2%} ({mb_count}/{mb_total}) [{rank_basic_str}] | 效益 {mf_rate:.2%} ({mf_count}/{mf_total}) [{rank_benefit_str}]")
    
    print(f"\n整体平均性能退化比例: {overall_avg_rate:.2%}")
    
    # 输出平均发现第一个退化的位置
    avg_first_positions = [all_results[commit].get('avg_first_degradation_position') 
                          for commit in test_commits 
                          if all_results[commit].get('avg_first_degradation_position') is not None]
    if avg_first_positions:
        overall_avg_first_position = np.mean(avg_first_positions)
        print(f"随机抽样平均发现第一个退化位置: {overall_avg_first_position:.1f} 个测试用例")
    else:
        print(f"随机抽样平均发现第一个退化位置: 未发现")
    
    # 输出平均运行开销
    avg_overheads = [all_results[commit].get('avg_runtime_overhead', 1.0) for commit in test_commits]
    if avg_overheads:
        overall_avg_overhead = np.mean(avg_overheads)
        print(f"随机抽样平均运行开销: {overall_avg_overhead:.2%}")
    
    print(f"基础模型Top{SAMPLE_SIZE}平均性能退化比例: {overall_model_basic_rate:.2%}")
    model_basic_overheads = [all_results[commit]['model_basic'].get('runtime_overhead', 1.0) for commit in test_commits if all_results[commit]['model_basic']['total'] > 0]
    if model_basic_overheads:
        overall_model_basic_overhead = np.mean(model_basic_overheads)
        print(f"基础模型Top{SAMPLE_SIZE}平均运行开销: {overall_model_basic_overhead:.2%}")
    
    print(f"效益模型Top{SAMPLE_SIZE}平均性能退化比例: {overall_model_benefit_rate:.2%}")
    model_benefit_overheads = [all_results[commit]['model_benefit'].get('runtime_overhead', 1.0) for commit in test_commits if all_results[commit]['model_benefit']['total'] > 0]
    if model_benefit_overheads:
        overall_model_benefit_overhead = np.mean(model_benefit_overheads)
        print(f"效益模型Top{SAMPLE_SIZE}平均运行开销: {overall_model_benefit_overhead:.2%}")
    
    # 输出最早退化排名统计
    basic_ranks = [all_results[commit].get('first_degradation_rank_basic') for commit in test_commits if all_results[commit].get('first_degradation_rank_basic') is not None]
    benefit_ranks = [all_results[commit].get('first_degradation_rank_benefit') for commit in test_commits if all_results[commit].get('first_degradation_rank_benefit') is not None]
    if basic_ranks:
        print(f"\n基础模型平均最早退化排名: {np.mean(basic_ranks):.1f}")
    if benefit_ranks:
        print(f"效益模型平均最早退化排名: {np.mean(benefit_ranks):.1f}")
    
    print(f"\n报告文件: {report_file}")
    print(f"CSV报告文件: {csv_file}")


if __name__ == "__main__":
    main()

