# PerfJIT

在跑完整性能测试之前，判断一次提交会不会引入性能回退，并推荐最值得先跑的测试。

实验有两条线，解决的是同一件事：

- **Java 线**（仓库根目录）：面向 Java 仓库。用已有单测覆盖这次改动，抽出提交级指标，再用静态反模式和多模型投票做预测。入口是 `integrated_perf_detector.py`。
- **C/C++ 线**（`cpp/`）：在 [MySQL Server](https://github.com/mysql/mysql-server) 和 BMK-Kit 上把同一套流程做成可迁移脚本，并和 LLM 推荐、随机抽样对照。

## 流水线

1. **定位变更**。Java 侧做到方法级（`src/python/change/`），C/C++ 侧做到文件和函数（`cpp/scripts/generic/change/`）。
2. **看这次改动打到哪些已有测试**。Java 用 CI 里的 JaCoCo / SonarQube 覆盖率；MySQL 实验用 gcov，把源文件、函数映射到基准测试（`cpp/data/map/`）。
3. **抽提交级特征**。规模、扩散、熵、圈复杂度、作者经验，以及 `if` / `for` / `try` 等语法结构的增删改计数。表头在 `src/python/metric/extractMetric.py`。
4. **静态反模式**。不跑程序，直接在改动过的代码里找昂贵写法。
5. **打性能标签**。用 `events_per_sec`、延迟、耗时相对父版本的变化，决定这条提交（以及它碰到的测试）算不算回退。
6. **预测**。多个分类器各自过阈值，超过半数投正类才判为会引入性能问题。
7. **推荐测试**。一种按回退风险排序，一种用风险除以测试耗时，把贵而不增益的测试往后放。
8. **对照**。同一批提交上比较模型推荐、LLM 推荐和随机抽样。

```
commit
  ├─ 变更与覆盖率 ─→ 受影响测试
  ├─ 指标提取     ─→ commitmetric.csv
  ├─ 静态检测     ─→ staticdetectionmetric.csv
  └─ 性能测试     ─→ performance.csv
         └─ 训练 / 投票预测 ─→ 风险排序或效益排序的测试列表
```

## 预测模型

训练脚本在 `src/python/model/`（Java）和 `cpp/scripts/model/randomForest_with_feature_selection.py`（MySQL）。推理加载 `final_model_and_processors/` 里的八个模型和同一套 imputer、scaler、特征列。

| 模型 | 正类阈值 |
|------|----------|
| SVM、LightGBM | 0.75 |
| 随机森林、XGBoost | 0.80 |
| 逻辑回归、ComplementNB | 0.85 |
| 决策树、MLP | 0.90 |

阈值写在 `src/python/model/predict_data.py` 的 `MODEL_THRESHOLDS`。正类样本少，训练时用 SMOTETomek。最终标签是多数投票：超过一半模型判为 1，才输出「会引入性能问题」。

MySQL 线上的回退门槛在 `recommend/models.py` 和 `cpp/scripts/recommend/models.py` 里，默认用吞吐下降约 10% 作为退化。评估报告里还会把下降 20% 以上记为严重退化、10% 到 20% 记为轻度退化，见 `cpp/data/20commitresults/`。

## 静态检测查什么

Java（`static_check/`，tree-sitter）：

- `onebyone.py`：嵌套循环里直接或间接调用 `select` / `query` / `insert` / `update` / `delete`。
- `loop_invariant_queries_new.py`：循环内结果不变、可以外提的查询。
- `dead_store_queriesv1.py`、`rule1.py`：另外两条查询相关规则。

C/C++（`cpp/scripts/staticdetect/`，tree-sitter）：

- `loop_memory_access.py`：双重及以上循环里的分配、释放和数据库调用。默认最小嵌套深度是 2。
- `loop_invariant_code.py`：循环不变代码。
- `detect_call_cycle.py`：调用环。

`run_detection.py` 按 `commit.txt` 逐个检出、只扫变更文件，把每个提交汇总成 `mem_access_num` 和 `call_cycle_num`，写进 `staticdetectionmetric.csv`。

## 测试推荐

`recommend/models.py` 和 `cpp/scripts/recommend/models.py` 做两份名单：

- **basic**：按模型给出的回退概率排序。
- **benefit**：`risk / cost`。成本用该测试的基线耗时。风险高但很贵的测试不会永远排在前面。

推荐条数有上下限（大约 5 到 20）。训练数据要同时有提交指标、性能数据和静态检测结果；待预测的提交必须已经有指标、还没有性能数据，这样才是「测试还没跑」的场景。

LLM 对照在 `llm_detect/`（Java，看 diff 判断有没有性能问题）和 `cpp/scripts/llm/llm_predict.py`（按提交推荐 BMK）。提示策略分四种：限制 30 条、带源码、不限条数、不限条数且带源码。评估脚本是 `cpp/scripts/evaluate/`。

## 目录

| 路径 | 作用 |
|------|------|
| `src/python/change` | Java 方法级变更 |
| `src/python/coverage` | 从覆盖率报告里找出受影响测试 |
| `src/python/metric` | 提交级指标 |
| `src/python/model` | 训练、调阈值、对单个 commit 推理 |
| `src/shell` | 构建和性能测试脚本 |
| `static_check` | Java 静态规则 |
| `llm_detect` | 用模型读 diff，判断性能问题 |
| `recommend` | Java 侧测试推荐 |
| `integrated_perf_detector.py` | 一次跑模型、静态规则和 LLM |
| `final_model_and_processors` | 训好的模型、imputer、scaler、特征列 |
| `data` | Java 线用的提交列表、指标、性能和测试名单 |
| `cpp/scripts/generic` | 从 MySQL 里拆出来的变更、指标、性能采集接口 |
| `cpp/scripts/generic/coverage/mysql` | MySQL 的构建、起停和 sysbench 解析，当作接到别的项目时的参考实现 |
| `cpp/scripts/coverage`、`metric`、`change` | 早期 MySQL 专用脚本，新项目用 `generic/` |
| `cpp/data` | MySQL 实验的映射、指标和 20 个提交的结果摘要 |
| `tools/DesigniteJavaCommunity.jar` | Java 设计度量和异味，供指标提取使用 |

`cpp/scripts/data/` 是运行时中间数据（含体积很大的 `code_changes.json`），已在 `.gitignore` 里，不在本仓库中。

## 怎么跑

依赖见 `requirements.txt` 和 `pyproject.toml`（Python 3.11+，pandas、scikit-learn、imbalanced-learn、PyDriller、tree-sitter、lizard）。XGBoost 和 LightGBM 在 optional 依赖里。

Java 推理（仓库必须是 git 仓库，且能抽到 Java 变更）：

```bash
python src/python/model/predict_data.py --commit_id <commit> --repo_path <repo>
```

一次跑齐模型、嵌套循环检测、循环不变查询和 LLM：

```bash
python integrated_perf_detector.py --repo-path <repo> --commit-id <commit>
```

不连模型服务时加上 `--disable-llm`。LLM 的应用 ID、密钥和两个补全地址从环境变量读取：`HW_APP_ID`、`HW_APPKEY`、`HW_QWEN_URL`、`HW_DEEPSEEK_URL`。

MySQL 线按这个顺序产数据，再训练和推荐。路径集中在 `cpp/scripts/Constant.py`。

```bash
python cpp/scripts/generic/change/findCodeChange.py --repo <mysql-repo>
python cpp/scripts/generic/metric/extractMetric.py <mysql-repo>
python cpp/scripts/staticdetect/run_detection.py
python cpp/scripts/generic/coverage/run_all.py
python cpp/scripts/model/randomForest_with_feature_selection.py --build
python cpp/scripts/recommend/models.py --build
python cpp/scripts/recommend/models.py --use <commit>
```

`--use` 不写 commit 时，取 `to_predict_commits.txt` 最后一行。

Docker 从官方 `ubuntu:22.04` 构建，见 `Dockerfile`。镜像里还要有本机的 `srcml_1.0.0-1_ubuntu20.04.deb`，这个包没有放进仓库。Java 静态检测用的 `static_check/tree_sitter/my-languages.so` 是编译产物，被 `*.so` 忽略，需要在 Linux 上自行编译 tree-sitter 的 Java 语法。

## 数据文件

脚本认的是固定列名，不是文件名随便起。

- `commit.txt`：每行一个 40 位 hash。
- `commitmetric.csv`：一行一个 commit。必有 `commit`、`parent_commit`，以及 NS、ND、NF、Entropy、Complexity、AGE、EXP、REXP 和 `*_add` / `*_del` / `*_chg`。
- `performance.csv`：一行是某个 commit 上的一个测试。必有 `commit_hash`、`test_case`、`events_per_sec`。耗时列用于效益排序。
- `staticdetectionmetric.csv`：`commit_hash`、`mem_access_num`、`call_cycle_num`。
- `tests.txt`：每行一个测试名。

20 个提交上的推荐和评估摘要在 `cpp/data/20commitresults/`（xlsx 和各策略的 accuracy markdown）。逐条 LLM 原文也留在对应策略目录里，图已经删掉。

## 接到别的 C/C++ 项目

`cpp/scripts/generic/` 不写死 MySQL。性能采集要在 `generic/coverage/` 下加一个项目目录，并在 `Constant.py` 里把 `PROJECT_MODULE_NAME` 指过去。对照 `mysql/` 实现这几个函数：`create_service_manager`、`create_test_runner`、`build_project`、`prepare_environment`、`get_test_params`、`get_service_config`。测试输出只要解析出 `events_per_sec`，后面的模型和推荐可以复用。

## 这个副本里拿掉的东西

组会 PPT、结果图、`ubuntu.tar`、空的 Boost 压缩包、以及和源码重复的 `metric.zip` / `monitor.zip`。内网模型密钥已改成环境变量。
