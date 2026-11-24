# 当前实现参考

本目录描述当前代码支持的行为、科学方法和调用边界。它供开发时查阅，不是未来设计的约束，也不记录每轮交付。

先用[代码地图](architecture.md)定位，再按功能阅读：

| 范围 | 内容 |
|---|---|
| [数据与建模](data-modeling/README.md) | 数据源、变量、固定配对、单宽表、关系与纳入模型、预测检查和 ESS |
| [助手](assistant/README.md) | 对话、上下文、工具读取、变量发现和研究证据 |
| [文献](literature/README.md) | 目录、检索、正文读取和离线生产 |
| [应用](app/README.md) | 保存研究、准备、任务执行、共享读取与 HTTP 接合 |
| [前端](frontend/README.md) | 现行工作台、资料探索、关系结果与讨论交互 |

这些名称只用于找代码，不表示独立 session 或禁止跨模块修改。理解完整方法读[技术手册](../technical-manual/README.md)；讨论未来行为读[系统设计书](../design/system-design.md)；运行命令见[开发与运行](../operations/README.md)。
