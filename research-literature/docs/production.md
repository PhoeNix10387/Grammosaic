# 文献资产生产

本页说明现行离线工具及输入／输出含义。实际维护使用新目的目录和任务适用的授权；产品读取不自动生产资产。文件、manifest 与当前选择沿[知识库读取](reading.md)解析，模型安装见`model-assets/`，执行入口见[维护命令](commands.md)。

## 解析输入与文字完整性

[parsing-policy.json](../research_literature/commands/parsing-policy.json) 是显式维护配置。这里的解析、分块与编码工作目录为可写的独立生产目录。生产目录中的 `parsed/current.json` 只选择该次处理输入，正式馆藏没有此指针。`preflight.py ROOT CLASSIFICATION POLICY NEW_OUTPUT` 读取本次分类导出与 policy，核对分类和目录一致，再检查所选物理文件及原 hash、原生文字与页面，冻结新输入。分类导出通过[维护入口](maintenance.md)取得，不能将旧机器清单视作当前目录。

只有被明确选择的 active 文件进入计划。同一确认作品组选择一个文件，其他版次 suppressed；补充材料和独立发表不因标题相似合并。缺 metadata、U 等级、新登记或文档长本身不阻止适宜的原生文本解析。native/OCR 缺陷保留 hold；分类不确定与文件资格分开。

当前安装选用 MinerU 4.0.7 advanced、native `txt`、image analysis off，Torch 小模型与 llama.cpp Q8_0；所有 1436 个 eligible active PDF 已有 advanced raw，186 个 P1 优先使用审阅后的 heading/table 输出，其余 1250 个优先 raw。实际完成以所选 manifest 为准，policy／catalogue 中的处理意图不替代执行状态。

