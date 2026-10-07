
import os
from typing import Dict
import pandas as pd
import numpy as np
import pickle
import json
import sys
import traceback
import argparse
import subprocess
from src.python.change.find_single_commit_change import get_single_commit_metric
from src.python.metric.Constant import (
    PREDICT_SINGLE_COMMIT_DIR, 
    PROJECT_ROOT_PATH,
    PREDICT_TARGET_REPOS_DIR,
)


# --- Configuration ---
PROCESSOR_MODEL_DIR = os.path.join(PROJECT_ROOT_PATH, 'final_model_and_processors')
MODEL_SUBDIR = 'models'
MODEL_THRESHOLDS = {
    'CNB': 0.85,
    'LR': 0.85,
    'DT': 0.9,
    'MLP': 0.9,
    'SVM': 0.75,
    'XGBoost': 0.8,
    'RF': 0.8,
    'LGBM': 0.75
}
DEFAULT_THRESHOLD = 0.5

# --- Load Preprocessors and Feature Columns ---
try:
    feature_cols_path = os.path.join(PROCESSOR_MODEL_DIR, 'feature_columns.json')
    with open(feature_cols_path, 'r') as f:
        FEATURE_COLS = json.load(f)
    print(f"成功加载特征列 ({len(FEATURE_COLS)}) from {feature_cols_path}")

    imputer_path = os.path.join(PROCESSOR_MODEL_DIR, 'imputer.pkl')
    with open(imputer_path, 'rb') as f:
        imputer = pickle.load(f)
    print(f"成功加载 Imputer from {imputer_path}")

    scaler_path = os.path.join(PROCESSOR_MODEL_DIR, 'scaler.pkl')
    with open(scaler_path, 'rb') as f:
        scaler = pickle.load(f)
    print(f"成功加载 Scaler from {scaler_path}")
except FileNotFoundError as e:
    print(f"错误: 无法找到必要的预处理器文件或特征列文件: {e}")
    sys.exit(1)
except Exception as e:
    print(f"错误: 加载预处理器或特征列时出错: {e}")
    sys.exit(1)

# --- Load All Final Models ---
models = {}
model_dir_full_path = os.path.join(PROCESSOR_MODEL_DIR, MODEL_SUBDIR)
print(f"\n--- 加载模型 from {model_dir_full_path} ---")
if not os.path.isdir(model_dir_full_path):
    print(f"错误: 模型目录 {model_dir_full_path} 不存在。")
    sys.exit(1)

loaded_model_names = []
for filename in os.listdir(model_dir_full_path):
    if filename.endswith('_final.pkl'):
        algorithm_name = filename.replace('_final.pkl', '')
        model_path = os.path.join(model_dir_full_path, filename)
        try:
            with open(model_path, 'rb') as f:
                models[algorithm_name] = pickle.load(f)
            print(f"成功加载模型: {algorithm_name}")
            loaded_model_names.append(algorithm_name)
        except Exception as e:
            print(f"警告: 加载模型 {filename} 时出错: {e}。该模型将不会用于推理。")

if not models:
    print("错误: 没有成功加载任何模型。无法进行推理。")
    sys.exit(1)

for model_name in loaded_model_names:
    if model_name not in MODEL_THRESHOLDS:
        print(f"警告: 模型 '{model_name}' 已加载，但在 MODEL_THRESHOLDS 中未定义阈值。将使用默认阈值 {DEFAULT_THRESHOLD}.")

print(f"\n总共加载了 {len(models)} 个模型: {list(models.keys())}")

# --- Data Preprocessing Function ---
def preprocess_data(data_df, feature_cols, imputer, scaler):
    try:
        missing_cols = [col for col in feature_cols if col not in data_df.columns]
        if missing_cols:
            print(f"错误: 输入数据缺少以下必需的特征列: {missing_cols}")
            return None
        data_features = data_df[feature_cols]
        data_imputed = imputer.transform(data_features)
        data_scaled = scaler.transform(data_imputed)
        return data_scaled
    except Exception as e:
        print(f"错误: 数据预处理失败: {e}")
        traceback.print_exc()
        return None

