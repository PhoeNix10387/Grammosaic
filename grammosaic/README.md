# Grammosaic 工作台

语言类型学专家和研究助手在这里共同选择材料、检查样本、运行分析和讨论结果。当前目录包含应用的 Python 服务和浏览器前端。

内部发布和本地开发均使用服务端 Codex CLI 的 GPT-6.3 Astra（高推理强度） 持续会话。服务账户、模型授权与用量见[模型连接说明](docs/operations/operations.md#模型连接)。

- 研究助手的委托范围、证据读取与成果交付见[研究助手的任务执行与接续](docs/system-design/shared-workbench.md#请求的执行范围与等待状态)。
- 了解研究问题、设计取舍和实际实现，从[系统设计说明（五章）](docs/system-design/README.md)开始。
- 修改某项功能，从[代码地图](docs/implementation/architecture.md#按维护任务找源码)定位源码。
- 第一次运行请按[部署指南](docs/operations/install.md)准备环境；开发时查[隔离测试与常用命令](docs/operations/commands.md)。

## 应用目录

| 位置 | 维护的内容 |
|---|---|
| [grammosaic/](grammosaic/) | Python 应用。研究对象和采用在 `research/`，助手执行在 `assistant/`，`data/` 负责资料接合与样本形成。研究工作区绑定一次计算的输入和脚本，统计组件由 `research-methods` 提供。HTTP 入口在 `app/`。 |
| [frontend/](frontend/) | 浏览器工作台。前端的包声明、锁文件和本机安装的依赖均在此目录。 |
| [scripts/](scripts/) 和 [tests/](tests/) | 显式运行的开发、数据与发布命令，以及验证应用行为的测试。 |
| [docs/](docs/README.md) | 系统设计说明、实现参考和运行指南。设计理由随相应行为或算法说明。 |
| [data/](data/README.md) | 应用读取的本机科研资源。各来源的生产与科学规则由相应基础项目维护。 |
| [runtime/](runtime/README.md) | 账户、研究产物、发布、备份及开发验证。持久研究资料和可再生成的缓存按用途管理。 |

独立的数据、文献和统计库与应用并列，各自提供通用接口。四个项目的职责见[仓库首页](../README.md#四个项目的分工)。
