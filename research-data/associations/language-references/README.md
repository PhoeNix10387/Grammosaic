# 对象分类与谱系参照

为 Grambank、WALS、D-PLACE 社会和 AUTOTYP Register 提供统一分类与数值谱系参照。来源对象不合并，D-PLACE 多值语言列表不展开社会。Glottolog 提供分类和候选范围，EDGE 提供原始拓扑与枝长。

默认分析对象排除缺码、无法定位及 Grambank 四条具名范围记录。直接叶优先，缺叶方言沿用父语言；其他缺叶对象在 EDGE 候选共同祖先处加入平均路径长度的枝，单候选生成等末端长度的姐妹枝。没有可用树叶的分组／独立效应另列。

规则与科学含义见[设计与接口](../../docs/language-references.md)。对应库位于 `prepared/data.sqlite`。生成与读取使用 `research_data.linking.language_references`，原库只读。Grammosaic 通过对象键分别读取分类路径和数值谱系参照。未取得数值参照的对象仍可查阅原始记录。

```python
from research_data.linking.language_references import prepare, open_language_references

# 维护时执行一次；拒绝覆盖已有资产。
# prepare('/path/to/research-data')

with open_language_references(root='/path/to/research-data') as data:
    overview = data.summary()
    # object_ids 使用带来源前缀的 object_id；source_id 保留原数据库 ID。
    objects = list(data.objects(source='grambank', object_ids=['grambank:aghu1254']))
    references = list(data.references([row['reference_id'] for row in objects]))
    tree = data.phylogeny([row['reference_id'] for row in objects])
    candidates = data.related_tips('aghu1254')
    excluded = [row for row in data.objects(include_excluded=True) if not row['eligible']]
```

模型消费 `tree` 中的父子关系和枝长，并按既定方法归一化；组效应没有枝长。来源匹配与派生补枝分别标识。仅查看概览或对象时无需读取完整树。Agent 工具和 CLI 已使用 `database="language-references"` 接通对应入口，概览、方法和完整导出见[接口说明](../../docs/agent-interface.md#对象分类与谱系参照接合)。现有六源读取不变。
