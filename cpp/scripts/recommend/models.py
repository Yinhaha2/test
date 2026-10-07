#!/usr/bin/env python3
"""
基于原始建模思路的BMK性能退化预测器
- 前50个commit作为训练集，后10个commit作为测试集
- 按性能退化风险概率排序推荐BMK测试
- 参考randomForest_with_feature_selection.py的建模方法
"""

import os
import sys
import time
import pickle
import argparse

# ==================== 路径设置 ====================
# 添加项目根目录到路径，以便导入 Constant
from pathlib import Path
# 获取项目根目录：从 recommend/models.py 向上找到 PerfJIT 目录
# models.py -> recommend/ -> scripts/ -> cpp/ -> PerfJIT/
# 需要将 PerfJIT 目录添加到 sys.path，这样才能导入 cpp.scripts.Constant
_CPP_DIR = Path(__file__).resolve().parents[2]  # 向上两级到 cpp 目录
_PERFJIT_ROOT = _CPP_DIR.parent  # 向上到 PerfJIT 目录
sys.path.insert(0, str(_PERFJIT_ROOT))

# 从根目录的Constant导入结果目录常量
from cpp.scripts.Constant import result_dir as RESULT_DIR, RECOMMEND_SAVED_MODEL_FILE, RECOMMEND_SAVED_MODEL_DIR, TO_PREDICT_COMMITS_FILE
SCRIPT_DIR = Path(__file__).resolve().parent

# ==================== 配置常量 ====================
# 性能退化判定门槛（百分比）
# 退化判定阈值（%）；自适应时从该值起每次减 5 直到出现退化或到 0，若到 0 仍无退化则改为按耗时推荐
PERFORMANCE_THRESHOLD = 10.0
THRESHOLD_STEP = 5  

# 训练集和测试集配置
TRAIN_COMMITS_COUNT = 35  # 前15个commit作为训练集
TEST_COMMITS_COUNT = 20    # 后5个commit作为测试集

# 集成学习配置
ENSEMBLE_TOP_N = 2  # 使用前2个最佳模型进行集成

# 推荐数量配置
BASE_RECOMMENDATION_SIZE = 10  # 基础推荐数量
MIN_RECOMMENDATION_SIZE = 5    # 最小推荐数量
MAX_RECOMMENDATION_SIZE = 20   # 最大推荐数量

# 风险权重配置
DEFAULT_RISK_WEIGHT = 1  # 默认风险权重（0-1），越大越偏向风险

# 预测平衡配置
DEFAULT_RISK_THRESHOLD = 0.5  # 默认风险阈值
ENABLE_DYNAMIC_THRESHOLD = True  # 启用动态阈值调整
ENABLE_PREDICTION_BALANCE = True  # 启用预测平衡
ENABLE_PROBABILITY_CALIBRATION = True  # 启用概率校准
BALANCE_TARGET_RATIO = 0.3  # 目标高风险预测比例（30%）

# ==================== 导入模块 ====================
import pandas as pd
import numpy as np
import os
import json
from datetime import datetime
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.naive_bayes import GaussianNB
from sklearn.tree import DecisionTreeClassifier
from sklearn.neural_network import MLPClassifier
from sklearn.svm import LinearSVC
from sklearn.preprocessing import MinMaxScaler, LabelEncoder
from sklearn.metrics import classification_report, accuracy_score, roc_auc_score, precision_recall_curve, auc
from imblearn.combine import SMOTETomek
from collections import Counter
import warnings
warnings.filterwarnings('ignore')


def safe_smote_tomek(X, y, random_state=42, k_neighbors=5):
    """安全地应用 SMOTETomek：少数类样本数 <= k_neighbors 时跳过，避免报错。"""
    counter = Counter(y)
    minority_class = min(counter, key=counter.get)
    minority_count = counter[minority_class]
    if minority_count <= k_neighbors:
        return X, y
    smote_tomek = SMOTETomek(random_state=random_state, k_neighbors=min(k_neighbors, minority_count - 1))
    return smote_tomek.fit_resample(X, y)


# ==================== 效益模型相关工具函数（从 convert_to_benefit_model 集成） ====================

def load_baseline_runtime():
    """加载基线运行时间数据"""
    from cpp.scripts.Constant import bmk_baseline_runtime_file as runtime_file
    if not os.path.exists(runtime_file):
        raise FileNotFoundError(f"基线运行时间文件不存在: {runtime_file}")
    
    runtime_data = pd.read_csv(runtime_file)
    runtime_dict = dict(zip(runtime_data['bmkname'], runtime_data['time']))
    return runtime_dict


def calculate_benefit_score(regression_risk, test_case, baseline_runtime):
    """
    计算效益评分
    y(n) = risk(n) / cost(n)
    - risk(n) = 1 当 regression_risk > 0.5，否则为 0
    - cost(n) = 基线运行时间
    """
    # 判断是否有风险
    risk_n = 1 if regression_risk > 0.5 else 0
    
    # 获取基线运行时间
    cost_n = baseline_runtime.get(test_case, 0.5)  # 默认0.5秒
    
    # 计算效益评分
    if cost_n > 0:
        benefit_score = risk_n / cost_n
    else:
        benefit_score = 0
    
    return benefit_score, risk_n, cost_n


def convert_to_benefit_predictions(basic_predictions, baseline_runtime):
    """将基础模型预测转换为效益模型推荐（使用内存中的基础预测结果）"""
    benefit_predictions = {}
    
    for commit, commit_data in basic_predictions.items():
        # 获取所有预测结果
        all_predictions = commit_data.get('all_predictions', [])
        
        # 计算效益评分
        benefit_predictions_list = []
        for pred in all_predictions:
            test_case = pred['test_case']
            regression_risk = pred['regression_risk']
            
            # 计算效益评分
            benefit_score, risk_n, cost_n = calculate_benefit_score(
                regression_risk, test_case, baseline_runtime
            )
            
            # 添加效益模型字段，保持与原始格式一致
            benefit_pred = pred.copy()
            benefit_pred.update({
                'Y': risk_n,          # 风险标识
                'Rd_score': benefit_score,  # 效益评分
                'benefit_rank': 0     # 稍后设置排名
            })
            
            benefit_predictions_list.append(benefit_pred)
        
        # 按效益评分降序排序，然后按时间递增排序
        benefit_predictions_list.sort(key=lambda x: (-x['Rd_score'], x.get('runtime_cost', 0)))
        
        # 设置排名
        for i, pred in enumerate(benefit_predictions_list, 1):
            pred['benefit_rank'] = i
        
        # 构建效益模型结果，保持与原始格式一致
        benefit_predictions[commit] = {
            'all_predictions': benefit_predictions_list
        }
    
    return benefit_predictions


def save_benefit_results(benefit_predictions, result_dir, timestamp):
    """保存效益模型结果为 JSON 文件"""
    output_file = os.path.join(result_dir, f'final_bmk_benefit_{timestamp}.json')
    
    with open(output_file, 'w') as f:
        json.dump(benefit_predictions, f, indent=2, default=str)
    
    return output_file


def generate_benefit_analysis_report(benefit_predictions, baseline_runtime, result_dir, timestamp):
    """生成效益模型分析报告（Markdown）"""
    report_file = os.path.join(result_dir, f'benefit_model_analysis_{timestamp}.md')
    
    with open(report_file, 'w', encoding='utf-8') as f:
        f.write(f"# 效益模型分析报告\n\n")
        f.write(f"生成时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n\n")
        
        f.write(f"## 效益模型公式\n\n")
        f.write(f"```\n")
        f.write(f"y(n) = risk(n) / cost(n)\n")
        f.write(f"其中:\n")
        f.write(f"- risk(n) = 1 当 regression_risk > 0.5，否则为 0\n")
        f.write(f"- cost(n) = 基线运行时间（秒）\n")
        f.write(f"```\n\n")
        
        f.write(f"## 排序策略\n\n")
        f.write(f"1. 按效益评分 y(n) 降序排序\n")
        f.write(f"2. 相同效益评分时，按运行时间 cost(n) 递增排序\n\n")
        
        # 统计信息
        total_commits = len(benefit_predictions)
        total_predictions = sum(len(data['all_predictions']) for data in benefit_predictions.values())
        total_high_risk = sum(
            sum(1 for p in data['all_predictions'] if p['Y'] == 1) 
            for data in benefit_predictions.values()
        )
        
        f.write(f"## 统计信息\n\n")
        f.write(f"- 处理commits数: {total_commits}\n")
        f.write(f"- 总预测数: {total_predictions}\n")
        f.write(f"- 高风险预测数: {total_high_risk}\n")
        if total_predictions > 0:
            f.write(f"- 高风险比例: {total_high_risk/total_predictions:.2%}\n\n")
        else:
            f.write(f"- 高风险比例: N/A（无预测数据）\n\n")
        
        # 各commit详细分析
        f.write(f"## 各Commit详细分析\n\n")
        for commit, data in benefit_predictions.items():
            f.write(f"### Commit {commit[:8]}\n\n")
            
            predictions = data['all_predictions']
            if not predictions:
                f.write(f"- 无预测数据\n\n")
                continue
            
            high_risk_count = sum(1 for p in predictions if p['Y'] == 1)
            
            f.write(f"- 总预测数: {len(predictions)}\n")
            f.write(f"- 高风险预测数: {high_risk_count}\n")
            f.write(f"- 高风险比例: {high_risk_count/len(predictions):.2%}\n")
            
            # 前5推荐
            f.write(f"\n**前5推荐:**\n")
            for i, pred in enumerate(predictions[:5], 1):
                status = "✅" if pred.get('actual_regression', 0) == 1 else "❌"
                f.write(f"{i}. {status} {pred['test_case'][:50]}... (效益: {pred['Rd_score']:.4f}, 风险: {pred['regression_risk']:.4f}, Y: {pred['Y']})\n")
            f.write(f"\n")
    
    return report_file

