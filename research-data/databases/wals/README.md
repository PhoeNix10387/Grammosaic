# WALS

本库采用 [WALS CLDF v2020.6](https://github.com/cldf-datasets/wals/releases/tag/v2020.6)，提供语言特征、编码、原观察和章节资料。Python、Agent 工具与 CLI 使用同一只读库。详见[结构与读取接口](../../docs/wals.md)。

- `prepared/data.sqlite` 保存十二张原表，共 93,486 行。
- `prepared/manifest.json` 记录来源位置、表记录数和格式。
- `prepared/discovery.sqlite` 提供测量、编码与章节分节之间的索引。
- `original/snapshot-81298aa26d01/` 保存完整上游快照及许可。[预处理程序](../../research_data/preprocessing/wals.py)的 `prepare(source, output)` 接受 CLDF 目录或元数据文件，输出到新的准备目录。

## 取用

上述文件位于[数据根](../../README.md#安装与读取)的 `databases/wals/` 下。设置 `RESEARCH_DATA_ROOT` 后运行以下示例。

```python
from research_data.access import open_database

with open_database("wals") as data:
    candidates = data.variables(query="gender")
    definition = data.describe("31A")
    chapter = data.chapter("31")
    errata = data.path.parent / data.metadata["source"]["attachments"]["errata"]
    observations = list(data.observations(variable_ids=["31A"]))
    languages = list(data.languages())
    original_values = list(data.table("observations", raw=True))
```

`describe` 提供原定义、代码本、章节及文件位置。`chapter` 提供章节元数据、同章变量和媒体附件，并返回完整可读正文 `content.text`。文件 `local_path` 相对于准备库目录，可直接读取原 HTML／Markdown。

155 条媒体记录包括 152 份章节正文、谱系树、谱系语言表说明和致谢。勘误另存于 `ERRATA.md`，可按附件名 `errata` 定位。[核对勘误时](../../docs/wals.md#26-勘误与原观察)仍可取回发布原值，读取库不自动改码。

`languages()` 返回 2,662 条原语言对象。`table("languages")` 还包含 911 条分类节点，通过派生字段 `record_kind` 区别。语言身份采用 WALS ID，Glottocode 作为属性保留。

原 `areas.csv` 在本库命名为 `topics`，表示 Phonology 等学科主题。它不是地理 Area。其余表为 `variables`、`codes`、`observations`、`languages`、`chapters`、`media`、`genealogy`、`examples`、`language_names`、`countries`、`contributors`。`schema()` 可查看原字段与读取字段的对应。

原发布的编码、例句、注释、书目、样本标记和分类关系完整保留。类别编号不自动变成连续数值，Other、Missing /p/ 等类别不根据名称被排除。

```python
with open_database("wals") as data:
    coverage = data.coverage(["31A", "5A"])
    rows = data.wide(["31A", "5A"], representation="label")["rows"]
    text = data.chapter("31")["content"]["text"]
```

宽表保留全部所选语言；raw 表示保留原缺失标记，code／label 表示使用来源编码及名称。重复观察需要消费者明确选择或汇总。准备库另外保存 `variable_coverage`（192 行）与 `chapter_texts`（152 行），两表均为来源派生，不更改十二张原表。
