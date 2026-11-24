# 运行维护入口

在项目根目录执行 `source scripts/dev/env.sh`，再通过 `python -m scripts.ops.inspect_state` 只读查看所选数据库的表名、账户与会话数量。该命令不返回任务状态，不创建应用或加载检索模型，也不应输出私有记录与环境变量值。

初始化研究存储使用 `python -m scripts.ops.initialize_workspace`，开发时先按[开发命令](../../docs/operations/commands.md#隔离开发环境)设置独立数据库与只读资料指针。

`python -m scripts.ops.publish_internal` 构建并发布内部9019服务，保存SQLite恢复点并重启应用，仅在明确发布请求中执行。配置、资源与恢复方式见[运行说明](../../docs/operations/operations.md)。
