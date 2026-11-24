# Grammosaic 工作台

语言类型学专家和研究助手在这里共同选择材料、检查样本、运行分析和讨论结果。当前目录包含应用的 Python 服务和浏览器前端。

- 了解设计思路，从[系统设计](docs/design/system-design.md)开始。
- 修改某项功能，从[职责索引](docs/implementation/project-boundaries.md)和[实现参考](docs/implementation/README.md)定位源码。
- 第一次运行请按[部署指南](docs/operations/install.md)准备环境；开发时查[隔离测试与常用命令](docs/operations/commands.md)。

## 目录地图

| 目录 | 内容 |
|---|---|
| [research-data](../research-data/README.md) | 来源预处理、测量发现资料与跨库关联 |
| `grammosaic/data` | 应用对资料、研究测量和样本的读取与适配 |
| `grammosaic/modeling` | 研究中的模型采用、方法适配、执行绑定和结果读取 |
| `grammosaic/assistant` | 研究流程、工具、技能、任务、记忆和变量发现 |
| [`../research-literature`](../research-literature/README.md) | 独立文献目录、来源读取、检索与显式生产 |
| [`../research-methods`](../research-methods/README.md) | 独立描述、加工、降维、模型设计与执行、后验、检查和比较 |
| `grammosaic/research` | 材料采用、方案执行、研究活动与操作回执 |
| `grammosaic/app` | 账户、研究决定、共享证据、报告与 HTTP 装配 |
| `grammosaic/platform` | 数据库和模型客户端等通用支持 |
| `frontend/src/features` | 按材料、具体分析和研究对象组织的界面与交互 |
| `scripts` / `tests` | 明确执行的工具入口 / 按领域组织的测试 |
| `docs` | 设计、实现参考、开发运行、研究依据及技术手册 |
| `data` / `runtime` | 本地安装资源 / 运行状态；不属于源码 |