`batch_mineru.py`通过内置`mineru_runner`显式执行队列，`watch_refinement`从包内`parse_health`读取解析状态并派发后处理，启动方式见[维护命令](commands.md#批量解析与后处理接续)。`finalize_parsing.py` 在隔离 staging 中发布指定集合。[ParseAssets](../research_literature/preparation/parse_assets.py) 解析 `parsed/current.json` 和所选 manifest，提供 get/read/verify；raw/refined 是同一物理 PDF 的不同表示。构造与读取核对 manifest／JSON hash，显式 verify 还检查原 PDF 与保留文件。执行输入中的绝对路径是来源记录，当前读取按 manifest 相对路径解析。

保留 IPA、组合符、声调、非拉丁文字和数学符号的原 code points 与位置；不能把陌生脚本当损坏。显示 glyph 与 Unicode 不一致时，要区分顺序、字体映射和图像文字；只有确定的 font-scoped 映射才支持有原文及依据的独立修复表示。装字体不修复源 Unicode，不能用全库替换表或模型猜字。

native 映射不可恢复时，页面识别仍属 OCR／视觉处理，不因 PDF 是数字版而进入原生文本队列。关键例子、对比、符号和公式需按研究用途核对物理页面。advanced 或 OCR 都不保证逐字准确；当前没有自动 glyph fidelity 验收器。

## 保存结果的后处理与结构候选

`refine_mineru.py SAVED_RESULT_DIR NEW_OUTPUT_DIR` 通过 `ResponsesRefinementClient` 处理完整保存结果，不重新解析 PDF。输入需要完整 `document.json`、`input.json` 与引用图像，或通过 refinement 身份核对；缺页拒绝。新请求使用独立配置的 Responses 原生 strict schema，reasoning effort none，并保存响应、错误与用量。

heading 输出按原 candidate ID 核对 role/level/evidence，section level 为 2–6、document title 为 1，非标题／不确定为 null；table 输出需精确对应期望数量的 binary flags。无效输出停止，不用格式再生或 JSON mode 兜底。只允许 title level 与 table cell_merge 改动，正文、页和位置保持检查；`heading-review.json` 单独保留判断，当前 chunks 使用确认的 section 边界。

新目的目录通过 `.partial` 核对后发布，失败保持显式 partial。`batch_refine_mineru.py MANIFEST NEW_RUN NEW_OUTPUT` 冻结来源与 reused/not-applicable；只有核对不存在 native candidates 时才可无请求完成。run 的 `STOP` 阻止下一文档，已发请求完成。`recover_refinement.py FAILED_BATCH NEW_RUN NEW_OUTPUT` 只复用完全匹配的有效 prompt/schema 响应；缺少响应可能发新付费请求，不能当作纯离线重放。现存资产使用各自真实 prompt 版本。

`derive_structure.py` 另产 `section-candidates-v1` sidecar，消费同一 PDF outline 与 MinerU JSON，保留 PDF／representation hash 和原 block anchors。outline 与实际 title 同页匹配、明确编号父前缀、未知 heading 和 footnote 分别保留；匹配不是专家验证。该 sidecar 不作为当前知识库目录或选中 v4 分块的隐式输入。缺父级、编号重置、罗马章号及未编号深度等不能凭 flat heading level 推填。

## 分块、向量和索引

`batch_chunking.py prepare/run/finalize` 冻结输入、逐文档生成 SQLite shard 并发布 manifest。prose、source unit、overlap 和 context 契约见[读取](reading.md)。源角色修正需要新的来源绑定，不在索引中悄悄增删 object text。

固定编码与重排定义见 [profile.py](../research_literature/search/profile.py)：Qwen3-Embedding-4B，2560 维，BF16 CUDA／SDPA、left padding、last nonpadding token pooling、float32 L2 normalization；document 使用无前缀 semantic_text，query 使用原 profile instruction 的 `Instruct: …\nQuery: …`。Qwen3-Reranker-4B 使用其 yes/no logits。token 上限 32768，不截断、不下载权重、不回退 CPU；精确 model revision 以该代码为准。

`prepare_embeddings.py` 只读冻结 catalogue/chunks，核对 selected/search-allowed 集合、PDF／shard hash、三个检索字段同值及空 context text，并以固定本地 tokenizer 检查真实长度。它不执行模型 forward。输出 plan/profile/weight hashes 和 rows.sqlite；过长、空值或变化输入阻止执行。

`run_embeddings.py prepare` 冻结 assignments；workers 核对输入并按文档原子写 vectors.npy、rows.jsonl、record.json。续跑只跳过完整验证的文档，单行显存失败不改变文字或硬件；STOP 阻止下一文档。verify 核对 N×2560、float32、finite／unit norm、原行覆盖与所有 hash，sample 是另一次显式 GPU 重编码。

`build_search_index.py` 校验已完成向量与 prose 行后，在新 release 中原子发布同一行集的 NumPy 精确矩阵和 FTS5 SQLite，已有目标或 `.building` 拒绝覆盖。`verify_search_index.py` 核对输出、文本、行身份和向量；知识库选择是之后的独立动作。完整性校验不证明 prose 分类、检索质量或科学解释正确。

PDF 生产目录中保留可写目录库、原件及解析任务的选择。将已完成的分块目录和向量目录交给封装器，构造逐篇阅读、逐篇向量、结构字段、整库索引及版本清单。封装过程核对各篇来源及内容身份，在独立目标路径生成可移动的根目录。

```bash
python -m research_literature.commands.lock_knowledge_base \
  --root "$WORKSPACE" --chunks "$CHUNK_DIR" --embeddings "$VECTOR_DIR" \
  --output "$NEW_LIBRARY" --id "$RELEASE_ID"
```

## 原生HTML书籍与增量入库

WALS 的 CLDF 快照和原始章节由 `research-data` 保存。将 `RESEARCH_DATA_ROOT` 指向含原件和测量发现索引的公开资料安装，从中导出[出版关系](../../research-data/docs/measurement-discovery.md#出版关系导出)。`CLDF` 指向与该索引同一版本的 `upstream/cldf`，`RELATIONS` 为新文件，`IMPORT_DIR` 为新的独立工作目录。安装数据包和文献包的 `documents` 依赖后即可执行。

```bash
python -m research_data.publication --root "$RESEARCH_DATA_ROOT" --output "$RELATIONS"
python -m research_literature.commands.import_wals \
  --cldf "$CLDF" --relations "$RELATIONS" --output "$IMPORT_DIR"
```

导出只含测量、章节、分节、适用范围、版本及输入摘要。导入核对 152 份章节、地图编号、编码和观测表的来源，生成可独立阅读的 HTML 整书、阅读表示、分块与导入记录。章节保留贡献者、标题、出版网址和原锚点，表格及例句取自原生结构。无需解析 PDF 或调用语言模型，原始 CLDF 文件不复制到正式馆藏。

导入记录 `import.json` 的 `broken_fragments` 列出在原章节中找不到目标 `id` 或 `name` 的本地链接，包括章号和原片段。计数按出现次数统计。原文照录，断链另行复核，不能借相近名称推断测量归属。

增量入库分两步。先在已授权的单卡编码环境中调用 `encode_book`，再将完整的编码目录交给 `append_book`。两步可以在不同机器上运行。`imported` 指向上一步的导入目录，`embeddings` 和 `output` 各用一个新目录，`root` 指向已有馆藏。

```python
from pathlib import Path
from research_literature.preparation.append_assets import append_book, encode_book
from research_literature.search.qwen import QwenEncoder

encode_book(imported, embeddings, QwenEncoder(Path(model_cache)))
append_book(root, imported, embeddings, output, release_id)
```

`encode_book` 核对原件和分片，按 SQLite `ORDER BY id` 的顺序逐批编码可检索正文。它沿用批生产的 `rows.jsonl`、`vectors.npy`、`record.json` 和 `manifest.json`。行号在本次单书编码中从 0 开始，行映射记录块 ID 和实际输入文字的 SHA-256。编码计划摘要绑定检索配置及源分片信息。

`append_book` 无需模型。它先核对编码计划、记录及向量摘要，再把每个编码行与实际入库的正文块逐一比对。若向量被换序、行号不连续或文字与分片不符，程序会拒绝生成候选库。单独的矩阵没有来源和行映射，不能用于增量入库。若只保留了旧矩阵，请从对应导入目录重新编码。完整性核验能发现编码后数据与记录的差异，无法独立证明模型对每段文字的输出正确。

候选库复用既有文档的阅读、编码资产，建立本版索引和双向关系并全量核验。重复导入同一书籍会被拒绝。安装和切换仍由维护者另行执行。

正式运行时仅需文献库即可阅读、检索和引用。名称相似、正文中偶然提及的变量或另一版数据都不能替代显式绑定。工作台按测量绑定的来源版本决定能否附加原文入口。
