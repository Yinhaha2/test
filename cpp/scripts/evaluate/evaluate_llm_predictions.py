#!/usr/bin/env python3
"""
分析deepseek和qianwen在free和30limited模式下的预测准确性
评估LLM推荐的测试用例是否真的发生了性能退化
"""

import json
import os
import pandas as pd
from datetime import datetime
from pathlib import Path
import glob

# ==================== 路径设置 ====================
# 添加scripts目录到路径，以便从根目录导入Constant
_SCRIPTS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _SCRIPTS_DIR)

# 从根目录的Constant导入路径常量
from cpp.scripts.Constant import performance_file as PERFORMANCE_FILE, evaluate_result_dir as RESULT_DIR, llm_result_dir as LLM_RESULT_DIR

# ==================== 配置常量 ====================
# 性能退化标准
SEVERE_DEGRADATION_THRESHOLD = -20.0  # 严重退化: events_change ≤ -20%
MILD_DEGRADATION_THRESHOLD = -10.0    # 轻度退化: -20% < events_change < -10%

# 基线commit（第一个commit）
BASELINE_COMMIT_INDEX = 0

# Commit显示顺序（按用户指定的顺序）
COMMIT_DISPLAY_ORDER = [
    '95cb4705', 'cb34b2c1', '2ca104c3', 'ff4b554f', '1da23806',
    '197f0eb7', '3d6e67fc', 'ec4af39c', '9996b121', '6b607e9f',
    'ee6cc2ab', 'b892832a', '5552651a', 'b7a860d9', '736fb2d8',
    '1d8e28af', '2dfe5e32', '3e7f875a', 'cbc62880', '72a713b8'
]


def load_performance_data():
    """加载性能数据"""
    if not os.path.exists(PERFORMANCE_FILE):
        raise FileNotFoundError(f"性能数据文件不存在: {PERFORMANCE_FILE}")
    
    performance_data = pd.read_csv(PERFORMANCE_FILE)
    return performance_data


def get_available_commits(performance_data):
    """获取可用的commit列表（按顺序）"""
    available_commits = performance_data['commit_hash'].unique().tolist()
    return available_commits


def get_baseline_commit(available_commits):
    """获取基线commit"""
    if len(available_commits) == 0:
        return None
    return available_commits[BASELINE_COMMIT_INDEX]


def get_baseline_performance(performance_data, baseline_commit):
    """获取基线性能数据（每个测试用例的events_per_sec）"""
    baseline_data = performance_data[performance_data['commit_hash'] == baseline_commit]
    baseline_perf = {}
    
    for _, row in baseline_data.iterrows():
        test_case = row['test_case']
        events_per_sec = row['events_per_sec']
        baseline_perf[test_case] = events_per_sec
    
    return baseline_perf


def calculate_events_change(current_events_per_sec, baseline_events_per_sec):
    """计算events_change百分比"""
    if pd.isna(baseline_events_per_sec) or baseline_events_per_sec <= 0:
        return None  # 无法计算
    
    if pd.isna(current_events_per_sec):
        return None  # 当前性能数据缺失
    
    events_change = (current_events_per_sec - baseline_events_per_sec) / baseline_events_per_sec * 100
    return events_change


def has_degradation(events_change):
    """判断是否存在性能退化（严重或轻度）"""
    if events_change is None:
        return False  # 数据缺失认定为无退化
    return events_change < MILD_DEGRADATION_THRESHOLD  # events_change < -10%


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


