# 语言—社会对应

独立预处理与读取已完成。按原社会记录保存候选和默认语言选择，dataset 的测量共享这些记录的配对。一个语言可对应多个社会，变量取值不参与选择。

- 资产：`prepared/data.sqlite`，种子 0，Grambank／WALS × 七个 D-PLACE 社会集共 14 组。
- 实现：`research_data/linking/language_society.py`。
- Python：`open_language_society()`；`profiles`、`objects`、`matches`、`candidates`、`assignment`。
- Agent／CLI：已有三个工具的 `database="language-society"`，支持概览、单对象、分页、完整读取及 JSONL／CSV 导出。

[规则、真实覆盖与接口](../../docs/language-society.md)说明社会集与 dataset 的分工，以及未配原因和原对象身份。旧十组 3,700 条决定与新生成结果逐条一致，Binford／CCMC 为新增。新资产以 ID 引用端点，保留完整候选关系和来源版本。

## 选择安装目录

独立安装 `research-data` 后，将 `RESEARCH_DATA_ROOT` 指向含 `databases/` 和 `associations/` 的公开资料目录，也可直接传 `open_language_society(root=...)`。安装 Python 包和准备公开资料是两个步骤，见[新环境重建](../../README.md#新环境重建)。

Grammosaic 已通过[来源连接](../../../grammosaic/grammosaic/data/sources/connections.py)读取配对方案、两侧对象、候选及固定选择。工作台按 `GRAMMOSAIC_RESEARCH_DATA_ROOT` 选择资料，并在同一安装核对六个来源和三组关联。联合演练时将两个环境变量设为同一路径，先在[隔离环境](../../../grammosaic/docs/operations/commands.md#隔离开发环境)核对资料身份。安装新资料不会改写已保存研究的绑定。
