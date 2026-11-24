# 共享应用实现

应用把领域服务装配成研究者可保存、执行和读取的操作，维护账户、研究归属、实际输入／结果身份和停止处理。这里说明当前实现；目标方案见[系统设计](../../design/system-design.md)，当前缺口见[状态](../../status.md)。

| 行为 | 说明 |
|---|---|
| 变量背包、独立探索、单条试验、方案与对象引用 | [工作台对象](workspace.md) |
| 方案资料准备、单宽表与纳入分析 | [资料准备与纳入](preparations.md) |
| 保存规格、开始、进度、停止与原结果 | [关系分析](relationships.md) |
| 助手建议、用户选择与实际运行意图 | [研究动作](research-actions.md) |
| 原引用导航与阅读位置 | [研究接续](continuity.md) |
| 派生记忆、备注与纠正 | [记忆](memory.md) |
| 当前进度事实报告与 HTML 导出 | [报告](reports.md) |
| 浏览器操作和呈现 | [前端](../frontend/README.md) |

[http.py](../../../grammosaic/app/http.py) 装配服务，[storage.py](../../../grammosaic/app/storage.py) 定义应用表，各对象的行为在相应子目录。领域算法维护科学规则；应用维护访问、保存与执行边界，前端和助手读取相同的领域结果。

HTTP 类型由应用生成到 [frontend/openapi.json](../../../frontend/openapi.json) 和共享 SDK；生成命令见[开发命令](../../operations/commands.md)。接口改变时一起更新生产者、消费者和生成类型，不保留仅为退役格式服务的分支。

一次明确开始后，系统保存方案并接续必要的准备和运行。后台分步服务不构成用户审批步骤。标题、浏览或无关资源变化不应阻断正常操作；原结果始终属于其实际输入和方法。

owned 句柄、内容身份和执行代次各有用途，不要求研究者管理。`analysis.result.data.value` 与 HTTP `OwnedResult.value` 相同；结果的 `facts.pointer` 保留相对路径，引用在封装层组合 `result_ref + '#/data/value' + pointer`。

环境、启动与恢复见[运行维护](../../operations/operations.md)。检查使用隔离存储；真实研究内容不作为文档维护的测试数据。
