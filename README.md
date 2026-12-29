# Grammosaic

Grammosaic 是语言类型学专家与研究助手共用的研究工作台。一个仓库包括四个可分别开发和测试的 Python 项目。

研究助手通过服务端已登录的 Codex CLI 使用 GPT-6.3 Astra（高推理强度），沿同一研究分支接续讨论。服务账户与环境见[部署指南](grammosaic/docs/operations/install.md#配置初始化与启动)。

## 从这里开始

| 你要做什么 | 入口 |
|---|---|
| 了解专家与助手如何在同一个工作台推进研究 | [系统设计说明（五章）](grammosaic/docs/system-design/README.md) |
| 追溯科学选择、论文依据和实际验证范围 | [设计与验证索引](grammosaic/docs/plans/README.md) |
| 定位一个行为由哪部分代码实现 | [代码地图与维护入口](grammosaic/docs/implementation/architecture.md) |
| 在自己的机器上启动工作台 | [从干净副本部署](grammosaic/docs/operations/install.md) |
| 维护已有服务或恢复数据库 | [运行与恢复](grammosaic/docs/operations/operations.md) |

## 四个项目的分工

| 想改变的行为 | 从哪里开始 |
|---|---|
| 原数据库怎样处理，语言、社会、Area 和谱系怎样对应 | [research-data](research-data/README.md) |
| 共享文献库怎样整理文献、检索、读回原文 | [research-literature](research-literature/README.md) |
| 统计量、模型或检查怎样计算 | [research-methods](research-methods/README.md) |
| 某次研究采用哪些材料、专家怎样纠正、助手如何使用上述能力、结果如何呈现 | [grammosaic](grammosaic/README.md) |

## 维护边界

模型权重、公开数据原件和生成库、共享文献资源、账户和研究运行记录保存在本地。Git 管理程序、依赖锁、可重建资源的来源清单、测试和通用文档。各模块的设计、实现与开发说明见[文档导航](grammosaic/docs/README.md)。

## 开发与版本控制

四个项目共用仓库根目录的[开发协作指令](AGENTS.md)。环境配置和检查见[常用命令](grammosaic/docs/operations/commands.md)。在应用目录用 `python -m scripts.dev.test app` 运行隔离测试。其余目标和清理规则见[回归测试与临时资料](grammosaic/docs/operations/commands.md#回归测试与临时资料)。

从包含四个项目的本目录运行 Git。进入任一子项目后，`git rev-parse --show-toplevel` 仍应返回本目录；`git status --short` 可查看四个项目的未提交改动，`git diff -- research-methods/` 等路径限定用于核对单项修改。发布目录与实验工作区保存的是运行或验收材料，日常编辑、提交与推送均从开发工作树进行。
