# 检查入口

按本次变化选择入口，常规定向测试在 `tests/`。这些脚本均需显式运行，不默认开展全量或真实计算。

用量检查的 `--wire` 统计应用保存的规范化请求字符。完整工具列表和增量中的新增或更新定义都计入 `tool_contract`，恢复和撤下仅计发送的名称，分别列为 `tool_restore` 和 `tool_remove`。消息重写前已经发出的请求按原调用类型计入原任务和原代次。相邻比较在任务或执行代次变化、存档不可读时中断。请求字符不能换算成 CLI 的实际输入或缓存命中量，后两项取自调用回执。缺少用量回执的调用单列。

- `docs.py`：文档链接与锚点，不扫描研究资产。
- `structure.py`：当前模块依赖及文档引用。
- `skill_wheel.py`：安装包中的技能资源。
- `performance.py <数据库路径> <研究ID> [--task 任务ID]` 以只读方式重建研究的计算和模型调用时间线。研究时间线保留各次执行代次，指定任务时查看当前代次及对应的后台接续。持续线程的用量差分仍从此前的已确认回执计算。未发送的尝试不计模型占用时间。恢复时才发现的未决请求没有可用的结束时间。输出区分模型与计算各自占用的时间以及二者的重叠。指定任务时从该任务创建算起。研究整体从最早的计算或任务创建算起，包含提问前的手动计算。登记时间无法说明用户何时看到结果。
- `assistant_snapshots.py`、`assistant_review.py`：保存助手任务的导出与审阅。
- `assistant_cost.py <数据库路径> [--user 用户名] [--researches] [--tasks]` 只读汇总任务事件、回执、token 和耗时。`--researches` 按研究列出总量，`--tasks` 按任务与执行代次列出可归属的用量。仅能确认区间总量的部分单列于 `unattributed_by_research`，已计入对应研究和全局汇总。`--codex-steps` 列出持续线程中每次调用的用量，工具发现与错误反馈按该次输入计数。`model_event_span_ms` 统计同一任务、代次和调用从开始事件到终态事件的累计间隔，含工作台调度与记录开销。客户端另行提供的耗时与排队读数分别统计。使用 `--wire` 可检查同一代次的相邻请求重复携带了哪些组件。
  - `user_questions`、`host_continuations` 分别记录研究者提问和系统接续。`host_after_error` 是上一代次已有错误记录的同任务接续，属于后者。`codex_retry_notices` 统计传输层重试通知，不能据此推算模型响应次数。
  - 区分 `model_started`、`codex_executions` 和 `model_responses`。已登记开始且没有对应终态的调用列在 `open_calls`。已确认未发送的调用列在 `not_sent`。失败后仅回显旧累计值无法证明本轮用量为零。`spans_gap` 表示读数跨过缺口，该次调用不分摊整个区间的用量。
  - 指定一个或多个 `--rollout <项目线程记录.jsonl>`，按 CLI 执行核对独立响应。加 `--codex-steps` 可查看每次执行对应的响应数、已确认用量以及压缩是否进入工作台累计量。`unconfirmed_response_counts` 是无法确认模型响应数的执行次数。`reconciled_*` 只覆盖已对上的回执，不能加在 `codex_*` 上。`receipt_audit.compaction_by_journal` 按工作台累计读数是否已包含压缩分列 `included` 和 `excluded`，两者均已纳入 `reconciled_*`。仅核对独立压缩回执可用 `--compaction-rollout`。两个选项都需指定具体文件，常规检查不读取 CLI 会话目录。
- `variable_retrieval.py`：28条固定中英文查询的关键词／混合／重排对照，会加载本地Qwen模型；显式指定release和输出，可选`--queries`取概念子集。保存排名、非穷尽目标指标、耗时及查询向量，供CPU回放；不代表Agent自主构建查询的验收。
- 应用与工作台行为使用 `tests/app/` 和前端组件的定向测试。

使用前阅读对应脚本和 `--help`。真实模型、准备或数值计算需要相应任务授权；普通文档维护不运行这些流程。保存响应和小型测试数据放在 `tests/fixtures/`。
