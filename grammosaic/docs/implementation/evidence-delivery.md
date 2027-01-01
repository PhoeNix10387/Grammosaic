# 核对模型收到的工具节选

在本机用已授权的工作台实例调用 [TaskStore.evidence_delivery](../../grammosaic/assistant/tasks/store.py)。只查指定研究的一条任务，按原请求事件排序。无需启动模型，也不重新执行工具。

```python
store = runtime.store
for event in store.evidence_delivery(owner, research_id, task_id):
    if event["status"] == "delivered":
        for location in event["ranges"]:
            print(event["generation"], event["event_id"], event["source_ref"], location)
```

- `event_id` 可交给 `store.model_request(owner, research_id, task_id, event_id)` 核对原始输入。`outcome_event_id` 指向同一任务、代次和 `call_id` 的完成或失败回执。原生工具反馈另有 `callback_id`。同一段文字在压缩后再次发出时保留两次记录。
- [记录与还原逻辑](../../grammosaic/assistant/tasks/evidence_delivery.py)只在现有压缩档案里补入本次回执所用的短名与永久地址对应表 `receipt_refs`。该表不发送给模型。原生回调在传输成功后另记回调 ID。原件、摘录和图片均不另存副本。旧请求缺少短名对应表时不会按当前线程猜测，撤回或缺失的档案也不会从其他分支重建。空结果不能证明从未阅读。
- `result_ref` 定位这次工具回执，`source_ref` 沿透明重读定位原件或其中的字段。继承的原件只用于解释这次重读，父任务内的发送记录不会并入子任务。
- `delivered` 表示模型有机会读取**这次投影**。`not_sent` 表示有证据表明未发送，`rejected` 是提供方拒绝，`unknown` 表示缺少确认或发生了未能判明结果的中断。图像另需完成回执中的 `codex_image_refs` 确认。仅申请查看、列出授权范围或生成预览不能证明像素已送达。原生回调还需匹配 [CLI 的发送记录](../../grammosaic/platform/codex_session.py)。
- **只使用已确认送达条目的 `ranges` 统计可见范围。** 空范围表示没有核实到原始内容，常见于目录、统计摘要、仅有链接或暂未支持的投影。表格按零起算的数据行和列定位，排除表头，行序保留请求顺序。缺省或延后读取的单元格不计入。项目按版本、相对路径、文件摘要和 Unicode 字符半开区间定位。文本的字符区间相对于其原字段，另保留可用的物理页或行定位。运行日志保留原行号或字节游标。图页按原件版本、从 1 起的物理页和归一化选框定位，图表按标记 ID 定位。
- 范围涵盖本批的项目、上传材料、计算表格、日志、图页、图表标记及原文读取。只核对主机明确封装的工具回执，用户消息、历史回答和单元格中的相似 JSON 都不构成工具送达。当前不推断模型是否理解内容，也不据此判断结论依据。
- 已生成的成果查原任务或运行记录，能否访问需另查当时的权限。研究者打开页面、本人核读和正式采用分别以各自操作为准。没有操作记录时保留未知。例如知识条目的[核读位置](../../grammosaic/research/knowledge/review.py)按具体版本另记，打开页面、发送给模型或将材料附在讨论里均不增加核读范围。

[隔离测试](../../tests/assistant/test_evidence_delivery.py)使用固定的 100 行计算产物和受控模型，核对首次 3 行与压缩后另读 2 行，并覆盖分支隔离、论文物理页、中文路径、选区与回调中断。
