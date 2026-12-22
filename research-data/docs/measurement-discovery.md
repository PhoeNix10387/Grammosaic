# 适用于变量发现的结构化资料

2026-11-13 · 角色与适用范围已校准，三库真实资料已核对，Grammosaic 已接入当前资料。

## 目标与归属

已有的 dataset、社会／语言对象、变量定义、代码本、观察与关联都是结构化资料。本层面向从研究兴趣、概念或测量条件发现变量的需要，复用已有字段，补充正文分节及变量与文档的关系。测量继续使用来源变量身份，没有新增卡片实体或另一套测量解释。

research-data 提供名称、原定义、编码、记录对象、单位、来源主题、dataset、说明正文及其位置。Grammosaic 等消费者决定查询指令、token 分片、关键词／向量索引、召回、重排与研究内推荐。专家解释、派生测量和本次采用属于研究状态。

## 资料与保存位置

| 读取资料 | 权威来源 | 当前表示 |
|---|---|---|
| `measurements` | 现有 `variables`、D-PLACE `datasets` | 原字段的读取投影，加来源、统一身份和位置；完整单项读取包含代码本及所属 dataset |
| `codes` | 现有 `codes` | 保留全部编码、原标签、补充字段与读取顺序，加变量身份和位置 |
| `documents` | 变量说明字段、WALS `chapter_texts` | 文档身份、名称、格式、来源位置、版本与内容摘要；正文按位置读回 |
| `sections` | 文档原有标题与层级 | 标题路径、原顺序、起止字符位置、内容摘要；按节读回原文 |
| `links` | 来源变量与说明／章节关系 | 变量身份、文档身份、分节身份和关系类型 |

每个来源增加 `databases/<source>/prepared/discovery.sqlite`，仅含 `metadata`、`documents`、`sections`、`links` 四张表。现有 `data.sqlite`、manifest 和关联资产保持不变。变量、编码、正文内容不复制到补充库，也不按关联变量数量复制共享章节。

`measurement_id` 沿用 `source:variable:ID`，文档及分节身份按来源、表、记录键、字段和分节顺序生成。它们定位当前来源内容；分节序号可能随正文结构更新而变化。`source_locator` 给出原表、键及字段，WALS 额外保留已有原文件、格式及转换信息。`content_sha256` 是内容摘要，不是 Agent 编写的文字概述。

## 分节与归属

Markdown 按原标题划分，保留标题层级、标题前引言、列表、表格、链接和原换行。围栏代码中的标题符号不产生分节。无标题的说明作为完整一节。字符位置针对准备库中的可读文本，采用 Unicode 字符偏移、左闭右开；WALS 原 HTML 的位置另沿 `source_locator` 读取。分节串接能完整还原准备库正文，不按模型 token 数切块。

关系类型为：

- `direct_description`：变量自身的来源描述字段，字段内部仍按原标题区分定义、判据、例子等。
- `source_comment`：来源的 comment、source_comment 或 changes 字段。
- `shared_context`：WALS 变量关联的来源章节，是否共用与内容角色分别保存。

补充库版本2将两个维度分开：`sections.content_role` 表达 `definition`、`coding`、`explanation`、`example`、`references`、`comment`、`metadata`；`links.scope` 表达 `measurement`、`group`、`chapter`。关系保留 `direct_description`／`source_comment`，共享来源改称中性的 `shared_context`，不再将共享等同于背景。

`role_basis` 与 `scope_basis` 为可核查的 JSON 依据。Summary 标为定义，Procedure、Defining the values、Type 编码标题标为编码，Examples 标为示例；参考文献、致谢、Patron、Related Features及只有标题的分节分别标明角色。无匹配结构的正文保守标为解释，变量自身无标题的 description 保持原定义角色。角色没有排名含义，混合内容仍完整保留。

WALS 的明确 `Map <ID>:` 标题及其子标题、独立 `**Values of Map <ID>.**` 编码表标题可将分节关联限定为对应的现有变量；多个明确表标题使用 group。其他内容保留 chapter 范围，普通行内提及不产生专属关系。第58章的两份编码表因此分别归属于58A和58B，第144章按Map标题限定。分节目录和完整导出按实际 section_id 关联筛选，整章仍可完整读回；不复制正文，不改动原字符位置及身份。

## 出版关系导出

```bash
python -m research_data.preprocessing.discovery --database wals --root "$PWD"
python -m research_data.publication --root "$PWD" --output /path/to/new-relations.json
```

