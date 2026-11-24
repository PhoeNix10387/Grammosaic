# 检查入口

按本次变化选择入口，常规定向测试在 `tests/`。这些脚本均需显式运行，不默认开展全量或真实计算。

- `docs.py`：文档链接与锚点，不扫描研究资产。
- `structure.py`：当前模块依赖及文档引用。
- `skill_wheel.py`：安装包中的技能资源。
- `assistant_snapshots.py`、`assistant_review.py`：保存助手任务的导出与审阅。
- `variable_retrieval.py`：28条固定中英文查询的关键词／混合／重排对照，会加载本地Qwen模型；显式指定release和输出，可选`--queries`取概念子集。保存排名、非穷尽目标指标、耗时及查询向量，供CPU回放；不代表Agent自主构建查询的验收。
- 应用与工作台行为使用 `tests/app/` 和前端组件的定向测试。

使用前阅读对应脚本和 `--help`。真实模型、准备或数值计算需要相应任务授权；普通文档维护不运行这些流程。保存响应和小型测试数据放在 `tests/fixtures/`。
