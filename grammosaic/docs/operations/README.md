# 安装、开发与运行

| 维护任务 | 指南 |
|---|---|
| 从干净仓库在本机启动 | [安装依赖与构建前端](install.md)、[准备研究资料](install.md#准备研究资料)、[注册与登录](install.md#配置初始化与启动) |
| 在已有开发环境修改代码 | [隔离开发环境](commands.md#隔离开发环境)、[定向检查](commands.md#按改动选择检查)、[启动开发服务](commands.md#启动与安装) |
| 更新内部服务 | [隔离构建](operations.md#隔离构建)、[模型连接](operations.md#模型连接)、[发布与回退](operations.md#发布配置与回退) |
| 维护研究与私有文件 | [命令与适用范围](../../scripts/ops/README.md)、[初始化](operations.md#初始化与开发)、[删除与清理](operations.md#保留范围与删除)、[快照与恢复](operations.md#使用当前删除决定恢复旧快照) |

仓库根目录包含四个项目，应用目录是其下的 `grammosaic/`。首次安装使用独立的 `.venv`。已有维护环境按[仓库协作指令](../../../AGENTS.md)从根目录载入工具，再进入应用目录。程序职责见[实现参考](../implementation/architecture.md)。
