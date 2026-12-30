# Grammosaic 运行目录

正式工作台、发布软件与开发验收使用独立的目录。工作台的研究列表来自所选运行根目录的 `state/accounts.sqlite3`。查找在线版本时核对实际进程和 `current-release` 指向，目录时间不能说明发布状态。

| 用途 | 位置 | 维护边界 |
|---|---|---|
| 账户与研究 | `state/` | 账号、登录会话、研究对象、任务与成果登记。研究清空后仍须保留账号。 |
| 研究文件 | `uploads/`、`code-runs/`、`codex-surrogate/` | 原件、脚本运行与助手工作目录。按本库的研究登记处理。 |
| CLI 环境 | `cli-state/{development,test,production}/` | 各环境独立登录，研究线程保存在环境内的 `researches/<研究标识>/`。授权文件与研究记录分开管理。 |
| 删除记录 | `privacy/` | 与当前数据库属于同一安装，供清理重试和恢复核对使用。 |
| 变量检索 | 默认 `data/foundation-search/` | 以发布配置中的索引路径和该路径下的版本指针为准。六个来源数据库及其关联资产由 `research-data` 管理。 |
| 正式服务 | `releases/`、`current-release`、`internal-service.json`、`services/`、`web-assets/` | 发布包、服务指针、进程参数和浏览器资源。已打开的页面仍可能请求 `web-assets/` 下较早发布的文件。与发布包使用硬链接的文件共享磁盘空间。 |
| 恢复资料 | `backups/` 及发布目录中的数据库快照 | 可能含研究资料。适用范围和恢复检查见[运行说明](../docs/operations/operations.md)。 |
| 开发与验收 | `development/<任务>/` | 使用独立数据库。用 `bash scripts/dev/new_experiment.sh NAME` 创建。按需在 `development/project-records/README.md` 登记可复核的结果。 |

目录按需生成。离线验收使用 `--verification-root` 指定尚不存在的目录，避免读取正式研究。独立构建通过后，按[发布步骤](../docs/operations/operations.md)上线。当前资料入口见[数据说明](../data/README.md)。[文献库](../../research-literature/README.md)可独立安装。查找实际使用的资料时，先按 `current-release/deployment.json` [核对资料和检索](../docs/operations/operations.md#核对资料和检索)。处置旧目录前还要查阅研究引用、恢复点和其他保留版本的配置。

## 开发任务的留存

在应用目录执行 `task_dir=$(bash scripts/dev/new_experiment.sh my-task) || exit 1`。每次返回一个新的私有任务目录。把可再生的临时库、安装副本和产物写到已有的 `$task_dir/scratch/`。示例见[隔离开发环境](../docs/operations/commands.md#隔离开发环境)。成组测试仍由 `python -m scripts.dev.test` 管理自己的临时目录，普通测试无需另写报告。

需要复核时使用[实验运行与核查命令](../docs/operations/commands.md#保存实验和独立复核)。在 `experiments/<实验名>/` 记录问题、获准保留的输入或可用出处、代码版本与本地改动、命令、实际回执、用量、结果和局限。复核脚本按保存的文件名、内容校验值或固定的授权出处取数。隔离库、构建产物和复核副本位于 `scratch/experiments/<实验名>/`。保留失败与反例，按需更新本机的 `development/project-records/README.md`。研究内容、截图与日志只向获授权者开放，执行删除和撤回决定。

成功、失败或中断后，先从不含 `scratch/` 的副本确认能核实结论。清理前核对使用者、活动进程、引用、硬链接和未提交改动。仍在使用、归属未明、含唯一依据或需核实权限的条目单独待查。旧目录按同样条件逐项检查，不能凭目录名或索引缺项处置。