def load_llm_recommendations(result_dir):
    """加载LLM推荐结果"""
    recommendations = {}
    
    # 查找所有推荐文件
    pattern = os.path.join(result_dir, "llm_recommendation_*.txt")
    recommendation_files = glob.glob(pattern)
    
    for file_path in recommendation_files:
        # 从文件名提取commit hash（前8位）
        filename = os.path.basename(file_path)
        commit_short = filename.replace("llm_recommendation_", "").replace(".txt", "")
        
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                content = f.read().strip()
                
            # 尝试解析JSON
            try:
                data = json.loads(content)
                if 'recommendations' in data:
                    recommendations[commit_short] = data['recommendations']
                else:
                    # 如果没有recommendations字段，可能是空对象
                    recommendations[commit_short] = []
            except json.JSONDecodeError:
                # 如果不是有效的JSON，尝试提取JSON部分
                try:
                    json_start = content.index("{")
                    json_end = content.rfind("}") + 1
                    json_str = content[json_start:json_end]
                    data = json.loads(json_str)
                    if 'recommendations' in data:
                        recommendations[commit_short] = data['recommendations']
                    else:
                        recommendations[commit_short] = []
                except (ValueError, json.JSONDecodeError):
                    # 如果无法解析，记录为空列表
                    recommendations[commit_short] = []
        except Exception as e:
            print(f"警告: 无法读取文件 {file_path}: {str(e)}")
            recommendations[commit_short] = []
    
    return recommendations


def find_full_commit_hash(commit_short, available_commits):
    """根据短hash找到完整的commit hash"""
    for commit in available_commits:
        if commit.startswith(commit_short):
            return commit
    return None


def evaluate_llm_predictions(result_dir, performance_data, baseline_performance, available_commits):
    """评估LLM预测的准确性"""
    # 加载推荐结果
    recommendations = load_llm_recommendations(result_dir)
    
    # 评估结果
    evaluation_results = []
    
    for commit_short, recs in recommendations.items():
        # 找到完整的commit hash
        full_commit_hash = find_full_commit_hash(commit_short, available_commits)
        
        if not full_commit_hash:
            print(f"警告: 无法找到commit {commit_short} 的完整hash，跳过")
            continue
        
        # 获取该commit的性能数据
        commit_performance = performance_data[performance_data['commit_hash'] == full_commit_hash]
        
        # 评估每个推荐的测试用例
        evaluated_count = 0
        correct_count = 0
        first_degradation_position = None  # 记录第一个性能退化的位置（1-based）
        test_cases = []  # 用于计算运行开销
        
        for position, rec in enumerate(recs, start=1):
            test_case = rec.get('test_case', '')
            if not test_case:
                continue
            
            test_cases.append(test_case)  # 添加到列表用于计算运行开销
            
            # 查找该测试用例的性能数据
            test_perf = commit_performance[commit_performance['test_case'] == test_case]
            
            if len(test_perf) == 0:
                # 如果性能文件中没有该commit的某个测试性能信息，则认定无性能退化
                evaluated_count += 1
                # 不增加correct_count（因为预测有退化，但实际无数据，认定为无退化）
                continue
            
            # 获取当前性能
            current_events_per_sec = test_perf['events_per_sec'].iloc[0]
            
            # 获取基线性能
            baseline_events_per_sec = baseline_performance.get(test_case)
            
            # 计算性能变化
            events_change = calculate_events_change(current_events_per_sec, baseline_events_per_sec)
            
            # 判断是否存在性能退化
            has_degrad = has_degradation(events_change)
            
            evaluated_count += 1
            if has_degrad:
                correct_count += 1
                # 记录第一个性能退化的位置
                if first_degradation_position is None:
                    first_degradation_position = position
        
        # 计算准确率
        accuracy = (correct_count / evaluated_count * 100) if evaluated_count > 0 else 0.0
        
        # 计算运行开销
        runtime_overhead = calculate_runtime_overhead(test_cases, commit_performance, baseline_performance, first_degradation_position)
        
        evaluation_results.append({
            'commit': commit_short,
            'recommendations_count': len(recs),
            'evaluated_count': evaluated_count,
            'correct_count': correct_count,
            'accuracy': accuracy,
            'first_degradation_position': first_degradation_position,  # 第一个性能退化的位置，None表示未发现
            'runtime_overhead': runtime_overhead  # 运行开销百分比
        })
    
    return evaluation_results


