# 检索与解析的模型资源

Grammosaic 和 research-literature 可共用 Hugging Face 缓存。默认目录为四项目共同根下的 `model-assets/huggingface/hub/`。应用通过 `GRAMMOSAIC_MODELS_ROOT` 选择模型缓存，文献工具通过 `RESEARCH_LITERATURE_MODEL_CACHE` 或命令参数选择。变量向量绑定实际编码输入与模型配置；文献向量和段落索引由对应馆藏管理。[变量检索配置](../../docs/implementation/variable-retrieval.md) · [文献检索配置](../../../research-literature/research_literature/search/profile.py)

MinerU 仅用于文献基础的离线生产。模型目录与解析程序的 Python 环境分别配置；研究者上传的 PDF 使用工作台自己的文本读取流程。权重和已有安装的资源清单由各安装环境保存。新安装可从公开数据的关键词索引与空文献库启动。[部署步骤](../../docs/operations/install.md) · [离线解析命令](../../../research-literature/docs/commands.md) · [研究内文件接口](../../docs/implementation/app/research-files.md)