# --- Inference Function ---
def predict_with_majority_vote(processed_data, models, model_thresholds, default_threshold=0.5):
    if processed_data is None or processed_data.ndim != 2 or processed_data.shape[0] != 1:
        print(f"错误: 输入的 processed_data 无效或不是单行二维数组 (形状应为 (1, n_features)，实际为 {processed_data.shape if processed_data is not None else 'None'})。")
        return -1, {}, 0, 0
    individual_predictions = {}
    positive_votes = 0
    total_models = len(models)
    print("\n--- 单个模型预测 (使用特定阈值) ---")
    for name, model in models.items():
        current_threshold = model_thresholds.get(name, default_threshold)
        if name not in model_thresholds:
            print(f"  警告: 模型 '{name}' 阈值未在 MODEL_THRESHOLDS 中指定，使用默认值: {current_threshold}")
        prediction_val = 0
        prob_pos = None
        method_used = "predict"
        try:
            if hasattr(model, "predict_proba"):
                prob_pos = model.predict_proba(processed_data)[0, 1]
                method_used = "predict_proba"
            elif hasattr(model, "decision_function"):
                decision = model.decision_function(processed_data)
                if decision.ndim > 0:
                    decision_val = decision[0]
                    if decision_val > 0:
                        prob_pos = 0.5 + 0.5 * (1 / (1 + np.exp(-decision_val)))
                    else:
                        prob_pos = 0.5 * (1 / (1 + np.exp(-decision_val)))
                    prob_pos = np.clip(prob_pos, 0.0, 1.0)
                    method_used = "decision_function (normalized)"
                else:
                    method_used = "decision_function (error)"
            if prob_pos is not None:
                prediction_val = (prob_pos >= current_threshold).astype(int)
                print(f"  {name}: Score={prob_pos:.4f} ({method_used}), Threshold={current_threshold} -> Predict={prediction_val}")
            else:
                prediction_val = model.predict(processed_data)[0]
                method_used = "predict"
                print(f"  {name}: 使用 predict() -> Predict={prediction_val} (阈值 N/A)")
            individual_predictions[name] = {
                'prediction': int(prediction_val),
                'threshold_used': current_threshold if prob_pos is not None else 'N/A',
                'method': method_used,
                'score': float(prob_pos) if prob_pos is not None else 'N/A'
            }
            if prediction_val == 1:
                positive_votes += 1
        except Exception as e:
            print(f"警告: 模型 {name} 预测失败: {e}。该模型投票将记为 0。")
            traceback.print_exc()
            individual_predictions[name] = {
                'prediction': 0,
                'threshold_used': 'Error',
                'method': 'Error',
                'score': 'Error'
            }
    print(f"\n--- 多数投票 ---")
    print(f"总模型数: {total_models}")
    print(f"投正类 (1) 的模型数: {positive_votes}")
    final_prediction = 1 if positive_votes > total_models / 2 else 0
    print(f"最终预测结果 (超过一半为 1): {final_prediction}")
    return final_prediction, individual_predictions, positive_votes, total_models

# --- Helper Function to Check if Path is Git Repository ---
def is_git_repository(path):
    try:
        git_dir = os.path.join(path, '.git')
        if os.path.exists(git_dir) and os.path.isdir(git_dir):
            result = subprocess.run(
                ['git', '-C', path, 'rev-parse', '--is-inside-work-tree'],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False
            )
            if result.returncode == 0 and result.stdout.strip() == 'true':
                return True
            if 'dubious ownership' in result.stderr.lower():
                subprocess.run(
                    ['git', 'config', '--global', '--add', 'safe.directory', path],
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False
                )
                result = subprocess.run(
                    ['git', '-C', path, 'rev-parse', '--is-inside-work-tree'],
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False
                )
                return result.returncode == 0 and result.stdout.strip() == 'true'
        return False
    except Exception as e:
        print(f"检查 Git 仓库时出错: {path}, 错误: {e}")
        return False

