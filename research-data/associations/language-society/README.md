# 语言—社会对应

独立预处理与读取已完成。按原社会记录保存候选和默认语言选择，dataset 的测量共享这些记录的配对。一个语言可对应多个社会，变量取值不参与选择。

- 资产：`prepared/data.sqlite`，种子 0，Grambank／WALS × 七个 D-PLACE 社会集共 14 组。
- 实现：`research_data/linking/language_society.py`。
- Python：`open_language_society()`；`profiles`、`objects`、`matches`、`candidates`、`assignment`。
- Agent／CLI：已有三个工具的 `database="language-society"`，支持概览、单对象、分页、完整读取及 JSONL／CSV 导出。

[规则、真实覆盖与接口](../../docs/language-society.md)说明社会集与 dataset 的分工，以及未配原因和原对象身份。旧十组 3,700 条决定与新生成结果逐条一致，Binford／CCMC 为新增。新资产以 ID 引用端点，保留完整候选关系和来源版本。

Grammosaic 尚未切换。旧资料及保存研究绑定保持原样。
