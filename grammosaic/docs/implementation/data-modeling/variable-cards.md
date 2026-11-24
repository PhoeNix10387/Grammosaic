# 变量定义与卡片

变量卡片描述源发布的测量和字段。检索命中是发现候选，选择分析变量还须理解测量、记录单位与可用值；
卡片数、源行数和分析语言数不是同一个量。

## 两个读取表示

`SourceDatabase.card(id)` 读取保存的 version 2 源卡片；`variable(id)`／`variables(ids)` 返回
`structured-variable-card-v1`，从源定义、代码本、表／YAML 元数据及保留说明构建。
结构化构建器不以保存的卡片表为输入；公共读取资产可缓存同样的源构建结果。
代码在 `grammosaic/data/variables/`，源读取入口见[源内数据](reading-prepared-data.md)。

| 结构化字段 | 含义 |
|---|---|
| `id`、`database`、`source_version`、`version` | 源限定身份、源版本与描述格式 |
| `meaning` | 名称、主定义、定义状态、补充定义、源主题、背景及原说明 |
| `values` | 源声明类型、读取 datatype、单位、完整代码本、声明值与明确缺失标记 |
| `records` | 源单位、字段角色、手工／计算类型、嵌套字段与精确路径 |
| `reading` | 观察表／选择条件、值路径、编码字段、对象外键与 Glottocode 字段 |
| `limitations`、`source_field_coverage` | 具体源缺口和字段覆盖；未计算保持未知 |
| `source_metadata` | 原参数、代码、context、overview 与 variant 关系等材料 |
| `value_semantics` | 可选的源版本／变量／代码绑定语义映射及其依据，不是分析编码 |

`field_role` 为 `candidate_measurement`、`supporting_field`、`record_identity` 或 `nested_record`。
支持字段可读且可检索，但不能因此当作语言级预测量。AUTOTYP 嵌套路径保持在原字段结构中，
不自动聚合或展平成独立语言观察。Glottolog 与 EDGE 不生成测量卡片。

## 源定义如何进入卡片

| 源 | 固定快照中的卡片 | 定义材料与边界 |
|---|---:|---|
| WALS | 192 | 参数及完整代码、对应章节、原 Area、完整章节抽取文本和原 HTML 路径；HTML 的图、布局与链接语义仍需读原页 |
| Grambank | 195 | 完整参数与代码、按 Feature_ID 对应的两份 grouping、单独保留身份的 wiki 文本；wiki 不覆盖 CLDF 码 |
| D-PLACE | 3,341 | 参数字段、类型／单位／ColumnSpec、完整代码、正确 contribution、原描述与来源说明 |
| AUTOTYP | 1,323 | 完整 YAML 字段树、表背景、声明值、相关 overview、源声明 variant 与同表 base 定义；不执行引用脚本 |

`meaning.definition` 优先源参数定义；WALS 参数无描述时用完整对应章节；Grambank wiki 作为独立补充。
datatype 优先变量 ColumnSpec，其次观察值列声明。类别编号、`ord` 与数值外观不自动定义连续或等距尺度。
缺失说明没有源依据时保持未知，不按后缀或关键词猜源缺失含义。
源观察评论、全部书目、无关 wiki 与 supplementary 材料不全部复制到每张卡片；
引用是原来源记录，不代表已经验证它支持某个研究主张。

## 固定源的具体限制

WALS 的192个参数 Description 为空，但卡片均有对应章节，不能称为192个没有定义的变量。
Grambank 有64份 wiki 文本与 CLDF 描述在换行归一化后不同；这是两个可识别来源，不等于64个科学矛盾。
D-PLACE 有398个空 Description，其中397个仍有代码表，不能凭空补描述。

AUTOTYP 有281个顶层 `<pending>` 描述、15个评论／支持字段、14个身份／标签字段和13个嵌套容器。
57个 declared variant 在当前表中没有可解析 base，保留 `variant_base_unresolved`，不靠同名跨表推断。
两条引用脚本路径在固定快照不存在，影响70张卡片；保留缺口，不生成脚本内容。
21个顶层字段没有 non-null 源值；`source_field_coverage` 的计数单位是源表行，false、0 和空容器的 non-null
不证明测量或样本可用。具体源单位见[数据库指南](README.md#sources)。

## 进入研究数据

CLDF 读取路线由 ValueTable、参数／对象引用及外键确定；D-PLACE 单位始终是原社会记录。
AUTOTYP 描述绑定精确表／字段和已声明的 LID→Register 关联，当前单宽表不消费其观察。
卡片提供源解释；准备产生的配对数、覆盖与共同样本不写回源变量定义。
实际源值语义、研究采用的0／1、类别顺序和连续增量分别保存，见[准备方法](preparation-method.md)与
[关系模型](additive-relationship-v3.md)。检索索引的分块、召回及排序属于助手能力，不在卡片层重复规定。