# --- Helper Function to Get Latest Commit ID ---
def get_latest_commit_id(repo_path):
    try:
        result = subprocess.run(
            ['git', '-C', repo_path, 'rev-parse', 'HEAD'],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True
        )
        return result.stdout.strip()
    except subprocess.CalledProcessError as e:
        print(f"获取最新提交 ID 失败: {repo_path}, 错误: {e.stderr}")
        return None
    except Exception as e:
        print(f"获取最新提交 ID 时出错: {repo_path}, 错误: {e}")
        return None

# --- Predict Single Commit Function ---
def predict_single_commit(commit_id, repo_path=None):
    if repo_path:
        metric_csv_file_path, repo_path, full_commit_id = get_single_commit_metric(repo_path=repo_path, commit_id=commit_id)
    else:
        metric_csv_file_path, repo_path, full_commit_id = get_single_commit_metric(commit_id=commit_id)
    commit_id = full_commit_id
    input_csv_path = metric_csv_file_path
    if not os.path.exists(input_csv_path):
        print(f"'{input_csv_path}' 不存在，将创建一个示例文件...")
        try:
            example_data: Dict = {col: [np.random.rand()*10] for col in FEATURE_COLS}
            example_data['commit'] = ['example_commit_hash']
            example_data['parent_commit'] = ['example_parent_hash']
            example_df_for_file = pd.DataFrame(example_data)
            example_df_for_file.to_csv(input_csv_path, index=False)
            print(f"示例文件 '{input_csv_path}' 已创建。请用真实数据替换其中的值。")
        except Exception as e:
            print(f"创建示例 CSV 文件时出错: {e}")
            sys.exit(1)
    result_dict = {
        "repo_path": repo_path,
        "commit_id": commit_id,
        "metric_csv_file_path": metric_csv_file_path,
        "model_predictions": {},
        "final_prediction": None
    }
    try:
        print(f"\n--- 读取输入数据 from {input_csv_path} ---")
        input_data_df = pd.read_csv(input_csv_path)
        if input_data_df.empty:
            print("错误: 输入的 CSV 文件为空。")
            result_dict["error"] = "输入 CSV 文件为空"
            return result_dict
        single_row_df = input_data_df.iloc[[0]]
        print("输入数据 (第一行):")
        processed_data_row = preprocess_data(single_row_df, FEATURE_COLS, imputer, scaler)
        if processed_data_row is not None:
            final_prediction, individual_preds, votes_for, total_votes = predict_with_majority_vote(
                processed_data_row, models, MODEL_THRESHOLDS, default_threshold=DEFAULT_THRESHOLD
            )
            print("\n--- 推理完成 ---")
            print(f"输入数据来源: {input_csv_path} (第一行)")
            print("\n详细预测:")
            for model_name, pred_info in individual_preds.items():
                score_str = f"{pred_info['score']:.4f}" if isinstance(pred_info['score'], float) else pred_info['score']
                print(f"  模型: {model_name:<10} | 预测: {pred_info['prediction']} | 阈值: {pred_info['threshold_used']:<5} | 方法: {pred_info['method']:<25} | 分数: {score_str}")
            result_dict["model_predictions"] = individual_preds
            result_dict["final_prediction"] = int(final_prediction)
            result_dict["votes_for"] = votes_for
            result_dict["total_votes"] = total_votes
            print(f"\n投票总结: {votes_for} / {total_votes} 模型投票为正类 (1)。")
            print(f"最终预测结果 (多数投票): {final_prediction} (1: 是性能问题, 0: 不是性能问题)")
        else:
            print("推理中止，因为数据预处理失败。")
            result_dict["error"] = "数据预处理失败"
    except FileNotFoundError:
        print(f"错误: 输入 CSV 文件 '{input_csv_path}' 未找到。")
        result_dict["error"] = f"输入CSV文件'{input_csv_path}'未找到"
    except KeyError as e:
        print(f"错误: 处理输入数据时发生列缺失错误: {e}")
        result_dict["error"] = f"列缺失错误: {e}"
    except Exception as e:
        print(f"处理输入 CSV 文件或执行推理时发生意外错误: {e}")
        traceback.print_exc()
        result_dict["error"] = f"意外错误: {str(e)}"
    try:
        os.makedirs(PREDICT_SINGLE_COMMIT_DIR, exist_ok=True)
        base_name = os.path.basename(os.path.normpath(repo_path))
        json_file_path = os.path.join(PREDICT_SINGLE_COMMIT_DIR, f"{base_name}_{commit_id}_predict_commit.json")
        existing_data = []
        if os.path.exists(json_file_path):
            try:
                with open(json_file_path, 'r') as f:
                    existing_data = json.load(f)
                    if not isinstance(existing_data, list):
                        existing_data = [existing_data]
            except json.JSONDecodeError:
                existing_data = []
        existing_data.append(result_dict)
        with open(json_file_path, 'w') as f:
            json.dump(existing_data, f, indent=2)
        print(f"\n预测结果已保存到: {json_file_path}")
    except Exception as e:
        print(f"保存JSON结果时发生错误: {e}")
    print(result_dict)
    return result_dict

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description='预测单个提交是否包含性能问题')
    parser.add_argument('--commit_id', type=str, help='提交ID', default=None)
    parser.add_argument('--repo_path', type=str, help='代码仓库路径', default=None)
    args = parser.parse_args()
    default_repo_dir = PREDICT_TARGET_REPOS_DIR
    results = []
    if args.commit_id or args.repo_path:
        print(f"使用指定的参数进行预测: commit_id={args.commit_id}, repo_path={args.repo_path}")
        result = predict_single_commit(commit_id=args.commit_id or 'HEAD', repo_path=args.repo_path)
        results.append(result)
        if "error" not in result:
            print(f"\n摘要: 提交 {result['commit_id']} 预测结果为 {result['final_prediction']} "
                  f"({result['votes_for']}/{result['total_votes']} 票支持为性能问题)")
        else:
            print(f"\n摘要: 提交 {args.commit_id or 'unknown'} 预测失败: {result['error']}")
    else:
        print(f"未指定 commit_id 或 repo_path，扫描 {default_repo_dir} 下所有仓库的最新提交")
        if not os.path.exists(default_repo_dir):
            print(f"错误: 默认仓库目录 {default_repo_dir} 不存在")
            sys.exit(1)
        found_repos = False
        for folder in os.listdir(default_repo_dir):
            folder_path = os.path.join(default_repo_dir, folder)
            if os.path.isdir(folder_path) and is_git_repository(folder_path):
                found_repos = True
                print(f"\n处理仓库: {folder_path}")
                commit_id = get_latest_commit_id(folder_path)
                if commit_id:
                    print(f"最新提交 ID: {commit_id}")
                    result = predict_single_commit(commit_id=commit_id, repo_path=folder_path)
                    results.append(result)
                    if "error" not in result:
                        print(f"\n摘要: 仓库 {folder} 提交 {result['commit_id']} 预测结果为 {result['final_prediction']} "
                              f"({result['votes_for']}/{result['total_votes']} 票支持为性能问题)")
                    else:
                        print(f"\n摘要: 仓库 {folder} 提交 {commit_id} 预测失败: {result['error']}")
                else:
                    print(f"警告: 无法获取仓库 {folder_path} 的最新提交，跳过")
        if not found_repos:
            print(f"错误: 在 {default_repo_dir} 下未找到任何 Git 仓库")
            sys.exit(1)
    print("\n所有预测完成")
    print(f"总共处理了 {len(results)} 个提交")
    for result in results:
        if "error" in result:
            print(f"仓库: {result['repo_path']}, 提交: {result['commit_id']}, 错误: {result['error']}")
        else:
            print(f"仓库: {result['repo_path']}, 提交: {result['commit_id']}, 预测: {result['final_prediction']} "
                  f"({result['votes_for']}/{result['total_votes']} 票)")
    print(f"总共处理了 {len(results)} 个提交")
    for result in results:
        if "error" in result:
            print(f"仓库: {result['repo_path']}, 提交: {result['commit_id']}, 错误: {result['error']}")
        else:
            print(f"仓库: {result['repo_path']}, 提交: {result['commit_id']}, 预测: {result['final_prediction']} "
                  f"({result['votes_for']}/{result['total_votes']} 票)")