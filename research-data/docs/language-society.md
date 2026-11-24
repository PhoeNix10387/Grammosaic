# 语言—社会配对

2026-11-13 · 独立核心、真实关联资产、Python 与 Agent／CLI 读取均已完成。Grammosaic 已接入新关联。

## 1. 配对单位与 dataset 的关系

配对以原社会记录为单位，为指定语言来源中的每个社会选择一个语言对象。同一语言可以对应多个社会；社会集用于组织目录和查询，dataset 决定哪些变量在这些社会上有观察。

同一社会记录的对应可供多个测量 dataset 复用。Jenkins 的 BirdRichness 在 EA、SCCS、Binford、WNAI 社会上有观察；它直接复用这些社会的配对，无需建立生态 dataset 专用对应。研究 EA066 与 BirdRichness 时，按社会记录连接两项观察，共同记录自然位于 EA 中。配对本身不读取变量值，也不生成共同样本或模型权重。

社会集之间可以重叠。当前全部 186 条 SCCS 社会可通过 `xd_id` 找到 EA 对应。例如 Nama 的 EA `Aa3` 与 SCCS `SCCS1` 同为 `xd3`，坐标分别是 (-26, 18)、(-27.5, 17)，主要观察年份分别是 1840、1860。两条来源记录分别保存，消费者可读取原社会定义和 `xd_id` 理解关系。配对不自动合并它们。

每个社会独立选择语言，没有语言被占用的机制。增加其他社会集、选择其他变量或缩小研究范围，不会改变同一社会的基础配对。所选语言缺少本次变量值时，消费者处理缺失，不自动换配另一语言。

## 2. 输入与对象身份

仅依赖已准备的 D-PLACE、语言来源及 Glottolog：

- 语言来源为 Grambank 或 WALS；D-PLACE 使用全部七个社会集。
- 使用社会主 `Glottocode`；补充 `Language_Level_Glottocodes` 原样保留，不展开社会或推测缺失主码。
- 主码缺失或在固定 Glottolog 中无法定位时，保留原对象及未配原因。
- Grambank 四条范围记录 `cent2060`、`east2449`、`ocea1241`、`poly1242` 不参与候选选择，原记录可读。
- WALS 的 911 个分类背景节点不进入语言总体。真实语言条目中主码解析为 family 的记录仍保留等级并允许同码对应。
- 同码、同名、同地点均不合并原对象。语言 ID 为 `grambank:<原ID>` 或 `wals:<原ID>`；社会 ID 为 `dplace:<社会集ID>:<原ID>`。

Glottolog 判定分类关系；EDGE 提供建模用数值树、Area 提供地理属性，它们均不参与此配对。距离使用两侧来源发布坐标，不从其他对象或分类中心补点。

## 3. 候选与选择规则

| 两侧关系 | 默认处理 |
|---|---|
| 主 Glottocode 相同 | 第一优先级合格候选 |
| 语言侧为 language，社会主码是其 dialect | 第二优先级合格候选 |
| 语言侧为 dialect，社会主码为整个 language | 保留关系，不自动采用 |
| 不同 dialect 共享父语言，或非同码的宽分类关系 | 保留关系，不自动采用 |

先选最优关系等级。该等级只有一个候选时直接采用，坐标缺失不阻止唯一对应。有多个候选时取双方发布地点的大圆距离最小者；任何最优等级候选缺少可用坐标，则返回 `coordinate_unresolved`，供消费者检查。

球半径为 6,371.0088 km，没有最大距离门槛。距离在 `1e-9 km` 容差内相同视为并列，以保存种子、语言来源和带命名空间的社会身份独立抽选。当前资产种子为 0，抽签身份规则保存为 `namespaced-society-independent-sha256-v1`。新对象身份与旧内容哈希不同，其他种子下不承诺重复旧抽签赢家；本次真实核对中唯一旧并列仍选择 Shona 的 `shn`。

不额外引入年份窗口、Area 一致性或变量覆盖门槛。来源定义和距离完整开放，具体研究决定是否采用这些对应。

## 4. 真实资产与覆盖

资产：`associations/language-society/prepared/data.sqlite`。共 14 个 profile、7,728 个独立存储的来源对象、4,662 条候选边及 5,198 条逐社会决定。对象保存一次，边和选择以 ID 引用，完整对象按需读取。

