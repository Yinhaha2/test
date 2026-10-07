# Java 线流水线

总览见仓库根目录的 [README.md](../README.md)。

1. 方法级变更：`src/python/change/FindCodeChange.py`
2. CI 里用 JaCoCo / SonarQube 出覆盖率，再用 `src/python/coverage/commitChangeCoveredTest.py` 找出打到这次改动的测试。
3. 提交级指标：`src/python/metric/extractMetric.py`
4. 训练或推理：`src/python/model/`。单次预测用 `predict_data.py`。
5. 按风险跑推荐出的测试，再用新的性能结果更新模型。`recommend/models.py` 和 `integrated_perf_detector.py` 在仓库根目录。