# 尝试导入可选依赖
try:
    from xgboost import XGBClassifier
    XGB_AVAILABLE = True
except ImportError:
    XGB_AVAILABLE = False

try:
    from lightgbm import LGBMClassifier
    LGBM_AVAILABLE = True
except ImportError:
    LGBM_AVAILABLE = False

class FinalBMKPredictor:
    """基于原始建模思路的BMK性能退化预测器"""
    
    def __init__(self, performance_threshold=None, risk_weight=None):
        # 使用配置常量作为默认值，允许运行时覆盖
        self.performance_threshold = performance_threshold if performance_threshold is not None else PERFORMANCE_THRESHOLD
        # 风险权重（0-1），越大越偏向风险，(1-risk_weight)偏向低运行时间
        self.risk_weight = risk_weight if risk_weight is not None else DEFAULT_RISK_WEIGHT
        self.models = {}
        self.scaler = MinMaxScaler()
        self.label_encoder = LabelEncoder()
        self.feature_names = []
        self.test_cases = []
        self.baseline_performance = {}
        self.available_commits = []
        self.best_model = None
        self.best_model_name = None
        # 集成学习相关
        self.use_ensemble = False
        self.ensemble_models = []
        self.ensemble_weights = []
        # 运行时间估计：历史均值与基线运行时间
        self.historical_runtime_mean = {}
        self.baseline_runtime = {}
        # 历史吞吐量均值：用于计算运行成本
        self.historical_throughput_mean = {}
        
        # 预测平衡相关
        self.optimal_threshold = DEFAULT_RISK_THRESHOLD
        self.calibration_factor = 1.0
        self.prediction_stats = {}
        # 当所有阈值下都无退化时改为按测试用例耗时推荐（不报错，仍给出合理推荐）
        self.recommendation_by_runtime_only = False
        
    def load_available_commits(self):
        """加载可用的commit列表（基于performance数据中实际存在的commits）"""
        # 直接使用performance数据中的commits，确保数据一致性
        from cpp.scripts.Constant import sql_performance_file
        performance_data = pd.read_csv(sql_performance_file)
        self.available_commits = list(performance_data['commit_hash'].unique())
        
        return self
        
    def load_and_merge_data(self):
        """加载并合并数据，包含commit指标、静态检测指标和性能历史特征"""
        # 先加载可用commit列表
        self.load_available_commits()
        
        # 1. 加载性能数据
        from cpp.scripts.Constant import sql_performance_file
        performance_data = pd.read_csv(sql_performance_file)
        performance_data = performance_data[performance_data['commit_hash'].isin(self.available_commits)]
        # 2. 加载静态检测数据
        from cpp.scripts.Constant import static_detection_file
        static_data = pd.read_csv(static_detection_file)
        static_data = static_data[static_data['commit_hash'].isin(self.available_commits)]
        
        # 3. 聚合静态检测数据按commit
        static_agg = static_data.groupby('commit_hash').agg({
            'mem_access_num': 'sum',
            'call_cycle_num': 'sum'
        }).reset_index()
        
        # 4. 与性能数据合并
        merged_data = pd.merge(performance_data, static_agg, on='commit_hash', how='left')
        
        # 填充缺失值
        merged_data['mem_access_num'] = merged_data['mem_access_num'].fillna(0)
        merged_data['call_cycle_num'] = merged_data['call_cycle_num'].fillna(0)
        
        # 5. 加载commit metrics数据并处理
        merged_data = self.add_commit_metrics(merged_data)
        
        # 6. 创建性能历史特征
        merged_data = self.create_performance_features(merged_data)
        
        # 7. 创建 regression 标签：从当前阈值起每次减 THRESHOLD_STEP 直到出现退化或到 0
        self.recommendation_by_runtime_only = False
        start_threshold = int(self.performance_threshold)
        thresholds = list(range(start_threshold, -1, -THRESHOLD_STEP))
        if thresholds and thresholds[-1] != 0:
            thresholds.append(0)
        for try_threshold in thresholds:
            self.performance_threshold = try_threshold
            merged_data = self.create_regression_labels(merged_data)
            if int(merged_data['regression'].sum()) >= 1:
                break
        if int(merged_data['regression'].sum()) == 0:
            self.recommendation_by_runtime_only = True
        
        # 8. 预计算各测试用例的历史平均运行时间和吞吐量，供预测阶段使用
        if 'time_elapsed' in merged_data.columns:
            self.historical_runtime_mean = merged_data.groupby('test_case')['time_elapsed'].mean().to_dict()
        else:
            self.historical_runtime_mean = {}
        
        # 预计算历史平均吞吐量（events_per_sec）
        self.historical_throughput_mean = merged_data.groupby('test_case')['events_per_sec'].mean().to_dict()
        
        return merged_data
        
    def add_commit_metrics(self, data):
        """添加commit metrics特征
        
        注意：commitmetric.csv 现在是 commit 级别的（每个 commit 一行，没有 impacted_test），
        不需要进行 groupby 聚合操作，直接按 commit 合并即可。
        """
        # 加载commit metrics数据 - 现在格式是 commit 级别的（没有 impacted_test）
        from cpp.scripts.Constant import bmk_commit_metrics_file
        metrics_data = pd.read_csv(bmk_commit_metrics_file)
        
        # 找到有交集的commits
        available_commits_set = set(self.available_commits)
        metrics_commits_set = set(metrics_data['commit'].unique())
        common_commits = available_commits_set & metrics_commits_set
        
        if len(common_commits) > 0:
            # commitmetric.csv 现在已经是 commit 级别的，不需要 groupby 聚合
            # 直接筛选有交集的 commits，然后重命名列合并
            metrics_filtered = metrics_data[metrics_data['commit'].isin(common_commits)].copy()
            
            # 重命名 commit 列为 commit_hash 以匹配 performance 数据
            metrics_filtered = metrics_filtered.rename(columns={'commit': 'commit_hash'})
            
            # 如果 metrics 数据中有 parent_commit 列，可以选择保留或删除
            # 由于这是 commit 级别的特征，parent_commit 对预测可能有用，先保留
            if 'parent_commit' in metrics_filtered.columns:
                # parent_commit 不是数值特征，可以选择保留或删除
                # 这里保留它，但不会用于模型训练（会在后续的特征选择中排除）
                pass
            
            # 与现有数据合并（使用 left join，保留所有 performance 数据）
            data = pd.merge(data, metrics_filtered, on='commit_hash', how='left')
            
            # 获取所有 metrics 列（除了 commit_hash）
            metrics_cols = [col for col in metrics_filtered.columns if col != 'commit_hash']
            
            # 为没有 metrics 数据的 commits 填充默认值
            # 数值列填充 0，字符串列（如 parent_commit）填充空字符串
            for col in metrics_cols:
                if data[col].dtype in ['int64', 'float64']:
                    data[col] = data[col].fillna(0)
                else:
                    # 非数值列（如 parent_commit）填充空字符串
                    data[col] = data[col].fillna('')
            # 添加空的 metrics 列，填充为 0
            # 需要根据实际的 commitmetric.csv 列结构来定义这些列
            base_metrics_cols = ['NS', 'ND', 'NF', 'Entropy', 'LA', 'LD', 'SOL', 'NTM', 'FN',
                                 'NDEV', 'AGE', 'EXP', 'REXP', 'Complexity', 'FANIN', 'FANOUT']
            
            # 添加 parent_commit 列（如果有）
            if 'parent_commit' in metrics_data.columns:
                data['parent_commit'] = ''
            
            # 添加所有语法结构变化列（从 metrics_data 中获取）
            syntax_features = [col for col in metrics_data.columns if col.endswith(('_add', '_del', '_chg'))]
            metrics_cols = base_metrics_cols + syntax_features
            
            for col in metrics_cols:
                if col in metrics_data.columns:
                    if metrics_data[col].dtype in ['int64', 'float64']:
                        data[col] = 0
                    else:
                        data[col] = ''
        
        return data
        
    def create_performance_features(self, data):
        """创建基于性能历史的特征"""
        # 为每个测试用例创建特征
        data = data.sort_values(['test_case', 'commit_hash'])
        
        # 添加基本性能特征
        data['events_per_sec_log'] = np.log1p(data['events_per_sec'])
        data['latency_avg_log'] = np.log1p(data['latency_avg'])
        data['latency_95th_log'] = np.log1p(data['latency_95th_percentile'])
        
        # 为每个测试用例计算相对性能指标
        performance_features = []
        
        for test_case in data['test_case'].unique():
            test_data = data[data['test_case'] == test_case].copy()
            test_data = test_data.sort_values('commit_hash')
            
            # 计算性能变化率（相对于第一次测量）
            if len(test_data) > 0:
                baseline_events = test_data['events_per_sec'].iloc[0]
                baseline_latency = test_data['latency_avg'].iloc[0]
                
                test_data['events_change_rate'] = (test_data['events_per_sec'] - baseline_events) / (baseline_events + 1e-8)
                test_data['latency_change_rate'] = (test_data['latency_avg'] - baseline_latency) / (baseline_latency + 1e-8)
                
                # 计算滚动统计特征（如果有足够数据）
                if len(test_data) >= 3:
                    test_data['events_rolling_mean'] = test_data['events_per_sec'].rolling(window=3, min_periods=1).mean()
                    test_data['events_rolling_std'] = test_data['events_per_sec'].rolling(window=3, min_periods=1).std().fillna(0)
                    test_data['latency_rolling_mean'] = test_data['latency_avg'].rolling(window=3, min_periods=1).mean()
                    test_data['latency_rolling_std'] = test_data['latency_avg'].rolling(window=3, min_periods=1).std().fillna(0)
                else:
                    test_data['events_rolling_mean'] = test_data['events_per_sec']
                    test_data['events_rolling_std'] = 0
                    test_data['latency_rolling_mean'] = test_data['latency_avg']
                    test_data['latency_rolling_std'] = 0
                
                performance_features.append(test_data)
        
        # 合并所有特征
        if performance_features:
            enhanced_data = pd.concat(performance_features, ignore_index=True)
        else:
            enhanced_data = data.copy()
            enhanced_data['events_change_rate'] = 0
            enhanced_data['latency_change_rate'] = 0
            enhanced_data['events_rolling_mean'] = enhanced_data['events_per_sec']
            enhanced_data['events_rolling_std'] = 0
            enhanced_data['latency_rolling_mean'] = enhanced_data['latency_avg']
            enhanced_data['latency_rolling_std'] = 0
        
        return enhanced_data
        
    def create_regression_labels(self, data):
        """创建performance regression标签"""
        # 获取基线性能（第一个commit的性能）
        baseline_commit = self.available_commits[0]
        baseline_data = data[data['commit_hash'] == baseline_commit]
        
        # 为每个测试用例存储基线性能
        self.baseline_performance = {}
        for _, row in baseline_data.iterrows():
            test_case = row['test_case']
            self.baseline_performance[test_case] = {
                'events_per_sec': row['events_per_sec'],
                'latency_avg': row['latency_avg']
            }
            # 记录基线运行时间（用于历史缺失时的兜底）
            if 'time_elapsed' in baseline_data.columns:
                rt = row['time_elapsed']
                self.baseline_runtime[test_case] = float(rt) if not pd.isna(rt) else 30.0
            else:
                self.baseline_runtime[test_case] = 30.0
        
        # 为每行数据计算regression标签
        regression_labels = []
        events_changes = []
        latency_changes = []
        
        # 统计缺省测试用例数量
        missing_baseline_count = 0
        performance_compared_count = 0
        
        for _, row in data.iterrows():
            test_case = row['test_case']
            
            if test_case in self.baseline_performance:
                # 有基线数据的测试用例：进行性能对比
                performance_compared_count += 1
                
                # 计算性能变化
                current_events = row['events_per_sec']
                baseline_events = self.baseline_performance[test_case]['events_per_sec']
                
                current_latency = row['latency_avg']
                baseline_latency = self.baseline_performance[test_case]['latency_avg']
                
                events_change = (current_events - baseline_events) / baseline_events * 100
                latency_change = (current_latency - baseline_latency) / baseline_latency * 100
                
                # 判断是否有性能退化
                has_regression = (events_change < -self.performance_threshold or 
                                latency_change > self.performance_threshold)
                
                regression_labels.append(1 if has_regression else 0)
                events_changes.append(events_change)
                latency_changes.append(latency_change)
            else:
                # 缺省测试用例：表示没有受到影响，直接标记为无性能退化
                missing_baseline_count += 1
                regression_labels.append(0)  # 缺省 = 无性能退化
                events_changes.append(0)     # 无变化
                latency_changes.append(0)    # 无变化
        
        data['regression'] = regression_labels
        data['events_change_pct'] = events_changes
        data['latency_change_pct'] = latency_changes
        
        return data
        
    def prepare_training_data(self, data):
        """准备训练数据，分割成训练集和测试集"""
        # 按commit顺序分割数据
        train_commits = self.available_commits[:TRAIN_COMMITS_COUNT]
        test_commits = self.available_commits[TRAIN_COMMITS_COUNT:TRAIN_COMMITS_COUNT+TEST_COMMITS_COUNT]
        train_data = data[data['commit_hash'].isin(train_commits)]
        test_data = data[data['commit_hash'].isin(test_commits)]
        
        # 准备特征（排除非特征列）
        # 修复：排除所有性能相关的列，只保留commit级别特征和测试用例编码
        non_feature_cols = ['commit_hash', 'test_case', 'regression', 
                           'events_per_sec', 'latency_avg', 'latency_95th_percentile',
                           'events_change_pct', 'latency_change_pct',
                           'time_elapsed', 'total_events', 'latency_min', 'latency_max', 
                           'latency_sum', 'events_avg', 'events_stddev', 
                           'execution_time_avg', 'execution_time_stddev',
                           'events_per_sec_log', 'latency_avg_log', 'latency_95th_log',
                           'events_change_rate', 'latency_change_rate',
                           'events_rolling_mean', 'events_rolling_std',
                           'latency_rolling_mean', 'latency_rolling_std',
                           'parent_commit']  # 排除 parent_commit（非数值特征）
        
        # 只选择数值类型的列作为特征（排除字符串类型的列）
        feature_cols = []
        for col in data.columns:
            if col not in non_feature_cols:
                # 只包含数值类型的列
                if data[col].dtype in ['int64', 'float64', 'int32', 'float32']:
                    feature_cols.append(col)
        
        self.feature_names = feature_cols
        
        # 编码测试用例名称（修复数据泄露问题）
        # 只在训练集上拟合编码器，避免数据泄露
        train_test_cases = train_data['test_case'].unique()
        self.label_encoder.fit(train_test_cases)
        
        # 为训练和测试数据添加编码特征
        train_data = train_data.copy()
        test_data = test_data.copy()
        
        # 训练集：直接转换
        train_data['test_case_encoded'] = self.label_encoder.transform(train_data['test_case'])
        
        # 测试集：处理未见过的测试用例
        test_case_encoded = []
        for test_case in test_data['test_case']:
            if test_case in self.label_encoder.classes_:
                # 见过的测试用例，正常编码
                test_case_encoded.append(self.label_encoder.transform([test_case])[0])
            else:
                # 未见过的测试用例，使用默认值（训练集中最常见的测试用例编码）
                most_common_encoded = self.label_encoder.transform([train_test_cases[0]])[0]
                test_case_encoded.append(most_common_encoded)
        
        test_data['test_case_encoded'] = test_case_encoded
        
        # 更新特征列表
        feature_cols.append('test_case_encoded')
        self.feature_names = feature_cols
        
        # 准备特征和标签
        X_train = train_data[feature_cols]
        y_train = train_data['regression']
        X_test = test_data[feature_cols]
        y_test = test_data['regression']
        
        # 验证数据泄露修复
        train_test_cases_set = set(train_test_cases)
        test_test_cases_set = set(test_data['test_case'].unique())
        unseen_test_cases = test_test_cases_set - train_test_cases_set
        
        return X_train, y_train, X_test, y_test, test_data
        
    def train_models(self, X_train, y_train):
        """训练多个模型。当 recommendation_by_runtime_only 时仅训练一个占位 RF（全 0 标签），推荐时按耗时排序。"""
        # 标准化特征
        X_train_scaled = self.scaler.fit_transform(X_train)
        n_classes = len(np.unique(y_train))
        
        if getattr(self, 'recommendation_by_runtime_only', False):
            # 真无退化：按耗时推荐，只训练一个占位模型以便保存/加载结构一致
            self.models = {}
            model = RandomForestClassifier(n_estimators=50, max_depth=5, random_state=42)
            model.fit(X_train_scaled, y_train)
            self.models['RF'] = model
            self.best_model = model
            self.best_model_name = 'RF'
            self.use_ensemble = False
            self.ensemble_models = []
            self.ensemble_weights = []
            return self.models
        
        # 目标必须包含至少两个类别（0 和 1），否则分类器无法训练
        if n_classes < 2:
            raise ValueError(
                "Training data has only one class (regression=%s). "
                "The recommend model needs both regression=0 and regression=1 in performance data to train. "
                "Ensure your performance.csv has enough commits so that some (commit, test_case) rows have regression=1."
            % list(np.unique(y_train)))
        
        # 处理类别不平衡（少数类过少时跳过 SMOTETomek，与 model 脚本一致）
        X_train_balanced, y_train_balanced = safe_smote_tomek(X_train_scaled, y_train, random_state=42, k_neighbors=5)
        
        # 定义模型 - 扩展更多模型以提高预测性能
        algorithms = {
            'RF': RandomForestClassifier,
            'LR': LogisticRegression,
            'DT': DecisionTreeClassifier,
            'SVM': LinearSVC,
            'NB': GaussianNB,
            'MLP': MLPClassifier
        }
        
        # 如果XGBoost可用，添加它
        if XGB_AVAILABLE:
            algorithms['XGBoost'] = XGBClassifier
        
        # 如果LightGBM可用，添加它
        if LGBM_AVAILABLE:
            algorithms['LGBM'] = LGBMClassifier
        
        # 模型参数 - 为每个模型配置最优参数
        algo_param_dist = {
            'RF': {'n_estimators': 200, 'max_depth': None, 'max_features': 'sqrt',
                   'random_state': 42, 'class_weight': 'balanced', 'min_samples_split': 2},
            'LR': {'max_iter': 1000, 'class_weight': 'balanced', 'C': 1.0, 'random_state': 42},
            'DT': {'criterion': 'entropy', 'max_features': None, 'max_depth': None,
                   'min_samples_leaf': 1, 'min_samples_split': 2,
                   'random_state': 42, 'class_weight': 'balanced'},
            'SVM': {'C': 1.0, 'class_weight': 'balanced', 'random_state': 42, 'max_iter': 1000},
            'NB': {'var_smoothing': 1e-9},
            'MLP': {'hidden_layer_sizes': (100, 50), 'max_iter': 500, 'random_state': 42,
                   'early_stopping': True, 'validation_fraction': 0.1}
        }
        
        # 如果XGBoost可用，添加参数配置
        if XGB_AVAILABLE:
            algo_param_dist['XGBoost'] = {
                'n_estimators': 200, 'max_depth': 6, 'learning_rate': 0.1,
                'random_state': 42, 'eval_metric': 'logloss'
            }
        
        # 如果LightGBM可用，添加参数配置
        if LGBM_AVAILABLE:
            algo_param_dist['LGBM'] = {
                'n_estimators': 200, 'max_depth': 6, 'learning_rate': 0.1,
                'random_state': 42, 'class_weight': 'balanced', 'num_leaves': 31
            }
        
        # 训练所有模型
        results = {}
        for algo_name, algo_class in algorithms.items():
            model = algo_class(**algo_param_dist[algo_name])
            
            # 根据模型类型选择训练数据和预处理方式
            if algo_name in ['LR', 'SVM', 'MLP']:
                # 这些模型需要平衡的数据
                model.fit(X_train_balanced, y_train_balanced)
            elif algo_name == 'NB':
                # GaussianNB可以使用标准化数据
                model.fit(X_train_scaled, y_train)
            else:
                # RF, DT, XGBoost, LGBM使用标准化数据
                model.fit(X_train_scaled, y_train)
            
            self.models[algo_name] = model
            results[algo_name] = model
        
        return results
        
    def evaluate_models(self, X_test, y_test):
        """评估所有模型并选择最佳模型"""
        X_test_scaled = self.scaler.transform(X_test)
        
        model_performance = {}
        
        for algo_name, model in self.models.items():
            # 所有模型都使用标准化数据
            test_data = X_test_scaled
            
            # 预测
            y_pred = model.predict(test_data)
            
            # 获取概率
            if hasattr(model, "predict_proba"):
                y_prob = model.predict_proba(test_data)[:, 1]
            else:  # SVM
                y_prob = model.decision_function(test_data)
                y_prob = (y_prob - y_prob.min()) / (y_prob.max() - y_prob.min())
            
            # 计算指标
            accuracy = accuracy_score(y_test, y_pred)
            roc_auc = roc_auc_score(y_test, y_prob)
            
            # PR AUC
            precision, recall, _ = precision_recall_curve(y_test, y_prob)
            pr_auc = auc(recall, precision)
            
            # 校准概率
            if ENABLE_PROBABILITY_CALIBRATION:
                y_prob_calibrated = self.calibrate_probabilities(y_prob)
            else:
                y_prob_calibrated = y_prob
            
            # 计算高风险预测准确率（使用动态阈值）
            if ENABLE_DYNAMIC_THRESHOLD:
                # 使用最优阈值
                high_risk_threshold = self.optimal_threshold
            else:
                high_risk_threshold = DEFAULT_RISK_THRESHOLD
            
            high_risk_predictions = (y_prob_calibrated > high_risk_threshold)
            high_risk_accurate = sum((high_risk_predictions) & (y_test == 1))
            high_risk_total = sum(high_risk_predictions)
            high_risk_accuracy = high_risk_accurate / high_risk_total if high_risk_total > 0 else 0
            
            model_performance[algo_name] = {
                'accuracy': accuracy,
                'roc_auc': roc_auc,
                'pr_auc': pr_auc,
                'high_risk_accuracy': high_risk_accuracy,
                'high_risk_total': high_risk_total,
                'high_risk_accurate': high_risk_accurate
            }
        
        # 选择最佳模型（基于ROC-AUC）
        best_algo = max(model_performance.keys(), key=lambda x: model_performance[x]['roc_auc'])
        self.best_model = self.models[best_algo]
        self.best_model_name = best_algo
        
        # 使用最佳模型进行阈值优化
        if ENABLE_DYNAMIC_THRESHOLD:
            best_model_prob = None
            if hasattr(self.best_model, "predict_proba"):
                best_model_prob = self.best_model.predict_proba(X_test_scaled)[:, 1]
            else:
                best_model_score = self.best_model.decision_function(X_test_scaled)
                best_model_prob = (best_model_score - best_model_score.min()) / (best_model_score.max() - best_model_score.min())
            
            # 校准最佳模型的概率
            if ENABLE_PROBABILITY_CALIBRATION:
                best_model_prob = self.calibrate_probabilities(best_model_prob)
            
            # 找到最优阈值
            self.find_optimal_threshold(y_test, best_model_prob)
        
        return model_performance
        
    def setup_ensemble(self, model_performance, top_n=None):
        """设置集成学习，使用性能最好的前N个模型"""
        if top_n is None:
            top_n = ENSEMBLE_TOP_N
        # 按准确率排序，选择前N个模型
        sorted_models = sorted(model_performance.items(), key=lambda x: x[1]['accuracy'], reverse=True)
        top_models = sorted_models[:top_n]
        
        self.ensemble_models = []
        self.ensemble_weights = []
        
        for algo_name, perf in top_models:
            self.ensemble_models.append((algo_name, self.models[algo_name]))
            # 使用准确率作为权重
            self.ensemble_weights.append(perf['accuracy'])
        
        # 归一化权重
        total_weight = sum(self.ensemble_weights)
        self.ensemble_weights = [w / total_weight for w in self.ensemble_weights]
        
        self.use_ensemble = True
        
        return self.ensemble_models
    
    def find_optimal_threshold(self, y_test, y_prob, target_ratio=None):
        """找到最优的风险阈值，使高风险预测比例接近目标比例"""
        if target_ratio is None:
            target_ratio = BALANCE_TARGET_RATIO
        
        # 尝试不同的阈值
        thresholds = np.arange(0.1, 0.9, 0.05)
        best_threshold = 0.5
        best_ratio_diff = float('inf')
        
        for threshold in thresholds:
            high_risk_count = np.sum(y_prob > threshold)
            high_risk_ratio = high_risk_count / len(y_prob)
            ratio_diff = abs(high_risk_ratio - target_ratio)
            
            if ratio_diff < best_ratio_diff:
                best_ratio_diff = ratio_diff
                best_threshold = threshold
        
        self.optimal_threshold = best_threshold
        
        return best_threshold
    
    def calibrate_probabilities(self, y_prob):
        """校准概率分布，使预测更加激进"""
        if not ENABLE_PROBABILITY_CALIBRATION:
            return y_prob
        
        # 方法1: 幂变换 - 使概率分布更加激进
        calibrated_probs = np.power(y_prob, 0.7)  # 0.7 < 1，使概率更激进
        
        # 方法2: 线性拉伸 - 扩大概率范围
        min_prob = np.min(calibrated_probs)
        max_prob = np.max(calibrated_probs)
        if max_prob > min_prob:
            calibrated_probs = (calibrated_probs - min_prob) / (max_prob - min_prob)
        
        # 方法3: 确保概率在合理范围内
        calibrated_probs = np.clip(calibrated_probs, 0.01, 0.99)
        
        return calibrated_probs
    
    def balance_predictions(self, predictions, target_ratio=None):
        """平衡预测结果，确保高风险预测比例接近目标"""
        if not ENABLE_PREDICTION_BALANCE:
            return predictions
        
        if target_ratio is None:
            target_ratio = BALANCE_TARGET_RATIO
        
        # 按风险概率排序
        sorted_predictions = sorted(predictions, key=lambda x: x['regression_risk'], reverse=True)
        
        # 计算应该标记为高风险的测试用例数量
        total_count = len(predictions)
        target_high_risk_count = int(total_count * target_ratio)
        
        # 重新分配风险标签
        for i, pred in enumerate(sorted_predictions):
            if i < target_high_risk_count:
                # 前target_high_risk_count个标记为高风险
                pred['is_high_risk'] = True
                pred['balanced_risk'] = max(pred['regression_risk'], 0.6)  # 确保高风险预测有足够的置信度
            else:
                # 其余标记为低风险
                pred['is_high_risk'] = False
                pred['balanced_risk'] = min(pred['regression_risk'], 0.4)  # 确保低风险预测有足够的置信度
        
        # 统计平衡后的结果
        high_risk_count = sum(1 for p in predictions if p['is_high_risk'])
        return predictions
        
    def ensemble_predict(self, feature_vector):
        """使用集成模型进行预测"""
        if not self.use_ensemble:
            raise ValueError("集成学习未设置，请先调用setup_ensemble()")
        
        predictions = []
        
        for (algo_name, model), weight in zip(self.ensemble_models, self.ensemble_weights):
            # 所有模型都使用标准化数据
            test_vector = self.scaler.transform(feature_vector)
            
            # 获取预测概率
            if hasattr(model, "predict_proba"):
                prob = model.predict_proba(test_vector)[0, 1]
            else:
                score = model.decision_function(test_vector)[0]
                prob = 1 / (1 + np.exp(-score))
            
            predictions.append(prob * weight)
        
        # 返回加权平均概率
        return sum(predictions)
        
    def calculate_dynamic_recommendation_size(self, commit_features):
        """根据commit的修改量、修改分布熵和静态特征动态计算推荐数量"""
        base_size = BASE_RECOMMENDATION_SIZE
        
        # 修改量因子（如果有commit metrics）
        lines_changed = commit_features.get('LA', 0) + commit_features.get('LD', 0)
        modification_factor = 1 + np.log1p(lines_changed) / 10
        
        # 修改分布熵因子
        entropy = commit_features.get('Entropy', 0)
        entropy_factor = 1 + entropy
        
        # 文件数量因子
        files_changed = commit_features.get('NF', 1)
        file_factor = 1 + np.log1p(files_changed) / 5
        
        # 复杂度因子
        complexity = commit_features.get('Complexity', 0)
        complexity_factor = 1 + complexity / 100
        
        # 静态检测因子
        mem_access = commit_features.get('mem_access_num', 0)
        mem_factor = 1 + np.log1p(mem_access) / 20
        
        call_cycle = commit_features.get('call_cycle_num', 0)
        call_factor = 1 + np.log1p(call_cycle) / 30
        
        # 计算最终推荐数量
        total_factor = modification_factor * entropy_factor * file_factor * complexity_factor * mem_factor * call_factor
        recommended_size = int(base_size * total_factor)
        
        # 限制在合理范围内
        recommended_size = max(MIN_RECOMMENDATION_SIZE, min(MAX_RECOMMENDATION_SIZE, recommended_size))
        
        return recommended_size, {
            'lines_changed': lines_changed,
            'entropy': entropy,
            'files_changed': files_changed,
            'complexity': complexity,
            'mem_access_num': mem_access,
            'call_cycle_num': call_cycle,
            'recommended_size': recommended_size
        }
        
    def predict_test_commits(self, test_data):
        """为测试集中的每个commit生成BMK推荐
        
        重要：此函数只使用commit级别特征和测试用例名称进行预测，
        不包含测试用例的真实性能数据，符合真实预测场景。
        """
        test_commits = self.available_commits[TRAIN_COMMITS_COUNT:TRAIN_COMMITS_COUNT+TEST_COMMITS_COUNT]
        all_recommendations = {}
        
        for commit in test_commits:
            commit_data = test_data[test_data['commit_hash'] == commit]
            if len(commit_data) == 0:
                continue
            
            # 获取commit的特征（取第一行的commit级别特征）
            first_row = commit_data.iloc[0]
            commit_features = {
                'LA': first_row.get('LA', 0),
                'LD': first_row.get('LD', 0),
                'Entropy': first_row.get('Entropy', 0),
                'NF': first_row.get('NF', 0),
                'Complexity': first_row.get('Complexity', 0),
                'mem_access_num': first_row.get('mem_access_num', 0),
                'call_cycle_num': first_row.get('call_cycle_num', 0)
            }
            
            # 动态计算推荐数量
            recommended_size, size_details = self.calculate_dynamic_recommendation_size(commit_features)
            
            # 为每个测试用例预测风险
            test_predictions = []
            # 计算运行成本：30秒 / 历史平均吞吐量 = 实际运行代价
            estimated_costs = []
            for _, r in commit_data.iterrows():
                tc = r['test_case']
                # 获取历史平均吞吐量（events_per_sec）
                historical_throughput = self.historical_throughput_mean.get(tc)
                if historical_throughput is None or (isinstance(historical_throughput, float) and np.isnan(historical_throughput)):
                    # 如果历史数据缺失，使用当前commit的吞吐量
                    current_throughput = r.get('events_per_sec', 1000)  # 默认1000 events/sec
                    historical_throughput = current_throughput
                
                # 运行成本 = 30秒 / 吞吐量，吞吐量越高，成本越低
                # 为了避免除零，添加小的epsilon
                cost = 30.0 / (historical_throughput + 1e-6)
                estimated_costs.append(float(cost))
            
            estimated_costs = np.array(estimated_costs, dtype=float)
            cost_min = float(np.min(estimated_costs)) if len(estimated_costs) > 0 else 0.03
            cost_max = float(np.max(estimated_costs)) if len(estimated_costs) > 0 else 0.3
            cost_range = (cost_max - cost_min) if (cost_max - cost_min) > 1e-6 else 1.0
            
            for idx, (_, row) in enumerate(commit_data.iterrows()):
                test_case = row['test_case']
                
                # 准备特征向量 - 修复：只使用commit级别特征和测试用例编码
                # 创建特征向量，只包含commit级别特征和测试用例编码
                feature_vector = []
                for feature_name in self.feature_names:
                    if feature_name == 'test_case_encoded':
                        # 测试用例编码
                        if test_case in self.label_encoder.classes_:
                            feature_vector.append(self.label_encoder.transform([test_case])[0])
                        else:
                            # 使用默认编码
                            train_test_cases = self.label_encoder.classes_
                            default_encoded = self.label_encoder.transform([train_test_cases[0]])[0]
                            feature_vector.append(default_encoded)
                    else:
                        # commit级别特征（所有测试用例共享）
                        feature_vector.append(first_row.get(feature_name, 0))
                
                feature_vector = np.array(feature_vector).reshape(1, -1)
                
                # 所有模型都使用标准化数据
                test_vector = self.scaler.transform(feature_vector)
                
                # 预测风险概率
                if self.use_ensemble:
                    # 使用集成学习
                    risk_prob = self.ensemble_predict(feature_vector)
                else:
                    # 使用单个最佳模型
                    if hasattr(self.best_model, "predict_proba"):
                        risk_prob = self.best_model.predict_proba(test_vector)[0, 1]
                    else:
                        risk_score = self.best_model.decision_function(test_vector)[0]
                        risk_prob = 1 / (1 + np.exp(-risk_score))
                
                # 校准概率
                if ENABLE_PROBABILITY_CALIBRATION:
                    risk_prob = self.calibrate_probabilities(np.array([risk_prob]))[0]
                
                # 获取运行成本（基于吞吐量计算）
                runtime_cost = float(estimated_costs[idx])
                # 获取对应的历史吞吐量
                historical_throughput = self.historical_throughput_mean.get(test_case)
                if historical_throughput is None or (isinstance(historical_throughput, float) and np.isnan(historical_throughput)):
                    historical_throughput = row.get('events_per_sec', 1000)
                
                # 归一化运行成本到[0,1]（成本越高，归一化值越大）
                cost_norm = (runtime_cost - cost_min) / cost_range
                # 运行成本得分（成本越低越好）映射为效率得分（越大越好）
                efficiency = 1.0 - cost_norm
                # 综合评分：风险与效率的加权
                combined_score = float(self.risk_weight) * float(risk_prob) + (1.0 - float(self.risk_weight)) * float(efficiency)
                
                test_predictions.append({
                    'test_case': test_case,
                    'regression_risk': risk_prob,
                    'actual_regression': row['regression'],
                    'events_change': row['events_change_pct'],
                    'latency_change': row['latency_change_pct'],
                    'runtime_cost': runtime_cost,
                    'historical_throughput': historical_throughput,
                    'efficiency': efficiency,
                    'combined_score': combined_score
                })
            
            # 应用预测平衡
            if ENABLE_PREDICTION_BALANCE:
                test_predictions = self.balance_predictions(test_predictions)
            
            # 按综合评分排序（优先高风险与低运行时间），再用风险概率做次级排序
            test_predictions.sort(key=lambda x: (x['combined_score'], x['regression_risk']), reverse=True)
            top_recommendations = test_predictions[:recommended_size]
            
            all_recommendations[commit] = {
                'recommendations': top_recommendations,
                'all_predictions': test_predictions,
                'recommended_size': recommended_size,
                'size_calculation': size_details,
                'risk_weight': self.risk_weight
            }
        
        return all_recommendations
        
    def save_model(self, model_file=None):
        """保存训练好的模型"""
        if model_file is None:
            model_file = RECOMMEND_SAVED_MODEL_FILE
        
        # Ensure directory exists
        RECOMMEND_SAVED_MODEL_DIR.mkdir(parents=True, exist_ok=True, mode=0o755)
        
        # Prepare model package
        model_package = {
            'models': self.models,
            'scaler': self.scaler,
            'label_encoder': self.label_encoder,
            'feature_names': self.feature_names,
            'test_cases': self.test_cases,
            'baseline_performance': self.baseline_performance,
            'available_commits': self.available_commits,
            'best_model': self.best_model,
            'best_model_name': self.best_model_name,
            'use_ensemble': self.use_ensemble,
            'ensemble_models': self.ensemble_models,
            'ensemble_weights': self.ensemble_weights,
            'historical_runtime_mean': self.historical_runtime_mean,
            'baseline_runtime': self.baseline_runtime,
            'historical_throughput_mean': self.historical_throughput_mean,
            'optimal_threshold': self.optimal_threshold,
            'calibration_factor': self.calibration_factor,
            'performance_threshold': self.performance_threshold,
            'risk_weight': self.risk_weight,
            'recommendation_by_runtime_only': getattr(self, 'recommendation_by_runtime_only', False)
        }
        
        # Save to file
        with open(model_file, 'wb') as f:
            pickle.dump(model_package, f)
        
        return model_file
    
    @classmethod
    def load_model(cls, model_file=None):
        """加载保存的模型"""
        if model_file is None:
            model_file = RECOMMEND_SAVED_MODEL_FILE
        
        if not os.path.exists(model_file):
            raise FileNotFoundError(f"Model file not found: {model_file}\nPlease run with --build first to train and save models.")
        
        with open(model_file, 'rb') as f:
            model_package = pickle.load(f)
        
        # Create predictor instance
        predictor = cls(
            performance_threshold=model_package.get('performance_threshold', PERFORMANCE_THRESHOLD),
            risk_weight=model_package.get('risk_weight', DEFAULT_RISK_WEIGHT)
        )
        
        # Restore all attributes
        predictor.models = model_package['models']
        predictor.scaler = model_package['scaler']
        predictor.label_encoder = model_package['label_encoder']
        predictor.feature_names = model_package['feature_names']
        predictor.test_cases = model_package['test_cases']
        predictor.baseline_performance = model_package['baseline_performance']
        predictor.available_commits = model_package['available_commits']
        predictor.best_model = model_package['best_model']
        predictor.best_model_name = model_package['best_model_name']
        predictor.use_ensemble = model_package.get('use_ensemble', False)
        predictor.ensemble_models = model_package.get('ensemble_models', [])
        predictor.ensemble_weights = model_package.get('ensemble_weights', [])
        predictor.historical_runtime_mean = model_package.get('historical_runtime_mean', {})
        predictor.baseline_runtime = model_package.get('baseline_runtime', {})
        predictor.historical_throughput_mean = model_package.get('historical_throughput_mean', {})
        predictor.optimal_threshold = model_package.get('optimal_threshold', DEFAULT_RISK_THRESHOLD)
        predictor.calibration_factor = model_package.get('calibration_factor', 1.0)
        predictor.recommendation_by_runtime_only = model_package.get('recommendation_by_runtime_only', False)
        
        return predictor
    
    def predict_last_commit(self):
        """预测最后一个 commit（从 commitmetric.csv 中读取）"""
        from cpp.scripts.Constant import bmk_commit_metrics_file
        
        # Read commitmetric.csv to get the last commit
        commit_data = pd.read_csv(bmk_commit_metrics_file)
        if len(commit_data) == 0:
            raise ValueError("commitmetric.csv is empty")
        
        last_commit = commit_data.iloc[-1]['commit']
        
        # Load and merge data for this commit
        merged_data = self.load_and_merge_data()
        commit_data_filtered = merged_data[merged_data['commit_hash'] == last_commit]
        
        if len(commit_data_filtered) == 0:
            raise ValueError(f"No data found for commit {last_commit}")
        
        # Add test_case_encoded column if it's in feature_names
        if 'test_case_encoded' in self.feature_names:
            test_case_encoded = []
            for test_case in commit_data_filtered['test_case']:
                if test_case in self.label_encoder.classes_:
                    test_case_encoded.append(self.label_encoder.transform([test_case])[0])
                else:
                    # Use default encoding for unseen test cases
                    train_test_cases = self.label_encoder.classes_
                    default_encoded = self.label_encoder.transform([train_test_cases[0]])[0]
                    test_case_encoded.append(default_encoded)
            commit_data_filtered = commit_data_filtered.copy()
            commit_data_filtered['test_case_encoded'] = test_case_encoded
        
        # Prepare features
        X = commit_data_filtered[self.feature_names]
        X_scaled = self.scaler.transform(X)
        
        # Get commit features for recommendation size calculation
        first_row = commit_data_filtered.iloc[0]
        commit_features = {
            'LA': first_row.get('LA', 0),
            'LD': first_row.get('LD', 0),
            'Entropy': first_row.get('Entropy', 0),
            'NF': first_row.get('NF', 0),
            'Complexity': first_row.get('Complexity', 0),
            'mem_access_num': first_row.get('mem_access_num', 0),
            'call_cycle_num': first_row.get('call_cycle_num', 0)
        }
        
        # Calculate recommendation size
        recommended_size, size_details = self.calculate_dynamic_recommendation_size(commit_features)
        
        # Predict for each test case
        test_predictions = []
        for idx, (_, row) in enumerate(commit_data_filtered.iterrows()):
            test_case = row['test_case']
            
            # Get feature vector (already normalized)
            test_vector = X_scaled[idx:idx+1]  # Keep 2D shape for model prediction
            
            # Predict risk probability (same logic as predict_test_commits)
            if self.use_ensemble:
                # Use ensemble learning (need unnormalized features)
                feature_vector = X.iloc[idx].values.reshape(1, -1)
                regression_risk = self.ensemble_predict(feature_vector)
            else:
                # Use single best model
                if hasattr(self.best_model, "predict_proba"):
                    regression_risk = self.best_model.predict_proba(test_vector)[0, 1]
                else:
                    risk_score = self.best_model.decision_function(test_vector)[0]
                    regression_risk = 1 / (1 + np.exp(-risk_score))
            
            # Calibrate probability if enabled
            if ENABLE_PROBABILITY_CALIBRATION:
                regression_risk = self.calibrate_probabilities(np.array([regression_risk]))[0]
            
            # Get baseline runtime
            baseline_runtime = self.baseline_runtime.get(test_case, 30.0)
            
            test_predictions.append({
                'test_case': test_case,
                'regression_risk': regression_risk,
                'baseline_runtime': baseline_runtime
            })
        
        # Get predictions
        all_predictions = {}
        for commit in [last_commit]:
            
            # Sort by risk and select top N
            test_predictions.sort(key=lambda x: x['regression_risk'], reverse=True)
            top_predictions = test_predictions[:recommended_size]
            
            all_predictions[commit] = {
                'commit': commit,
                'recommended_size': recommended_size,
                'size_details': size_details,
                'all_predictions': top_predictions
            }
        
        return all_predictions
    
    def predict_commit_without_performance(self, commit_hash):
        """
        对有 commitmetric、无 performance 的 commit 做测试推荐（性能测试前的推荐）。
        该 commit 必须在 commitmetric 中，且不能在 performance 中；静态检测可有可无。
        若为 runtime-only 模式（训练时无退化），则按测试用例耗时降序推荐，保证给出合理推荐。
        """
        from cpp.scripts.Constant import bmk_commit_metrics_file, sql_performance_file, static_detection_file
        
        metrics_data = pd.read_csv(bmk_commit_metrics_file)
        if metrics_data.columns[0] == 'commit':
            metrics_commits = set(metrics_data['commit'].values)
        else:
            metrics_commits = set(metrics_data['commit_hash'].values) if 'commit_hash' in metrics_data.columns else set(metrics_data['commit'].values)
        if commit_hash not in metrics_commits:
            raise ValueError(f"Commit {commit_hash} not found in commitmetric. It must have commitmetric to predict.")
        
        performance_data = pd.read_csv(sql_performance_file)
        perf_commits = set(performance_data['commit_hash'].unique())
        if commit_hash in perf_commits:
            raise ValueError(f"Commit {commit_hash} has performance data. For --use we predict only commits without performance.")
        
        # 无退化模式：按测试用例耗时降序推荐（耗时长的优先，作为合理默认）
        if getattr(self, 'recommendation_by_runtime_only', False):
            if 'commit' in metrics_data.columns:
                row_metrics = metrics_data[metrics_data['commit'] == commit_hash].iloc[0:1]
            else:
                row_metrics = metrics_data[metrics_data['commit_hash'] == commit_hash].iloc[0:1]
            if len(row_metrics) == 0:
                raise ValueError(f"Commit {commit_hash} not found in commitmetric.")
            row_metrics = row_metrics.iloc[0]
            static_data = pd.read_csv(static_detection_file)
            if 'commit_hash' not in static_data.columns and 'commit' in static_data.columns:
                static_data = static_data.rename(columns={'commit': 'commit_hash'})
            static_row = static_data[static_data['commit_hash'] == commit_hash]
            mem_acc = int(static_row['mem_access_num'].sum()) if len(static_row) > 0 else 0
            call_cyc = int(static_row['call_cycle_num'].sum()) if len(static_row) > 0 else 0
            commit_features = {
                'LA': float(row_metrics.get('LA', 0)), 'LD': float(row_metrics.get('LD', 0)),
                'Entropy': float(row_metrics.get('Entropy', 0)), 'NF': float(row_metrics.get('NF', 0)),
                'Complexity': float(row_metrics.get('Complexity', 0)),
                'mem_access_num': mem_acc, 'call_cycle_num': call_cyc
            }
            recommended_size, size_details = self.calculate_dynamic_recommendation_size(commit_features)
            sorted_tests = sorted(
                self.test_cases,
                key=lambda tc: self.baseline_runtime.get(tc, 30.0),
                reverse=True
            )
            top_tests = sorted_tests[:recommended_size]
            test_predictions = [
                {'test_case': tc, 'regression_risk': 0.5, 'baseline_runtime': self.baseline_runtime.get(tc, 30.0)}
                for tc in top_tests
            ]
            return {
                commit_hash: {
                    'commit': commit_hash,
                    'recommended_size': recommended_size,
                    'size_details': size_details,
                    'all_predictions': test_predictions
                }
            }
        
        # 取该 commit 的 metrics 行（commit 级别）
        if 'commit' in metrics_data.columns:
            row_metrics = metrics_data[metrics_data['commit'] == commit_hash].iloc[0:1]
        else:
            row_metrics = metrics_data[metrics_data['commit_hash'] == commit_hash].iloc[0:1]
        if len(row_metrics) == 0:
            raise ValueError(f"Commit {commit_hash} not found in commitmetric.")
        row_metrics = row_metrics.iloc[0]
        
        static_data = pd.read_csv(static_detection_file)
        if 'commit_hash' not in static_data.columns and 'commit' in static_data.columns:
            static_data = static_data.rename(columns={'commit': 'commit_hash'})
        static_row = static_data[static_data['commit_hash'] == commit_hash]
        if len(static_row) > 0:
            mem_access_num = static_row['mem_access_num'].sum()
            call_cycle_num = static_row['call_cycle_num'].sum()
        else:
            mem_access_num = 0
            call_cycle_num = 0
        
        # 为每个 test_case 构造一行特征（与训练时 feature_names 一致）
        rows = []
        for test_case in self.test_cases:
            d = {}
            for col in self.feature_names:
                if col == 'test_case_encoded':
                    if test_case in self.label_encoder.classes_:
                        d[col] = self.label_encoder.transform([test_case])[0]
                    else:
                        d[col] = self.label_encoder.transform([self.label_encoder.classes_[0]])[0]
                elif col in row_metrics.index and pd.notna(row_metrics.get(col)):
                    v = row_metrics[col]
                    d[col] = float(v) if isinstance(v, (np.floating, np.integer)) else v
                elif col == 'mem_access_num':
                    d[col] = mem_access_num
                elif col == 'call_cycle_num':
                    d[col] = call_cycle_num
                else:
                    d[col] = 0
            rows.append(d)
        
        X = pd.DataFrame(rows)[self.feature_names]
        X_scaled = self.scaler.transform(X)
        
        commit_features = {
            'LA': float(row_metrics.get('LA', 0)),
            'LD': float(row_metrics.get('LD', 0)),
            'Entropy': float(row_metrics.get('Entropy', 0)),
            'NF': float(row_metrics.get('NF', 0)),
            'Complexity': float(row_metrics.get('Complexity', 0)),
            'mem_access_num': mem_access_num,
            'call_cycle_num': call_cycle_num
        }
        recommended_size, size_details = self.calculate_dynamic_recommendation_size(commit_features)
        
        test_predictions = []
        for idx, test_case in enumerate(self.test_cases):
            test_vector = X_scaled[idx:idx+1]
            if self.use_ensemble:
                feature_vector = X.iloc[idx].values.reshape(1, -1)
                regression_risk = self.ensemble_predict(feature_vector)
            else:
                if hasattr(self.best_model, "predict_proba"):
                    regression_risk = self.best_model.predict_proba(test_vector)[0, 1]
                else:
                    risk_score = self.best_model.decision_function(test_vector)[0]
                    regression_risk = 1 / (1 + np.exp(-risk_score))
            if ENABLE_PROBABILITY_CALIBRATION:
                regression_risk = self.calibrate_probabilities(np.array([regression_risk]))[0]
            baseline_runtime = self.baseline_runtime.get(test_case, 30.0)
            test_predictions.append({
                'test_case': test_case,
                'regression_risk': regression_risk,
                'baseline_runtime': baseline_runtime
            })
        
        test_predictions.sort(key=lambda x: x['regression_risk'], reverse=True)
        top_predictions = test_predictions[:recommended_size]
        all_predictions = {
            commit_hash: {
                'commit': commit_hash,
                'recommended_size': recommended_size,
                'size_details': size_details,
                'all_predictions': top_predictions
            }
        }
        return all_predictions
    
    def save_results_to_files(self, all_recommendations):
        """保存基础模型和效益模型的结果（各一个JSON文件）"""
        result_dir = RESULT_DIR
        os.makedirs(result_dir, exist_ok=True)
        
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        
        # 1. 基础模型结果（JSON，包含所有推荐和概率等信息）
        basic_result_file = os.path.join(result_dir, f'final_bmk_basic_{timestamp}.json')
        with open(basic_result_file, 'w') as f:
            json.dump(all_recommendations, f, indent=2, default=str)
        
        # 2. 生成 / 更新基线运行时间文件（平均运行时间估算），供效益模型使用
        baseline_runtime = {}
        # 优先使用在建模阶段预计算的历史平均运行时间
        if self.historical_runtime_mean:
            from cpp.scripts.Constant import bmk_baseline_runtime_file
            os.makedirs(os.path.dirname(bmk_baseline_runtime_file), exist_ok=True)
            
            runtime_df = pd.DataFrame({
                'bmkname': list(self.historical_runtime_mean.keys()),
                'time': list(self.historical_runtime_mean.values())
            })
            runtime_df.to_csv(bmk_baseline_runtime_file, index=False)
            baseline_runtime = dict(zip(runtime_df['bmkname'], runtime_df['time']))
        else:
            # 如果历史均值不存在，则尝试从现有基线文件加载
            baseline_runtime = load_baseline_runtime()
        
        # 3. 效益模型 - 基于基础模型结果转换并保存为JSON
        benefit_predictions = convert_to_benefit_predictions(all_recommendations, baseline_runtime)
        benefit_file = save_benefit_results(benefit_predictions, result_dir, timestamp)
        
        
        return {
            'basic_result': basic_result_file,
            'benefit_result': benefit_file,
        }
        
    def generate_analysis_report(self, all_recommendations, timestamp, result_dir):
        """生成性能分析报告"""
        analysis_file = os.path.join(result_dir, f'final_bmk_analysis_{timestamp}.md')
        
        with open(analysis_file, 'w') as f:
            f.write(f"# 增强版BMK性能退化预测分析报告\n\n")
            f.write(f"生成时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
            if self.use_ensemble:
                f.write(f"使用模型: 集成学习 (前{len(self.ensemble_models)}个最佳模型)\n")
                f.write(f"集成模型: {', '.join([algo_name for algo_name, _ in self.ensemble_models])}\n")
                f.write(f"模型权重: {[f'{w:.3f}' for w in self.ensemble_weights]}\n")
            else:
                f.write(f"使用模型: {self.best_model_name}\n")
            f.write(f"\n")
            
            f.write(f"## 数据概况\n\n")
            f.write(f"- 总共可用commits: {len(self.available_commits)}\n")
            f.write(f"- 训练集: 前{TRAIN_COMMITS_COUNT}个commits\n")
            f.write(f"- 测试集: 后{TEST_COMMITS_COUNT}个commits\n")
            f.write(f"- 基线性能测试用例: {len(self.baseline_performance)}\n")
            f.write(f"- 性能阈值: {self.performance_threshold}%\n")
            f.write(f"- 综合评分: score = {self.risk_weight:.2f} * risk + {(1.0 - self.risk_weight):.2f} * (1 - normalized_cost)\n")
            f.write(f"- 运行成本: cost = 30秒 / 历史平均吞吐量 (吞吐量越高，成本越低)\n")
            f.write(f"- 缺省测试用例处理: 缺省 = 无性能退化 (表示未受影响)\n\n")
            
            f.write(f"## 特征工程\n\n")
            f.write(f"- Commit指标: 代码修改统计、复杂度、语法变化等\n")
            f.write(f"- 静态检测指标: 内存访问、调用周期等\n")
            f.write(f"- 性能历史特征: 对数变换、变化率、滚动统计等\n")
            f.write(f"- 测试用例编码: LabelEncoder处理\n\n")
            
            # 获取基准测试用例总数（用于准确率计算）
            baseline_test_count = len(self.baseline_performance)
            f.write(f"## 准确率计算说明\n\n")
            f.write(f"- 基准测试用例总数: {baseline_test_count}\n")
            f.write(f"- 准确率计算方式: 正确预测数 / {baseline_test_count} (基准测试用例总数)\n")
            f.write(f"- 这样计算更真实，避免了因commit测试用例数量不同导致的准确率虚高\n\n")
            
            # 总体统计
            total_accurate = 0
            high_risk_predictions = 0
            high_risk_accurate = 0
            total_high_risk_correct = 0
            total_missed_regression = 0
            total_recommendations = 0
            total_recommendation_hits = 0
            
            f.write(f"## 测试结果分析\n\n")
            
            for commit, data in all_recommendations.items():
                f.write(f"### Commit {commit[:8]}\n\n")
                
                # 准确率分析 - 使用基准测试用例总数作为分母
                predictions = data['all_predictions']
                accurate_count = sum(1 for p in predictions if (p['regression_risk'] > 0.5) == p['actual_regression'])
                # 修正：使用基准测试用例总数作为分母
                accuracy = accurate_count / baseline_test_count if baseline_test_count > 0 else 0
                
                # 高风险预测分析（使用0.5阈值）
                high_risk_preds = [p for p in predictions if p['regression_risk'] > 0.5]
                high_risk_acc = sum(1 for p in high_risk_preds if p['actual_regression'] == 1)
                
                # 新增：高风险预测准确数（regression_risk > 0.5 且 actual_regression == 1）
                high_risk_correct_preds = [p for p in predictions if p['regression_risk'] > 0.5 and p['actual_regression'] == 1]
                high_risk_correct_count = len(high_risk_correct_preds)
                
                # 新增：漏报数量（regression_risk < 0.5 但 actual_regression == 1）
                missed_regression_preds = [p for p in predictions if p['regression_risk'] < 0.5 and p['actual_regression'] == 1]
                missed_regression_count = len(missed_regression_preds)
                
                # 新增：推荐准确率计算
                recommendations = data['recommendations']
                recommendation_hits = sum(1 for rec in recommendations if rec['actual_regression'] == 1)
                recommendation_count = len(recommendations)
                
                f.write(f"- 该commit测试用例数: {len(predictions)}\n")
                f.write(f"- 正确预测数: {accurate_count}\n")
                f.write(f"- 预测准确率: {accuracy:.2%} (基于{baseline_test_count}个基准测试用例)\n")
                f.write(f"- 推荐数量: {data['recommended_size']}\n")
                f.write(f"- 综合评分Top1: {max([p.get('combined_score', 0) for p in predictions]):.4f}\n")
                f.write(f"- 高风险预测总数: {len(high_risk_preds)} (regression_risk>0.5)\n")
                f.write(f"- 高风险预测准确数: {high_risk_correct_count} (高风险且确实退化)\n")
                f.write(f"- 漏报数量: {missed_regression_count} (低风险预测但实际退化)\n")
                f.write(f"- 推荐准确率: {recommendation_hits}/{recommendation_count} = {recommendation_hits/recommendation_count:.2%} (推荐中存在性能退化的比例)\n")
                f.write(f"- 最高风险值: {max([p['regression_risk'] for p in predictions]):.4f}\n\n")
                
                # 前3推荐
                f.write(f"**前3推荐:**\n")
                for i, rec in enumerate(data['recommendations'][:3], 1):
                    status = "✅" if rec['actual_regression'] == 1 else "❌"
                    f.write(f"{i}. {status} {rec['test_case'][:50]}... (风险: {rec['regression_risk']:.4f}, 成本: {rec.get('runtime_cost', 0.03):.4f}, 吞吐量: {rec.get('historical_throughput', 1000):.0f}, 综合: {rec.get('combined_score', rec['regression_risk']):.4f})\n")
                f.write(f"\n")
                
                total_accurate += accurate_count
                high_risk_predictions += len(high_risk_preds)
                high_risk_accurate += high_risk_acc
                total_high_risk_correct += high_risk_correct_count
                total_missed_regression += missed_regression_count
                total_recommendations += recommendation_count
                total_recommendation_hits += recommendation_hits
            
            # 总体统计 - 使用基准测试用例总数
            total_commits = len(all_recommendations)
            overall_accuracy = total_accurate / (baseline_test_count * total_commits) if baseline_test_count > 0 and total_commits > 0 else 0
            high_risk_accuracy = high_risk_accurate / high_risk_predictions if high_risk_predictions > 0 else 0
            recommendation_accuracy = total_recommendation_hits / total_recommendations if total_recommendations > 0 else 0
            
            f.write(f"## 总体性能\n\n")
            f.write(f"- 总体预测准确率: {overall_accuracy:.2%} (基于{baseline_test_count}个基准测试用例 × {total_commits}个commits)\n")
            f.write(f"- 高风险预测准确率: {high_risk_accuracy:.2%} (高风险预测中确实退化的比例)\n")
            f.write(f"- 推荐准确率: {recommendation_accuracy:.2%} (推荐中存在性能退化的比例)\n")
            f.write(f"- 高风险预测准确数: {total_high_risk_correct} (高风险且确实退化)\n")
            f.write(f"- 漏报总数: {total_missed_regression} (低风险预测但实际退化)\n")
            f.write(f"- 处理的commit数: {total_commits}\n")
            f.write(f"- 基准测试用例数: {baseline_test_count}\n")
            f.write(f"- 总正确预测数: {total_accurate}\n")
            f.write(f"- 理论最大预测数: {baseline_test_count * total_commits}\n\n")
            
            f.write(f"## 使用建议\n\n")
            f.write(f"1. **高风险测试** (>0.7): 必须执行\n")
            f.write(f"2. **中等风险测试** (0.3-0.7): 优先执行\n")
            f.write(f"3. **低风险测试** (<0.3): 可选执行\n")
            f.write(f"4. **动态推荐数量**: 结合commit指标和静态特征自动调整\n\n")
            
            f.write(f"## 系统优势\n\n")
            f.write(f"- 综合多维特征: commit指标 + 静态检测 + 性能历史\n")
            f.write(f"- 量化风险评估: 概率值便于决策\n")
            f.write(f"- 智能成本计算: 基于吞吐量的运行成本评估\n")
            f.write(f"- 动态推荐数量: 根据代码复杂度自适应\n")
            f.write(f"- 机器学习驱动: 持续改进预测能力\n\n")

def get_last_commit_from_to_predict_file(to_predict_file):
    """从待预测列表中读取最后一个 commit（文件每行一个 hash，取最后一行）。"""
    path = Path(to_predict_file) if not isinstance(to_predict_file, Path) else to_predict_file
    if not path.exists():
        raise FileNotFoundError(
            f"To-predict commits file not found: {path}. "
            "Create cpp/scripts/data/commithash/to_predict_commits.txt with one commit hash per line, or pass: python3 models.py --use <commithash>"
        )
    lines = [ln.strip() for ln in path.read_text().splitlines() if ln.strip()]
    if not lines:
        raise ValueError(
            f"To-predict commits file is empty: {path}. Add one commit hash per line, or pass: python3 models.py --use <commithash>"
        )
    return lines[-1]


def configure_prediction_balance(enable_dynamic_threshold=None, enable_prediction_balance=None, 
                               enable_probability_calibration=None, balance_target_ratio=None):
    """配置预测平衡参数"""
    global ENABLE_DYNAMIC_THRESHOLD, ENABLE_PREDICTION_BALANCE, ENABLE_PROBABILITY_CALIBRATION, BALANCE_TARGET_RATIO
    
    if enable_dynamic_threshold is not None:
        ENABLE_DYNAMIC_THRESHOLD = enable_dynamic_threshold
    if enable_prediction_balance is not None:
        ENABLE_PREDICTION_BALANCE = enable_prediction_balance
    if enable_probability_calibration is not None:
        ENABLE_PROBABILITY_CALIBRATION = enable_probability_calibration
    if balance_target_ratio is not None:
        BALANCE_TARGET_RATIO = balance_target_ratio

def main():
    """主函数"""
    # Parse command line arguments
    parser = argparse.ArgumentParser(description='BMK test recommendation: train or predict commits without performance.')
    parser.add_argument('--build', action='store_true', help='Build and save models using all data')
    parser.add_argument('--use', action='store_true', help='Use saved models to recommend tests for a commit (no performance data). Default: last commit in to_predict_commits.txt')
    parser.add_argument('commithash', nargs='?', default=None, help='Optional: commit to predict. Must have commitmetric and no performance data. If omitted, last line of to_predict_commits.txt is used.')
    parser.add_argument('--model-file', type=str, default=None, help='Path to model file (default: from Constant.py)')
    
    args = parser.parse_args()
    
    # If no argument provided, show help and exit
    if not args.build and not args.use:
        parser.print_help()
        print("\n⚠️  Please specify either --build or --use")
        return
    
    # Handle --build mode: train and save models
    if args.build:
        configure_prediction_balance()
        predictor = FinalBMKPredictor()
        merged_data = predictor.load_and_merge_data()
        # 将所有数据作为训练数据
        train_data = merged_data.copy()
        
        # 准备特征
        non_feature_cols = ['commit_hash', 'test_case', 'regression', 
                           'events_per_sec', 'latency_avg', 'latency_95th_percentile',
                           'events_change_pct', 'latency_change_pct',
                           'time_elapsed', 'total_events', 'latency_min', 'latency_max', 
                           'latency_sum', 'events_avg', 'events_stddev', 
                           'execution_time_avg', 'execution_time_stddev',
                           'events_per_sec_log', 'latency_avg_log', 'latency_95th_log',
                           'events_change_rate', 'latency_change_rate',
                           'events_rolling_mean', 'events_rolling_std',
                           'latency_rolling_mean', 'latency_rolling_std',
                           'parent_commit']
        
        feature_cols = []
        for col in merged_data.columns:
            if col not in non_feature_cols:
                if merged_data[col].dtype in ['int64', 'float64', 'int32', 'float32']:
                    feature_cols.append(col)
        
        # Encode test cases
        predictor.label_encoder.fit(merged_data['test_case'].unique())
        merged_data['test_case_encoded'] = predictor.label_encoder.transform(merged_data['test_case'])
        feature_cols.append('test_case_encoded')
        
        predictor.feature_names = feature_cols
        predictor.test_cases = list(merged_data['test_case'].unique())
        
        X_train = merged_data[feature_cols]
        y_train = merged_data['regression']
        models = predictor.train_models(X_train, y_train)
        if not getattr(predictor, 'recommendation_by_runtime_only', False):
            val_size = int(len(X_train) * 0.2)
            X_val = X_train.iloc[-val_size:]
            y_val = y_train.iloc[-val_size:]
            model_performance = predictor.evaluate_models(X_val, y_val)
            predictor.setup_ensemble(model_performance)
        model_file = args.model_file if args.model_file else RECOMMEND_SAVED_MODEL_FILE
        predictor.save_model(model_file)
        print("\n✅ Model building completed!")
        return
    
    # Handle --use mode: load models and recommend for a commit that has commitmetric but no performance
    if args.use:
        model_file = args.model_file if args.model_file else RECOMMEND_SAVED_MODEL_FILE
        predictor = FinalBMKPredictor.load_model(model_file)
        
        commit_to_predict = args.commithash
        if commit_to_predict is None:
            commit_to_predict = get_last_commit_from_to_predict_file(TO_PREDICT_COMMITS_FILE)
            print(f"Using last commit from {TO_PREDICT_COMMITS_FILE}: {commit_to_predict}")
        else:
            print(f"Predicting specified commit: {commit_to_predict}")
        all_recommendations = predictor.predict_commit_without_performance(commit_to_predict)
        predictor.save_results_to_files(all_recommendations)
        print("Recommendation completed.")
        return
    
    # Original workflow (no --build/--use)
    configure_prediction_balance()
    predictor = FinalBMKPredictor()
    merged_data = predictor.load_and_merge_data()
    X_train, y_train, X_test, y_test, test_data = predictor.prepare_training_data(merged_data)
    models = predictor.train_models(X_train, y_train)
    model_performance = predictor.evaluate_models(X_test, y_test)
    predictor.setup_ensemble(model_performance)
    all_recommendations = predictor.predict_test_commits(test_data)
    predictor.save_results_to_files(all_recommendations)
    print("Done.")

if __name__ == "__main__":
    main()