| 社会集 | 原社会数 | Grambank 获配社会／不同语言 | WALS 获配社会／不同语言 |
|---|---:|---:|---:|
| EA | 1,291 | 802／679 | 934／798 |
| SCCS | 186 | 180／180 | 154／154 |
| WNAI | 172 | 108／61 | 156／106 |
| Carneiro4 | 127 | 89／89 | 89／89 |
| Carneiro6 | 74 | 52／52 | 54／54 |
| Binford | 339 | 214／153 | 259／205 |
| CCMC | 410 | 240／229 | 295／284 |

Grambank 原目录 2,467 个对象，参与配对 2,463 个；WALS 原语言目录 2,662 个，参与配对 2,645 个，其余 17 个缺主码。上表不要求具体 Y/X 有有效观察，也不能将不同社会集的语言数直接相加作为去重后的样本数。

例如 SCCS Nama `SCCS1` 的主码为 `nama1265`，配到 Grambank Nama (Namibia) `nama1264`。Glottolog 将前者放在后者的语言范围，关系为 language_to_dialect，原地点距离约 286.718 km。

### 与旧十份保存配对的核对

旧资料 `grammosaic/runtime/data/retained-foundation/connections/language-society/data/profiles.sqlite` 原样保留。按原社会和语言 ID 对照 3,700 条决定，获选对象和未配状态全部一致；2,618 条获选对应的关系类型一致，距离在 `1e-9 km` 容差内一致。旧状态名 `missing_society_code` 对应新 `missing_glottocode`。

旧 WALS 每组目录把 911 个 family／genus 背景节点计入 3,573 个对象，获选结果中没有这些背景节点。新实现修正语言总体口径。Binford／CCMC 为新增四组，旧库没有可对比 profile。

实际核对摘要保存在 [comparison.json](../runtime/language-society-20261113/comparison.json)，读取检查在 [consumer-checks.json](../runtime/language-society-20261113/consumer-checks.json)。新资产约 9.30 MiB，原库约 29.09 MiB；两者覆盖组数不同，该数值用于说明产物规模。

## 5. Python 与 Agent 取用

实现位于 `research_data/linking/language_society.py`。

| 接口 | 用途 |
|---|---|
| `prepare(root, output=None, *, seed, language_sources=None, collection_ids=None)` | 从准备源生成新资产，显式指定种子，拒绝覆盖已有目标 |
| `open_language_society(root=None, path=None)` | 只读打开关联库，root/path 二选一 |
| `profiles(language_source=None, collection_ids=None)` | 列出来源—社会集组合和完整计数 |
| `objects(profile_id, side=None)` | 原语言／社会目录，保留资格及原因；side 为 language 或 society |
| `matches(profile_id, language_object_ids=None, society_object_ids=None, state=None)` | 逐社会选择及未配状态，支持从语言或社会反查 |
| `candidates(profile_id, language_object_ids=None, society_object_ids=None)` | 候选、关系、距离、合格性与选择理由 |
| `assignment(profile_id, society_object_id)` | 单社会的决定、原社会、获选语言及候选 |

`profile_id` 示例：`grambank:dplace-dataset-ea`。来源 ID 和新命名空间 ID 在对象目录中同时可读。

```python
from research_data.linking.language_society import open_language_society

with open_language_society(root="/path/to/research-data") as data:
    pairs = data.matches("grambank:dplace-dataset-ea", state="matched")
    detail = data.assignment(
        "grambank:dplace-dataset-sccs", "dplace:dplace-dataset-sccs:SCCS1"
    )
```

Agent／CLI 复用 `data_catalog`、`data_describe`、`data_read`，资源名为 `language-society`。概览只给计数、列及查询，单社会详情定向展开，完整资料可读回或导出 JSONL／CSV。详见[接口说明](agent-interface.md#语言社会配对)。内部按 profile 和两端 ID 查询 SQLite 索引，读取单条决定无需反复解析全部来源对象。

## 6. 验证与接合边界

新增 21 项测试验证选择方向、资格优先、最近点、固定并列、缺坐标、多社会同语言、原身份、来源保护、目录分页与工具／CLI／导出。相关回归共 107 项通过、2 项跳过；跳过的是需显式指定源目录的 D-PLACE／Grambank 完整快照核验。新模块和测试 Ruff 通过，共享工具／CLI 的引用与导入检查通过。

真实核对覆盖全部 14 组 Python 与工具的配对读取、候选引用、单社会明细，以及 SCCS 对象／配对／候选的 JSONL 和 CSV 导出。生成前后六份准备源的大小和修改时间不变。没有调用研究模型、重新拟合或启动服务。

Grammosaic 已接通来源、配对、Area、谱系与正式准备，开发环境安装本包。旧研究继续读取原保存绑定。
