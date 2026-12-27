# 来源对象、Glottolog 与 EDGE 的对应与谱系补充

2026-11-12 · 已实现关联资产、统一谱系参照、Python／Agent 工具／CLI 读取

## 1. 目标与边界

集中准备来源对象的分类与可用数值谱系参照，消费者可直接取用。对象保留原数据库身份，同码对象不合并。分类解析、样本资格、方言父语言参照和缺叶补枝由本项目统一预处理，不要求每项研究重复决定。

Glottolog 提供分类层级、祖先与候选范围。EDGE 提供数值树的原始拓扑、全局根与枝长。两树各司其职，不强行统一父子关系。原始文件及六源读取保持原貌，分析用补充关系独立保存。D-PLACE 各社会集分开，AUTOTYP 当前仅提供 Register／Area。

本项负责对象对应与谱系参照，语言—社会配对和 Area 赋值由各自关联资源实现，BM 参数估计由消费者负责。三类关联均已接入 Grammosaic，已有研究保持原保存绑定。

## 2. 真实资料中的身份与覆盖

### 2.1 对象身份

| 来源 | 保留的对象身份 | Glottocode 表达什么 |
|---|---|---|
| Grambank | language_id | 该来源观察对象声明关联的 Glottolog 节点 |
| WALS | WALS language_id，例如 abe | 该语言对象的外部分类引用；不替换 WALS ID |
| D-PLACE | society_collection_id 与 society_id | 社会记录声明关联的语言分类节点；社会记录仍是社会对象 |
| AUTOTYP | Register LID | Register 对象的外部分类引用；同码不同 LID 分别保留 |
| Glottolog | Glottocode | 本来源分类节点，可处于 family、language、dialect 层级 |
| EDGE | 来源版本、tree_id、Translate token，以及该树内 node_id | 叶标签前缀提供 Glottocode；token 与树内节点 ID 分开返回 |

WALS 原 languages 表中的 911 条分类节点继续由原表读取。本轮对应统计使用其 2,662 条语言对象。Grambank 的来源对象中也有 family 层记录，原表保留全部对象；默认分析对象排除已确认的四条范围记录，规则见下文。

### 2.2 直接对应数量

“Glottolog 可解析”指声明代码存在于当前固定 Glottolog 节点表。“EDGE 同码叶”指该代码与实际叶标签前缀相等。表内数量按来源对象计数，同码不同对象分别计数。

| 来源／社会集 | 原对象 | 无代码 | 有代码但当前 Glottolog 无节点 | Glottolog 可解析 | EDGE 同码叶 |
|---|---:|---:|---:|---:|---:|
| Grambank | 2,467 | 0 | 0 | 2,467 | 2,205 |
| WALS 语言对象 | 2,662 | 17 | 0 | 2,645 | 2,321 |
| AUTOTYP Register | 3,054 | 1 | 1 | 3,052 | 2,669 |
| D-PLACE Binford | 339 | 0 | 0 | 339 | 178 |
| D-PLACE Carneiro 4 | 127 | 1 | 0 | 126 | 87 |
| D-PLACE Carneiro 6 | 74 | 0 | 0 | 74 | 46 |
| D-PLACE CCMC | 410 | 0 | 0 | 410 | 318 |
| D-PLACE EA | 1,291 | 0 | 0 | 1,291 | 973 |
| D-PLACE SCCS | 186 | 0 | 0 | 186 | 142 |
| D-PLACE WNAI | 172 | 0 | 0 | 172 | 68 |
| **D-PLACE 合计（仅目录统计）** | **2,599** | **1** | **0** | **2,598** | **1,812** |

EDGE 覆盖按来源对象能否匹配实际 Translate 叶身份计数，两棵树中的同一叶不重复计数。Glottolog 自身保留全部 27,254 个节点，其中 6,636 个代码有直接 EDGE 叶，其余节点包含分类与方言等层级，缺少树叶不表示来源记录有误。

这些数字描述来源目录与树的关系，不是任何具体变量的共同样本量。多社会集的目录合计也不表示将其拼成一次研究样本。

### 2.3 同码、层级与版本差异