从 `research-data` 目录执行。仅需读取测量时无需导出。导出时逐项比对准备库和原始 `parameters.csv` 中的测量编号、名称及章号，并记录快照版本、原件摘要、分节身份、标题路径和范围依据。章节没有对应测量也予保留。导出文件不含正文或逐条观测。生成的关系由[文献生产流程](../../research-literature/docs/production.md#原生html书籍与增量入库)消费，两个项目在运行时保持独立。

带序号或强调标记的地图标题也参与归属判断。例如 98A 和 99A 的说明中，明确属于另一张地图的小节不作为当前地图的定义。`measurement` 与 `group` 标明适用的测量，`chapter` 保留章级语境。导出中 `other` 表示明确不适用于本章所列测量的部分。原文仍完整保留，研究者可以从章节入口读取。

## 来源处理及真实核对

| 来源 | 测量 | 编码 | 文档／说明字段 | 分节 | 变量—分节关系 |
|---|---:|---:|---:|---:|---:|
| D-PLACE | 3,341 | 16,158 | 6,413 | 6,413 | 6,413 |
| Grambank | 195 | 398 | 195 | 1,558 | 1,558 |
| WALS | 192 | 1,143 | 152 | 970 | 1,030 |

D-PLACE 的文档数按非空说明字段计，不代表6,413篇出版物。名称、定义、source_type、unit、category、dataset 和完整代码本来自现有库，社会集关系继续使用既有读取。EA066 的“排除纯粹政治和宗教地位”限定保留；EcoRegion 的828个类别全部可读，目录不附带整份代码本；BirdRichness 保留原定义与 Jenkins dataset 归属，不预设研究含义或加工方式。

Grambank 保留 Summary、Procedure、Examples、References 等原分节，GB059 的判据与例子可分别读回。WALS 的192个变量关联144个不同章节，全部152章均可发现和读取，包括未被当前变量引用的章节；第144章由25个变量共享，正文仅有一个读取位置。章节名称来自现有 chapters 表。

AUTOTYP 当前提供 Register／Area，Glottolog 与 EDGE 提供分类／数值树，维持各自接口，本批未将其加入测量发现目录。

## 生成与更新

在 Grammosaic 目录 source `scripts/dev/env.sh` 后，显式生成补充库：

```bash
python -m research_data.preprocessing.discovery --database dplace --root ../research-data
python -m research_data.preprocessing.discovery --database grambank --root ../research-data
python -m research_data.preprocessing.discovery --database wals --root ../research-data
```

亦可传 `--path` 指定准备库，或 `--output` 在测试目录生成补充库。读取操作不隐式建库。补充资料绑定来源准备库摘要和来源版本，来源更新后显式重建；相同来源和生成配置复用原补充库。进程内缓存未改变文件的摘要，读取期间只检查文件状态，不为每次分节读取重算全库摘要。

生成目标不能覆盖来源准备库或其他非补充文件。更新只替换补充库，原资料和原观察不受影响。模型更换无需重建本层。

## Python 与 Agent 读取

```python
from research_data.discovery import DiscoveryReader

with DiscoveryReader("grambank", root="../research-data") as reader:
    candidates = reader.measurements(query="possess")
    measurement = reader.measurement("GB059")  # 原字段及完整 codes
    sections = reader.sections(variable_id="GB059")  # 仅分节目录
    procedure = next(s for s in sections if s["heading_path"][-1:] == ["Procedure"])
    text = reader.section(procedure["section_id"])["text"]
    relations = reader.links(variable_id="GB059")
```

`documents(variable_id=None)`、`sections(variable_id=None, document_id=None)` 只返回目录。`document(document_id)`、`section(section_id)` 返回完整正文。`records(kind, ...)` 逐项导出上述五种资料，documents／sections 包含正文。`measurements` 的 query 是本地字段文本匹配，D-PLACE 支持 dataset_id；没有向量检索或研究适用性判定。

Agent 沿原有三个工具读取：

| 需求 | 调用 |
|---|---|
| 简短测量目录 | `data_catalog(kind="measurements", database=..., query=...)` |
| 某变量的正文／分节目录 | `data_catalog(kind="documents"或"sections", variable_id=...)` |
| 完整原定义及代码本 | `data_describe(kind="measurement", identifier="GB059", database="grambank")` |
| 单章／单节正文 | `data_describe(kind="document"或"section", identifier=返回的ID)` |
| 完整读取／文件导出 | `data_read(form="discovery", discovery_kind=上述五种之一, mode="full"或"export", ...)` |

目录提供下一次合法读取调用。overview 的文档／分节统计不加载正文；preview 分页，full／export 保留完整选定资料，不截断类别或段落。工具说明为英文，来源文字保持原语言。CLI 与同一套函数共用行为，参数见[Agent接口](agent-interface.md)。

## 验证与剩余范围

逐项核对三库全部变量原字段和编码，验证每份正文的所有分节完整、连续且逐字还原，检查共享章节归属和补充库生成不改写源库。测试同时覆盖只读目录不取正文、完整导出、错误筛选反馈及来源变更后的显式重建。

版本1验收时全套检查170项通过、9项可选来源检查跳过，14项发现检查全部通过。角色校准版本2全套检查171项通过、9项可选来源检查跳过，15项发现检查全部通过；修改文件的ruff静态检查通过。

每个资料包提供原字段与来源分节。消费者可以只索引基础定义，按需打开完整来源；排序与模型版本由消费者决定。[Grammosaic 检索策略](../../grammosaic/docs/implementation/variable-retrieval.md)

## 说明角色与适用范围

WALS 的 970 个分节对应 1,030 条测量关系。其中 434 条限于单个测量，6 条覆盖指定测量组，590 条属于章级说明。分节角色按下表统计，每节只计一次。关系按所指测量计数，多个测量共用的一节可能贡献多条关系。

| 来源 | definition | coding | explanation | example | references | comment | metadata |
|---|---:|---:|---:|---:|---:|---:|---:|
| D-PLACE | 2,943 | 0 | 0 | 0 | 0 | 3,470 | 0 |
| Grambank | 195 | 195 | 0 | 195 | 387 | 0 | 586 |
| WALS | 12 | 438 | 488 | 0 | 0 | 0 | 32 |

这些角色由现有字段、标题、编码表标题确定，不表示所有 example 或 references 都已从混合正文拆出。一个来源分节可同时有定义、例子和讨论。分节和字符位置保持来源顺序，不从单句推断专属归属。未知标题保留 explanation，保留来源全文供后续核查。WALS 第30、77、78章的 Defining the values 属于编码／判据；第58章两份 Values of Map 编码表分别限定58A、58B；第144章的Map标题限定对应测量，普通相邻变量提及不会改变归属。

[真实来源测试](../tests/test_discovery_real.py)从当前安装的 D-PLACE、Grambank 和 WALS 准备库读取定义，在临时目录建立补充库，逐项核对原字段、编码和分节。角色归属和接口行为分别见[分节测试](../tests/test_discovery.py)与[读取测试](../tests/test_discovery_tools.py)。
