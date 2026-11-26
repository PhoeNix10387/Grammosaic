# 工作台与助手能力接合

前端和助手通过同一研究服务操作材料、方法、图形、记录与委托；界面位置不构成操作目标或执行授权。实现与验证范围见[当前状态](../../status.md)，现行工具目录见[能力取舍](../../design/capability-simplification.md)。

## 共同对象与讨论

材料概览保留材料身份、原测量、名称、范围和状态；方案引用明确指向实际材料。窗口讨论绑定确切对象，隐式对象在附件行可见且可移除；没有可用引用时清空上下文，不从外层窗口或浏览器布局猜测。提问回复保留原 task、generation 和 question，另开讨论与回答原问题是不同动作。

保存状态、未保存编辑和发送快照分别表达。普通消息及试验草稿附件不自动保存当前表单；明确方案操作沿原保存入口提交。发送快照和选择随后不因页面切换或当前编辑变化而改写。

本轮回答交付时，下一步建议只附上能解析到确切研究对象的链接。随回答提交的活动整理如遇无效对象，正文仍按本轮要求校核和交付。指向活动自身的关系不写入活动，其他有效字段可随本轮保存。

## 当前接合

| 能力 | 共享行为与边界 |
|---|---|
| 材料发现与文献 | 检索、原定义／正文读取、材料保存和移除；检索候选不自动成为材料或已读证据 |
| 试验与直接加工 | 试验草稿可独立保存；直接材料加工、范围和降维轴取用操作原保存材料，不覆盖研究者的试验草稿 |
| 范围目录 | 按名称或分类节点读取权威选项，不靠摘要猜测完整目录 |
| PCA／MCA／FAMD | 保存一次计算，再按原轴生成材料；窗口与助手读取同一结果，不重估 |
| 联合描述与缺失 | 共同样本、missing_patterns、地区／语系和原成员沿同一领域读者；分页成员不是完整总体 |
| 方法与执行 | 共同方案、实际采用值和执行边界；开始、停止及预测重试沿现有队列，不复制业务规则 |
| 模型比较 | 原结果与同样本比较保留两侧身份、方向和资格；读取不触发新计算 |
| 开放代码与原生图 | Python／R 产物进入共同分析；图形取原 CSV，明确成员才能与领域视图联动 |
| 研究记录 | 重要发现、专业指导、推进理由和纠正共用记录读者，目录先行、正文按需 |
| 报告 | 事实稿与叙述稿保存实际来源和原图；单独报告请求可建立普通委托，无需新计算或预建模型方案 |
| 后台接续 | 准备、拟合、代码和预测检查从原作业读取状态；一项完成可先接续，停止和交付核对实际未完成工作 |

独立纳入模型目前有 HTTP 启动与助手读取，原生助手工具未提供其独立启动动作。它是特定工具覆盖边界，不限定开放代码可采用的科学方法。

## 源码入口

- 共同摘要与循环：[research/reading.py](../../../grammosaic/research/reading.py)、[runner.py](../../../grammosaic/assistant/workflows/runner.py)、[tool_feedback.py](../../../grammosaic/assistant/workflows/tool_feedback.py)。
- 窗口与附件：[ModalAssistant.tsx](../../../frontend/src/shared/ModalAssistant.tsx)、[useAssistant.ts](../../../frontend/src/features/assistant/useAssistant.ts)、[discussion_contracts.py](../../../grammosaic/app/research/discussion_contracts.py)。
- 材料与图形：[handlers/materials.py](../../../grammosaic/assistant/tools/handlers/materials.py)、[handlers/charts.py](../../../grammosaic/assistant/tools/handlers/charts.py)、[material_scope.py](../../../grammosaic/research/material_scope.py)。
- 工具注册与共享操作：[registry.py](../../../grammosaic/assistant/tools/registry.py)、[handlers/workspace.py](../../../grammosaic/assistant/tools/handlers/workspace.py)、[research/http.py](../../../grammosaic/research/http.py)。
- 报告与预测：[reports.py](../../../grammosaic/app/reports.py)、[relationships/http.py](../../../grammosaic/app/relationships/http.py)、[inclusion_http.py](../../../grammosaic/app/relationships/inclusion_http.py)。

界面操作指引按需读取 `workbench/operations`，专业指导与记录沿 `workbench/entry`。工具反馈是事实，不代替研究判断；实现接通和定向检查不等于专家体验或科学收益已经验证。