- WALS 有 93 组代码被多个对象共用，涉及 236 条对象。AUTOTYP 有 144 组，涉及 368 条对象。EA 社会集内有 45 组，涉及 127 条社会记录。读取对应关系不会去重这些对象。
- Grambank 的 2,467 条对象在当前 Glottolog 中对应 2,389 个 language 层对象、73 个 dialect 层对象和 5 个 family 层对象。4 条记录的来源 level 与当前 Glottolog 不同：lito1235、tamb1254、temp1235 的来源 level 是 language，当前为 dialect；nuuu1241 的来源 level 是 language，当前为 family。来源 level 和当前分类 level 应并列保存。
- WALS 可解析对象中有 2,562 条对应 language、46 条对应 dialect、37 条对应 family。WALS 语言对象身份与当前 Glottolog 节点层级是两个不同字段。
- D-PLACE 的 Language_Level_Glottocodes 是来源补充字段，55 条社会记录列出多个代码。它不适合作为唯一连接键。CCMClito1235 的来源字段为 lito1235，当前 Glottolog 的 language 祖先是 libi1244；两者分别保留。
- AUTOTYP LID 544（Kongo）声明 kong1295，但该码不在当前 Glottolog 节点表中。LID 3229（Torlak Serbian）没有 Glottocode。两条对象仍可从来源读取器查看资料、坐标和 Area，但排除于默认分析对象，不自动按名称补码。

### 2.4 EDGE 与 Glottolog 的关系

EDGE 的 6,636 个叶代码唯一，全部存在于当前 Glottolog。对应层级为 6,576 个 language、50 个 dialect、10 个 family。例如 EDGE token 4385 的代码 nuuu1241 在当前 Glottolog 中是 Ghaap-Kalahari（family）。这是代码与来源版本的实际对应，不能仅凭 level 删除该树叶，或把全部树叶称为 language 层节点。

本次比较 STATE_1 与 STATE_0 的全部 13,271 个节点：归一树名前缀后的节点顺序、父子边、名称、叶标签和枝长原文字完全相同，区别在注释。原树接口仍保存来源树名；对应预处理默认选 STATE_0，可显式指定另一棵。两个记录不作为两次后验抽样。

Glottolog 分类边与 EDGE 内部边没有一一对应。按 Glottolog 原分类根归组，EDGE 叶涉及 328 个分类根，其中 200 组有多个叶；9 组叶的 EDGE 最近共同祖先还包含组外叶。这 9 组包含 Bookkeeping，以及 Atlantic-Congo、Central Sudanic、Keram、South Bird's Head、Kunimaipan、Lepki-Murkim-Kembra、Kaure-Kosare、Afro-Asiatic。例如 Afro-Asiatic 组有 331 个叶，其 EDGE 最近共同祖先下有 332 个叶。

因此，按 Glottolog 筛选成员后，可以返回这些成员在 EDGE 中的原路径，但不能将 Glottolog 的一条分类边直接替换成 EDGE 的一条枝。`root_id` 表示来源分类根，不能仅因其 level 为 family 就自动把特殊分类根解释为一个研究语系。

## 3. 默认分析对象与社会记录规则

### 3.1 身份与排除

`reader.evidence(object_id)` 一次返回原对象 `object`、从根到该对象主码的 `lineage`、主码直接命中的 `edge_matches` 及采用的 `reference`。分类路径用 Glottocode 和父节点区分同名节点。方言继承的参照可能本身是原叶，也可能是补枝，必须同时核对 `object.match_kind`、`object.inherited_from` 和 `reference.kind`。继承不会给方言增添原叶。Python 明细默认包含被排除对象，无法定位主码时分类路径为空，无分析参照时 `reference` 为空。

对应索引保留来源 ID、所属来源及 D-PLACE 社会集。默认分析读取排除：

- 缺少主 Glottocode 的记录。
- 主 Glottocode 在当前固定 Glottolog 中无法定位的记录。
- Grambank 的 `cent2060`（Central Pacific linkage）、`east2449`（East Polynesian）、`ocea1241`（Oceanic）、`poly1242`（Polynesian）。这四条原记录为 family 层范围记录，在跨库配对前排除。

原资料不删除。对应索引可显式读取排除项及原因，但不为其生成数值谱系参照。四条具名排除不扩展为“排除所有当前 family 层节点”；例如 `nuuu1241` 的来源层级与当前分类不同，仍保留其直接 EDGE 叶对应。

同码来源对象继续分别保存，使用同一谱系参照。例如 WALS `abe` 与 `arl` 分别保存观察，共用 `nort3139` 的参照。

