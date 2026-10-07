# C/C++ 线

MySQL Server 加 BMK-Kit 上的 PerfJIT。总览、模型阈值和 Java 线见仓库根目录的 [README.md](../README.md)。路径都在 `scripts/Constant.py`。

新项目用 `scripts/generic/`。同名的 `scripts/change/`、`scripts/coverage/`、`scripts/metric/` 是早期 MySQL 专用脚本。

## 模块

| 目录 | 做什么 | 入口 |
|------|--------|------|
| `generic/change` | 从 git 抽出文件和函数变更 | `findCodeChange.py` |
| `generic/metric` | 提交级静态指标和语法结构变更计数 | `extractMetric.py` |
| `generic/coverage` | 构建、起服务、跑性能测试、解析吞吐 | `run_all.py` |
| `generic/coverage/mysql` | MySQL 的构建、mysqld 起停、sysbench 输出解析 | 被上面的入口按 `PROJECT_MODULE_NAME` 加载 |
| `staticdetect` | 循环内内存访问、循环不变代码、调用环 | `run_detection.py` |
| `model` | 特征选择后训练多个分类器，并在性能测试前做退化预测 | `randomForest_with_feature_selection.py` |
| `recommend` | 风险排序和风险/耗时排序 | `models.py` |
| `llm` | DeepSeek、通义按四种提示策略推荐测试 | `llm_predict.py` |
| `evaluate` | 用真实性能数据算推荐是否打中回退，并和随机抽样比 | `evaluate_llm_predictions.py`、`evaluate_random_sampling.py` |
| `monitor` | 测试过程中的 CPU、内存和耗时 | `perfsys.py` |

## 运行顺序

```bash
# 1. 变更
python scripts/generic/change/findCodeChange.py --repo /path/to/repo
# 2. 指标 → scripts/data/commitmetric/commitmetric.csv
python scripts/generic/metric/extractMetric.py /path/to/repo
# 3. 静态检测 → scripts/data/staticmetric/staticdetectionmetric.csv
python scripts/staticdetect/run_detection.py
# 4. 性能 → scripts/data/performancemetric/performance.csv
python scripts/generic/coverage/run_all.py
# 5. 训练，再对「有指标、还没有性能数据」的提交做预测或推荐
python scripts/model/randomForest_with_feature_selection.py --build
python scripts/model/randomForest_with_feature_selection.py --use <commit>
python scripts/recommend/models.py --build
python scripts/recommend/models.py --use <commit>
```

`--use` 省略 commit 时，用 `scripts/data/commithash/to_predict_commits.txt` 的最后一行。

待预测提交必须出现在 `commitmetric.csv`，且不能已经出现在 `performance.csv`。静态检测可以缺，缺了按 0 填。训练时如果阈值一直降到 0 仍然没有正样本，推荐会改成按测试耗时排序，而不是直接失败。

## 数据合同

运行数据放在 `scripts/data/`（本仓库忽略这个目录，需要自己准备）：

- `commithash/commit.txt`：每行一个 hash。
- `commithash/to_predict_commits.txt`：待预测提交，最后一行是默认对象。
- `testlist/tests.txt`：每行一个测试名，可以带或不带 `.sh`。
- `commitmetric/commitmetric.csv`：一行一个 commit，没有 `impacted_test` 列。
- `performancemetric/performance.csv`：一行是一个 commit 上的一个测试。必有 `commit_hash`、`test_case`、`events_per_sec`。效益排序还要用 `time_elapsed`。
- `staticmetric/staticdetectionmetric.csv`：`commit_hash`、`mem_access_num`、`call_cycle_num`。

`data/`（`cpp/data/`，不是 `scripts/data/`）是 MySQL 实验留档：文件/函数到 BMK 的映射、指标表，以及 20 个提交的推荐和评估摘要。

## 接到别的项目

1. 准备上面三张表：提交指标、性能、静态检测。
2. 改 `scripts/Constant.py` 里的仓库、构建目录、测试目录和 `PROJECT_MODULE_NAME`。
3. 若要自己采性能数据，在 `generic/coverage/<项目名>/` 实现 `create_service_manager`、`create_test_runner`、`build_project`、`prepare_environment`、`get_test_params`、`get_service_config`。函数签名以 `generic/coverage/mysql/` 为准。
4. 输出解析至少给出 `events_per_sec`。然后直接跑 `recommend/models.py`。

LLM 密钥写在 `scripts/llm/llm_predict.py` 的 `provider_configs` 里，仓库中是占位符。