def generate_section_report(evaluation_results, result_dir):
    """生成单个配置的评估报告部分"""
    if not evaluation_results:
        return None
    
    # 计算整体统计
    total_commits = len(evaluation_results)
    total_recommendations = sum(r['recommendations_count'] for r in evaluation_results)
    total_evaluated = sum(r['evaluated_count'] for r in evaluation_results)
    total_correct = sum(r['correct_count'] for r in evaluation_results)
    avg_recommendations = total_recommendations / total_commits if total_commits > 0 else 0
    avg_accuracy = sum(r['accuracy'] for r in evaluation_results) / total_commits if total_commits > 0 else 0
    overall_accuracy = (total_correct / total_evaluated * 100) if total_evaluated > 0 else 0
    
    # 计算平均发现第一个退化的位置
    first_degradation_positions = [r['first_degradation_position'] for r in evaluation_results if r.get('first_degradation_position') is not None]
    avg_first_degradation_position = sum(first_degradation_positions) / len(first_degradation_positions) if first_degradation_positions else None
    
    # 计算平均运行开销
    runtime_overheads = [r.get('runtime_overhead', 1.0) for r in evaluation_results]
    avg_runtime_overhead = sum(runtime_overheads) / len(runtime_overheads) if runtime_overheads else 1.0
    
    # 生成报告内容
    section_content = f"""## {result_dir}

### 各Commit预测准确性

| Commit | 推荐数量 | 评估数量 | 正确数量 | 准确率 | 第一个退化位置 | 运行开销 |
|--------|----------|----------|----------|--------|----------------|----------|
"""
    
    # 按指定顺序排序commit
    def get_commit_sort_key(result):
        commit = result['commit']
        # 如果在指定顺序中，使用索引；否则使用999作为默认值（排在最后）
        try:
            return COMMIT_DISPLAY_ORDER.index(commit)
        except ValueError:
            return 999
    
    evaluation_results_sorted = sorted(evaluation_results, key=get_commit_sort_key)
    
    for result in evaluation_results_sorted:
        first_pos = result.get('first_degradation_position', None)
        first_pos_str = str(first_pos) if first_pos is not None else "N/A"
        runtime_overhead = result.get('runtime_overhead', 1.0)
        section_content += f"| {result['commit']} | {result['recommendations_count']} | {result['evaluated_count']} | {result['correct_count']} | {result['accuracy']:.2f}% | {first_pos_str} | {runtime_overhead:.2%} |\n"
    
    section_content += f"""
### 整体统计

- **评估commits数量**: {total_commits}
- **总推荐数量**: {total_recommendations}
- **平均每个commit推荐数量**: {avg_recommendations:.1f}
- **总评估数量**: {total_evaluated}
- **总正确数量**: {total_correct}
- **平均准确率**: {overall_accuracy:.2f}%
- **各Commit准确率平均值**: {avg_accuracy:.2f}%
- **平均发现第一个退化位置**: {f'{avg_first_degradation_position:.1f}' if avg_first_degradation_position is not None else 'N/A (未发现)'} 个推荐
- **平均运行开销**: {avg_runtime_overhead:.2%}

"""
    
    return section_content


def generate_combined_report(all_evaluation_results):
    """生成合并的评估报告"""
    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    report_file = os.path.join(RESULT_DIR, f"llm_prediction_accuracy_report_{timestamp}.md")
    
    # 生成报告头部
    report_content = f"""# LLM预测准确性评估报告（合并版）

**生成时间**: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}

## 评估说明

- **性能退化标准**: 
  - 严重退化: events_change ≤ -20%
  - 轻度退化: -20% < events_change < -10%
  - 无退化: events_change ≥ -10%
- **数据缺失处理**: 如果性能文件中没有该commit的某个测试性能信息，则认定无性能退化
- **准确率定义**: 预测有退化的测试用例中，实际有性能退化的比例
- **第一个退化位置**: 在LLM推荐的测试用例列表中，第几个推荐才发现了第一个性能退化（1-based，即第1个、第2个等）
- **运行开销百分比**: 找到第一个性能退化的时间占全量时间的占比，使用latency_95th_percentile作为运行时间指标。如果没有性能退化，则运行开销为100%

---

"""
    
    # 为每个配置生成报告部分
    for result_dir, evaluation_results in all_evaluation_results:
        if evaluation_results:
            section_content = generate_section_report(evaluation_results, result_dir)
            if section_content:
                report_content += section_content
                report_content += "\n---\n\n"
    
    # 保存报告
    with open(report_file, 'w', encoding='utf-8') as f:
        f.write(report_content)
    
    print(f"合并报告已保存: {report_file}")
    return report_file