### 3.2 D-PLACE 的多值语言字段

`Glottocode` 为唯一主入口；`Language_Level_Glottocodes` 是来源按语言层级展开的补充列表。后者可能列出一个分类群下的多个语言，并不逐一确认社会实际使用这些语言。

社会始终是一条原社会记录，变量观察不因列表长度复制。多值字段原样保留，不作为主码缺失时的替代，也不用于给多个语言广播社会观察。列表有多个代码本身不构成排除理由。

语言—社会配对继续单独处理：现有规则将粗分类与下属语言的包含关系列为候选，不自动全部分配。本次补树不会替代配对资格判断。主码可解析、取得谱系参照与获得语言配对是不同状态。

## 4. 统一谱系参照规则

默认来源树为 `STATE_0`。按以下顺序，为每个有效原码确定参照，并在完整目录上生成。更换研究变量或缩小样本不重新计算候选和枝长。

### 4.1 直接叶

主码对应唯一实际 EDGE 叶时直接采用。来源节点当前属于 language、dialect 或 family 不改变这项精确对应；具名排除对象在此之前已过滤。保留原始叶、祖先路径、枝长和全局根。

### 4.2 方言父语言参照

方言没有直接叶时，沿 Glottolog 祖先寻找最近的 language 节点，沿用父语言已准备的参照。父语言可以是直接叶、按下节生成的补枝或无树组效应。记录方言原码及父语言，不改写原对象身份。

例如 SCCS1 的 `nama1265` 沿用父语言 `nama1264` 的 EDGE 叶。方言与父语言共享谱系效应，这一已确认做法保留。这里使用的是所属语言的数值参照，并非直接把 Glottolog 的父节点视为历史祖先。

该处理在语言层面控制依赖，忽略缺叶方言之间尚未解析的谱系分化。缺叶语言的平均补枝则保留独立末端变化，两者利用的已知分类信息不同。不会为形式一致而让方言按所属语言的完整末端长度生成姐妹枝；那会把语言内部差异近似为语言间差异。已有直接 EDGE 叶的方言仍采用原叶，资料分辨率的差异在方法说明中明确提供。

### 4.3 缺叶语言的平均路径补枝

从该码自身开始沿 Glottolog 祖先逐级上行，在第一个含有可用 EDGE 原叶的分类范围停止。只使用原始 EDGE 叶作候选，新补枝不加入候选集合，结果不依赖对象处理顺序。

设候选叶为 C，在 EDGE 中寻找它们的最近共同祖先 P。以原枝长求从 P 到每个候选的完整路径距离，再取平均：

\[
\ell_x=\frac{1}{|C|}\sum_{c\in C}d_{\mathrm{EDGE}}(P,c).
\]

为缺叶码 x 新增叶，并以长度 `ell_x` 连接 P。P 以前的 EDGE 路径仍为共享路径，P 到 x 是新末端枝。平均的是完整路径长度，不是候选最后一条枝，也不是随机效应或协方差的直接平均。

- 只有一个候选时，P 取该候选在 EDGE 中的直接父节点；新增姐妹枝与候选末端枝等长。
- 不同缺叶码分别生成新叶，即使候选集合和平均长度相同，末端效应仍分别存在。
- 相同码的多个来源对象共用同一新叶。
- 原分支、原叶和全局根不动；即使 Glottolog 范围在 EDGE 中不是单系，也以实际 EDGE 最近共同祖先为接入点。
- 原枝长为零时保留零，不添加人为 epsilon。模型后续使用其原有单位方差归一化；本数据层不拟合也不预先归一化树。

例如 Aghu Tharnggalu（`aghu1254`）在最近有叶的 Glottolog 范围内只有 Kunjen（`kunj1245`）。新增叶连接 Kunjen 的 EDGE 父节点，采用其末端枝长。它不再与 Kunjen 完全共用同一叶效应。

这是一项以分类范围定位、平均距离补枝的近似。新增叶明确标为派生补充，不冒充 EDGE 发布的原叶。共同路径给出相关性，新枝给出独立增量，不估计未知的精确分化位置。

### 4.4 无可用原叶

真实语系没有可用叶时，使用语系组参照；无叶独立语言使用独立语言效应。分组参照不具有实际枝长，与原树参照及其他组的协方差为零，同组对象共享效应。单位方差是数值尺度约定，不是观测到的进化长度。

