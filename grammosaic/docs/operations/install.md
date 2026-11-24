# 从干净副本部署工作台

以下步骤适用于新安装，使用 Python 3.12、uv、Node.js 24 和 npm。起点是包含四个项目的仓库根目录。启动后，前端和 API 共用本机 9019 端口。

## 安装依赖与构建前端

```bash
cd grammosaic
uv sync --frozen
npm --prefix frontend ci
npm --prefix frontend run build
```

下列命令均在这个应用目录中执行。

## 准备研究资料

```bash
export GRAMMOSAIC_RESEARCH_DATA_ROOT="$PWD/runtime/public-data"
.venv/bin/python -m research_data.preprocessing.prepare_public_data "$GRAMMOSAIC_RESEARCH_DATA_ROOT"
.venv/bin/python -m scripts.ops.install_data_assets
.venv/bin/python -m research_literature.commands.empty_library ../research-literature/library
```

第一次准备公开数据库需要网络和本地空间。准备程序下载固定版本、核对 SHA-256，并生成六个数据库、变量发现资料与三类跨库关联。已有原始压缩包时可传入 `--archive-cache /path/to/databases`。[数据准备说明](../../../research-data/README.md)

应用据此生成关键词索引。空文献库可接受目录与检索请求；后续可通过 `GRAMMOSAIC_LITERATURE_ROOT` 指向单独安装的文献库。语义检索另外需要编码依赖、模型权重和向量索引；正式拟合所需的 R 环境随具体方法选择。[检索环境](commands.md#启动与安装) · [统计方法与依赖](../../../research-methods/README.md)

## 配置、初始化与启动

在部署环境设置自己的 `GRAMMOSAIC_REGISTRATION_INVITE_CODE`，供新用户注册。要让研究助手回复，还需配置所选供应商的密钥。默认 PARATERA 使用 `PARATERA_API_KEY`。私密值通过环境或私密配置文件提供。[配置示例](../../.env.example)

```bash
.venv/bin/python -m scripts.ops.initialize_workspace
.venv/bin/python -m uvicorn scripts.ops.serve_workspace:create_development_app --factory --host 127.0.0.1 --port 9019
```

打开[本机工作台](http://localhost:9019/)，用邀请码注册并登录。以后在同一应用目录启动时，沿用相同的资料路径、凭据与研究库即可。此入口服务本机浏览器；使用 PM2 发布、备份或恢复已有部署，见[运行与恢复](operations.md)。