def main():
    """主函数"""
    print("="*80)
    print("LLM预测准确性评估工具")
    print("="*80)
    
    # 加载性能数据
    print("\n正在加载性能数据...")
    performance_data = load_performance_data()
    print(f"加载了 {len(performance_data)} 条性能数据记录")
    
    # 获取可用commits
    available_commits = get_available_commits(performance_data)
    print(f"找到 {len(available_commits)} 个唯一commits")
    
    # 获取基线commit和基线性能
    baseline_commit = get_baseline_commit(available_commits)
    print(f"基线commit: {baseline_commit[:12]}...")
    
    baseline_performance = get_baseline_performance(performance_data, baseline_commit)
    print(f"基线性能数据包含 {len(baseline_performance)} 个测试用例")
    
    # 定义要评估的目录
    evaluation_configs = [
        ('qianwen', 'old/freeandaddcode'),
        ('qianwen', 'old/addcode'),
        ('qianwen', 'old/free'),
        ('qianwen', 'old/30limited'),
        ('deepseek', 'old/freeandaddcode'),
        ('deepseek', 'old/addcode'),
        ('deepseek', 'old/free'),
        ('deepseek', 'old/30limited'),
    ]
    
    # 收集所有评估结果
    all_evaluation_results = []
    
    # 对每个配置进行评估
    for provider, subdir in evaluation_configs:
        # LLM结果目录在llm模块的result目录下
        result_dir = os.path.join(LLM_RESULT_DIR, provider, subdir)
        
        if not os.path.exists(result_dir):
            print(f"\n跳过不存在的目录: {result_dir}")
            continue
        
        print(f"\n{'='*80}")
        print(f"评估: {provider} - {subdir}")
        print(f"目录: {result_dir}")
        print(f"{'='*80}")
        
        # 评估预测准确性
        evaluation_results = evaluate_llm_predictions(
            result_dir, 
            performance_data, 
            baseline_performance, 
            available_commits
        )
        
        if not evaluation_results:
            print(f"未找到任何推荐结果，跳过")
            continue
        
        # 保存评估结果（使用相对路径标识）
        relative_path = os.path.relpath(result_dir, LLM_RESULT_DIR)
        all_evaluation_results.append((relative_path, evaluation_results))
        
        # 打印摘要
        total_commits = len(evaluation_results)
        total_correct = sum(r['correct_count'] for r in evaluation_results)
        total_evaluated = sum(r['evaluated_count'] for r in evaluation_results)
        avg_accuracy = (total_correct / total_evaluated * 100) if total_evaluated > 0 else 0
        
        # 计算平均发现第一个退化的位置
        first_degradation_positions = [r['first_degradation_position'] for r in evaluation_results if r.get('first_degradation_position') is not None]
        avg_first_degradation_position = sum(first_degradation_positions) / len(first_degradation_positions) if first_degradation_positions else None
        
        # 计算平均运行开销
        runtime_overheads = [r.get('runtime_overhead', 1.0) for r in evaluation_results]
        avg_runtime_overhead = sum(runtime_overheads) / len(runtime_overheads) if runtime_overheads else 1.0
        
        print(f"\n评估完成:")
        print(f"  - 评估commits数量: {total_commits}")
        print(f"  - 总评估数量: {total_evaluated}")
        print(f"  - 总正确数量: {total_correct}")
        print(f"  - 平均准确率: {avg_accuracy:.2f}%")
        if avg_first_degradation_position:
            print(f"  - 平均发现第一个退化位置: {avg_first_degradation_position:.1f} 个推荐")
        else:
            print(f"  - 平均发现第一个退化位置: 未发现")
        print(f"  - 平均运行开销: {avg_runtime_overhead:.2%}")
    
    # 生成合并报告
    if all_evaluation_results:
        report_file = generate_combined_report(all_evaluation_results)
        print(f"\n{'='*80}")
        print(f"合并报告已生成: {report_file}")
        print(f"{'='*80}")
    
    print(f"\n{'='*80}")
    print("所有评估完成!")
    print(f"{'='*80}")


if __name__ == "__main__":
    main()