非谱系特殊分类根不作为跨语言寻找近缘候选的依据；无直接可用参照时按原码提供独立效应。缺码／无法定位对象已排除，不再为其创建独立效应。

## 5. 数据组织与更新

`associations/language-references/` 保存说明和 prepared 关联库。实现位于 `research_data/linking/language_references.py`，不反向依赖 Grammosaic。

关联库包含：来源对象索引与排除原因、精确原叶关系、采用参照、补枝接入点／长度及候选、必要的分类索引和输入版本。完整观察、变量定义、原 INI 和 EDGE 原树继续使用六源准备库，避免重复保存。

对应生成读取六源准备库。消费者只读关联产物，来源原值和研究产物均不回写。新资产通过明确预处理产生，不在普通读取时悄悄生成。

## 6. 读取接口

Python、现有三个 Agent 工具及 CLI 已共用对应读取。关联工具使用 `database="language-references"`，具体调用与导出形式见[接口说明](agent-interface.md#对象分类与谱系参照接合)。现有六源接口不受影响。

| 方法 | 用途 |
|---|---|
| `prepare(root, output=None, tree_id="STATE_0")` | 从六源准备库生成关联资产 |
| `open_language_references(root=None, path=None)` | 只读打开关联库，可作为 context manager |
| `objects(...)` | 按来源／对象／社会集读分析对象，显式 include_excluded 可查排除项 |
| `summary()` | 原对象、可用对象、排除原因和参照方式的数量 |
| `references(...)` | 读取采用的直接叶、补枝、分组或独立参照 |
| `lineage(glottocode)` | 读取 Glottolog 从根到自身的分类路径 |
| `edge_matches(glottocode)` | 读取同码的原始 EDGE 叶关系，与采用参照区分 |
| `related_tips(glottocode)` | 按需读取最近有叶分类范围的候选 |
| `phylogeny(...)` | 指定参照的原根路径及补枝，分组／独立效应另列 |

### 建模接口如何表达平均补枝

建模消费者通过对象的 `reference_id` 找到参照叶，再从 `phylogeny(reference_ids)` 读取该叶及完整 EDGE 根路径。新增枝使用和原树一致的 `parent_id`／`node_id`／`branch_length` 表达；其 `synthetic=true` 标明这是本项目派生的枝。分组与独立语言效应另列，没有虚构枝长。

参照概览包含 `kind="grafted_leaf"`、`method="mean_candidate_path_graft"`、`candidate_scope_glottocode`、`attachment_rule`、`candidate_count`、接入节点和新增长度。`attachment_rule` 区分多候选最近共同祖先与单候选的直接父节点。概览不复制全部候选；`related_tips(code)` 按需返回每个候选原叶及到接入点的距离。

下面是距离 2、3、4 的示意，字段值不指代真实资料：

```json
{
  "reference_id": "graft:example",
  "kind": "grafted_leaf",
  "method": "mean_candidate_path_graft",
  "candidate_scope_glottocode": "example_scope",
  "attachment_rule": "candidate_mrca",
  "candidate_count": 3,
  "node_id": "graft:example",
  "parent_id": "STATE_0:example_parent",
  "branch_length": "3"
}
```

数值消费含义：沿原根到接入点的共享路径累积 BM 增量，再沿新末端枝增加独立增量。两个不同缺叶码即使拥有相同候选集和枝长，也各有新末端枝。同码对象或明确继承父语言参照的方言则共用相应参照。长度沿 EDGE 原单位提供，单位方差归一化由数值方法层执行。

读取对象不会返回整棵树或全部候选明细；需绘图／计算时再取数值树。

## 7. 实施与验收

1. **设计修订**：已确认主码入口、具名排除、方言继承、平均路径补枝及无树组效应，替换原先“每次研究再决定”和随机借叶的设计。
2. **对应与默认参照**：已实现对应库、Python 读取、默认参照和补充树，已用真实六源核对并用小树验证数值规则。
3. **消费者取用**：已将概览、方法、明细和导出接入现有三个 Agent 工具／CLI。完整补充树以 node／reference 标记记录提供，保留源节点、补枝、组效应和身份映射，复用统一分页与导出。语言—社会配对、Area 和 Grammosaic 接合也已在各自批次完成。

必要验证：原对象身份和社会集不变；排除项可显式读回；多值字段不展开；同码对象不合并；平均路径与单候选姐妹枝准确；不同缺叶码具有不同叶；Glottolog／EDGE 不一致仍使用正确的 EDGE 接入点；读取子树保留原全局根及中间节点；源库不改写。真实资料用于核对数量、Nama／Aghu／同码 WALS 示例及四条范围记录。

### 当前生成结果

关联资产位于 `associations/language-references/prepared/data.sqlite`，约 16.0 MiB。当前四来源目录共 10,782 条对象，默认分析读取为 10,758 条，排除 24 条。55 条具有多值语言列表的 D-PLACE 社会仍各占一条对象。

| 来源 | 原对象 | 默认分析对象 | 排除 |
|---|---:|---:|---:|
| D-PLACE | 2,599 | 2,598 | 1 条缺码 |
| Grambank | 2,467 | 2,463 | 4 条具名范围记录 |
| WALS | 2,662 | 2,645 | 17 条缺码 |
| AUTOTYP Register | 3,054 | 3,052 | 1 条缺码、1 条代码不可解析 |

以上对象共使用 3,936 个不同参照：3,453 个原 EDGE 叶、412 个新增补枝、18 个语系组和 53 个独立参照。同码和方言继承会共享参照，因此参照数不等于观察对象数。默认补充树含 9,510 个节点、3,865 个参照叶，另列上述无枝长组效应，保留原 `STATE_0:1` 全局根。

Aghu Tharnggalu 的补枝接到 `STATE_0:10691`，长度为 `1.53393512260592500`，候选为 Kunjen，方法为单候选姐妹枝。Nama 仍沿用 `nama1264` 的原叶。WALS abe／arl 保持两条对象并共享 `nort3139` 的原叶。新默认索引不会改写六源读取器中的原对象与观察。

本批新增 5 项针对性测试全部通过，覆盖真实目录／排除／D-PLACE 主码、Nama 父语言继承、Aghu 单候选补枝，以及小树上的非单系候选、完整路径平均、同码共享、不同码独立末端、原树不变、重复叶与无效树拒绝。新实现及测试 Ruff 检查通过，相关文档链接检查通过。另已从当前六源准备库实际生成关联资产并读回概览、参照及完整补充树。

额外完整回归通过 25 项后因共享磁盘 I/O 长时间等待而主动中止，其余未完成，未作为本批全量通过依据；此前六源基础 99 项完整回归记录保留。此次没有观察到断言失败。

第三步工具回归 60 项通过、2 项跳过；跳过项是需要指定原始快照目录的 D-PLACE／Grambank 全量核验。本批新增关联消费者检查 14 项均包含在通过数内，覆盖工具、CLI、概览、候选精度、混合参照 CSV、JSONL、组效应、路径完整与只读保护。实际消费者试读完成 Aghu／Nama 对象选择和两参照补充树导出，读回 31 个节点及 2 个参照，原根路径完整。没有重新生成六源或关联资产。

本批不准备研究样本、不拟合、不调用模型、不发布服务，也不更换已保存结果中的旧谱系参照。

## 8. 核查依据

| 来源 | 固定输入 |
|---|---|
| D-PLACE | d82fbb6e955d3b33317b80ddc49455fe8a8b1b68 |
| Grambank | 37f73da55cf8b426c82383f46a972bc59ce6cf76 |
| WALS | f97440d6edbaed0097d1bd307a5a20ea3f09e271 |
| AUTOTYP | a8f294f4810ed882ae6dbffa4e5490e3bafa041e |
| Glottolog | 8fdbc6f1347328f0bdb3333f7cf8a6fffe586ced |
| EDGE | v2.0.0，STATE_1／STATE_0 |

读取六源 `prepared/data.sqlite` 的原对象字段、Glottolog nodes 和 EDGE languages／leaves／nodes。精确叶核对以源代码等值连接；层级核对保留两份声明；原始拓扑核查使用原叶到根路径及原枝长。新增补枝独立标识，验证结果在本文件更新。

来源说明：[D-PLACE](dplace.md)、[Grambank](grambank.md)、[WALS](wals.md)、[AUTOTYP](autotyp.md)、[Glottolog](glottolog.md)、[EDGE](edge.md)。应用通过[来源关联读取](../../grammosaic/grammosaic/data/sources/connections.py)使用对象关系，另行确定[计算所用的参照与范围](../../grammosaic/grammosaic/research/code_inputs.py)。
