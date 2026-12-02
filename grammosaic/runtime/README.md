# 本地运行资料

## 按用途查找

| 用途 | 目录 | 内容 |
|---|---|---|
| 当前账户与研究 | `state/` | 主研究数据库；不要用检查数据覆盖 |
| 当前研究产物 | `preparations/`、`relationships/`、`code-runs/`、`analyses/` | 准备表、模型输入与结果、开放代码及图表，按研究对象绑定 |
| 安装资源 | `data/` | 应用检索索引；当前六源准备库与三类固定关联由相邻 `research-data/` 提供 |
| 文献解析环境 | `../../research-literature/.venvs/mineru/` | 文献子项目的 MinerU 4.0.7 独立环境，不放在 runtime 缓存中 |
| 保存的研究与方法实验 | `research/`、`modeling-foundation/` | 实际研究、独立研究库、科学输入、数值结果及所需资料 |
| 文献生产与评价 | `../../research-literature/runtime/production/`、`evaluations/` | 文献专属生产记录与评测由文献子项目维护；应用中的知识采用和研究记录留在本项目 |
| 数据库恢复 | `backups/`、`releases/` | 当前与上一版部署保留完整软件；更早的恢复库及来源说明集中在 `backups/deployments/` |
| 开发检查 | `development/<task>/` | 任务隔离输出；完成后清理测试缓存、构建副本、浏览器配置和重复 HTTP 响应 |
| 需保留的项目核查依据 | `development/project-records/` | 用户试用、研究对照、原验收与发布基线的本机索引。保留被引用的原证据，区别于可再生成的开发缓存。 |
| 设计素材 | `design/` | 独立设计图与生成源码 |

开发实验从应用目录运行 `bash scripts/dev/new_experiment.sh NAME`，将输出目录用于本次任务。需要长期复核的实验，在本机 development/project-records/checks 的索引中登记研究问题、输入来源、执行脚本、结果及其结论或限制，链接到实验目录的原件。一次性测试输出留在本次任务目录。正式准备从 research-data 读取当前资料，将所用对象、分类与谱系冻结到该次准备的上下文中。工作台与模型随后按准备标识读取同一份上下文。

`data/retained-foundation/`、`data/read-assets/`、`data/catalog-context/` 和 `data/area-baseline/` 保存旧式冻结索引、科学快照与采用记录。现行准备从相邻的 `research-data/` 读取。保留这些记录供旧版恢复与历史检查。旧 Area 的失效链接保留原指向以记录快照身份，复核该快照需要找回对应原件。

开发环境配置见[常用命令](../docs/operations/commands.md)，科学资源见[资产位置](../data/README.md)，服务管理见[运行说明](../docs/operations/operations.md)。
