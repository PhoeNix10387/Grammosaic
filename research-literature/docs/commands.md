# 文献维护命令

当前读取与身份契约见 [文献领域](../README.md)。
运行时只经 `LiteratureKnowledgeBase`、`ChunkReader` 和受校验来源读取；本目录用于显式离线维护。
先安装本项目并使用其Python环境，每个生产步骤使用新的输出目录，不覆盖锁定 release。
GPU 与付费模型步骤必须显式运行，下面的清单本身不授权重处理已发布语料。

普通目录维护使用上述主环境。当前机器的MinerU 4.0.7独立环境位于本项目`.venvs/mineru/`，解析任务显式使用其中的`bin/python`或`bin/mineru`；激活主环境不会使MinerU自动可用。其他机器可指定自己的可执行文件位置，worker配置以解析入口参数为准。该环境不进入Git，也不属于可清空的运行缓存。

| 工作 | 入口 | 行为 |
|---|---|---|
| WALS原生书籍导入 | `import_wals.py --cldf SOURCE --relations MAPPING --output NEW_DIRECTORY` | 完整章节直接提取，复用分块；不运行MinerU、不自动改安装库 |
| 原生书籍增量接合 | `preparation.append_assets.encode_book`、`append_book` | [单卡编码后交接完整目录](production.md#原生html书籍与增量入库)，离线核对正文行与向量，复用既有资产生成独立候选库 |
| 完整性、书目和分类投影 | `manage.py audit/classification/export` | 只读目录或导出，不加载 GPU |
| 当前知识库审计 | `verify_knowledge_base.py --output REPORT` | 只读来源、parse、chunk、vector 和 index 身份 |
| 封装候选馆藏 | `lock_knowledge_base.py --root WORKSPACE --output NEW_LIBRARY --id ID --chunks CHUNK_DIR --embeddings VECTOR_DIR` | 从独立生产目录构建、校验并选择新目录中的版本，现网保持原状 |
| 资源恢复 | `recovery.py snapshot/verify/restore` | [按发布清单核验新副本](maintenance.md#资源选择和恢复)。独立制作目录在副本中合并 WAL，不含账户和权重 |
| 元数据事务 | `metadata_batch.py` | 校验、采纳和回滚，保留字段依据与历史 |
| 在线元数据补证 | `enrich_metadata.py prepare/fetch/propose` | 只有 fetch 联网；缓存结果并保留歧义 |
| 分类准备／维护 | `classification_batch.py`、`curation.py apply/export` | 结构校验与明确事务；不自动调用 Agent |
| 冻结解析输入 | `preflight.py ROOT CLASSIFICATION POLICY NEW_OUTPUT` | 每页 native-text 筛查；不做 OCR、不写源数据 |
| 离线解析与收尾 | `batch_mineru.py`、`mineru_runner.py`、`finalize_parsing.py` | 新计划、内置执行器、显式GPU与逐文件记录 |
| 解析审计和结构候选 | `audit_mineru.py`、`derive_structure.py` | 读取已有输出，不重写来源 |
| 结构／表格后处理 | `refine_mineru.py`、`batch_refine_mineru.py` | 原生 Responses JSON Schema；新输出与调用记录 |
| 后处理停止、恢复和用量 | `watch_refinement.py`、`parse_health.py`、`recover_refinement.py`、`count_refinement_requests.py` | 内置解析状态读取和后处理派发，未知付费调用不暗中重放 |
| 全库分块 | `batch_chunking.py prepare/run/finalize` | 冻结输入、逐文档 shard、完整发布；读取在 reading 包 |
| prose 候选检查 | `audit_prose_eligibility.py --chunks CHUNK_RELEASE --output NEW_DIRECTORY` | 只读标记，不自动排除来源 |
| embedding 输入／执行 | `prepare_embeddings.py`、`run_embeddings.py` | 前者冻结行与模型身份，后者显式 CUDA 推断 |
| 检索索引生产／校验 | `build_search_index.py --library WORKSPACE --plan PLAN --embeddings EMBEDDINGS --output INDEX`、`verify_search_index.py INDEX` | `INDEX` 须为 `WORKSPACE/search/releases/` 下的新目录，构建和核验均不切换正式版本 |
| 检索核查 | `query_search_index.py QUERY [--lexical] [--literal] [--group-by passage\|chapter\|work] [--chapter-id ID] [--rerank]` | 精确地址和词法检索无需模型。`--literal` 在正文与编号例句中按原字符查找。开放混合查询按需编码，重排须另行指定 |

上表中的命令以模块名运行，例如 `python -m research_literature.commands.manage --help`。
正式版本仅由馆藏根目录的 `current.json` 选择。使用[资产生产说明](production.md)区分可写工作目录和只读馆藏。

## 常用只读与恢复命令

先按[安装与读取](../README.md#安装与读取)设置 `RESEARCH_LITERATURE_LIBRARY`。下列命令的位置参数直接指定馆藏。快照包与恢复目标各需一个新路径。

```bash
python -m research_literature.commands.manage audit "$RESEARCH_LITERATURE_LIBRARY" runtime/previews/literature-next/audit.json
python -m research_literature.commands.manage export "$RESEARCH_LITERATURE_LIBRARY" runtime/previews/literature-next/catalog.json
python -m research_literature.commands.recovery snapshot "$RESEARCH_LITERATURE_LIBRARY" /path/to/new-package
python -m research_literature.commands.recovery verify /path/to/new-package
python -m research_literature.commands.recovery restore /path/to/new-package runtime/previews/literature-restore
```

完整 source-to-index 审计会遍历所有资源，普通开发不必反复运行。
新解析输入使用[当前 policy](../research_literature/commands/parsing-policy.json)。
固定模型和本机设置见 [安装资源](../README.md)、[embedding guide](production.md)；不得静默下载或 CPU 回退。
分类规范见[分类标准](classification-standard.md)；书目内容从实际 SourceStore 或显式导出读取，不在 docs 中维护目录副本。元数据规则见[元数据说明](metadata.md)。

## 配置边界

`query_search_index` 和 `verify_knowledge_base` 优先使用 `--root`，省略时由 `default_library()` 读取 `RESEARCH_LITERATURE_LIBRARY`。查询命令的本地模型缓存可由 `--cache` 或 `RESEARCH_LITERATURE_MODEL_CACHE` 指定。两项配置都独立于工作台。源码或可编辑安装在未配置时分别查找项目内的 `library/` 和相邻的 `model-assets/huggingface/hub/`。安装 wheel 时请显式指定所用资源的位置。仅查目录、词法检索和按位置阅读无需模型缓存。

MinerU使用原生配置指定共用权重。以下从本项目目录执行，仅检查命令，不解析文献：

```bash
MINERU_MODEL_BASE_DIR="$(realpath ../model-assets/mineru)" \
MINERU_MODEL_SOURCE=local .venvs/mineru/bin/mineru --help
```

实际解析使用同样的路径设置，并按生产任务选择Torch小模型、llama.cpp与Q8_0。解析前核对该安装的模型目录、版本与运行模式。

## 批量解析与后处理接续

`batch_mineru`默认调用包内`mineru_runner`，不再要求另找外部runner。`--python`指定已安装本项目的MinerU解释器；GPU、Vulkan设备对应与CPU范围由本次任务明确给出。主环境只运行监督代码时需安装`.[parsing]`，MinerU独立环境通过`pip install --no-deps -e /path/to/research-literature`接入本包；本机已完成该安装。

新解析需显式设置`MINERU_MODEL_BASE_DIR`、`MINERU_MODEL_SOURCE=local`、`MINERU_MODEL_SMALL_BACKEND=torch`和`MINERU_MODEL_VLM_ENGINE=llama-cpp`。执行器沿用native `txt`、关闭image analysis及付费LLM后处理，保存原文件身份、逐文档结果和资源／失败记录。目录中的`STOP`用于停止，不自动重复失败的付费后处理。

`watch_refinement --parse-run <解析工作目录>`默认通过包内`parse_health`读取该目录`manifest.json`及各tier的`status.json`，默认派发包内`batch_refine_mineru`。尚未出现的状态文件表示待开始；失败和停止产生明确状态。解析已终止却缺少应有的后处理输入时返回失败，不无限等待。外部`--runner`／`--monitor`仍可显式指定，当前默认链不依赖它们。

上述入口已用模拟解析与子进程验证。实际解析需要在本机按所选模式验证软件、权重和输入 PDF。

付费后处理使用独立的`RESEARCH_LITERATURE_MODEL`、`RESEARCH_LITERATURE_API_KEY`和可选`RESEARCH_LITERATURE_BASE_URL`。需支持Responses strict schema及`reasoning.effort=none`。普通阅读与命令帮助不需要密钥，也不会启动解析或编码。客户端契约已用假响应核对，本次没有供应商实测。

锁定命令从明确指定的三个manifest及当前解析指针取资料，不再固定日期路径或文档／行数量。审计摘要和目录一致性保持核对。已存在选择指针时仍明确拒绝覆盖，新的候选库由显式安装流程选择。
