# 从冻结样本检验辅助资料的预测增益

[检验实现](../../../grammosaic/research/auxiliary_views.py)沿用研究代码工作区的 `prediction_frame`。选 `eligible` 查看目标有值和缺值的原始对象，选 `joint` 则只回答完整样本内的问题。配对方案用同一个挂载入口的 `scenario_ref`。每个原始对象的目标和可用辅助测量在 `audit.measurement_sources` 下分别保留原始观测号、书目键和书目完整性。资料库和快照版本属于书目键的一部分，跨库异名同书需另查。审计内容不进入盲评工作进程。

目标事件按原始编码及类型匹配。可指定编码表中合法但本批未观测的类别。未声明的编码和缺失标记会在评分前被拒绝。完整样本从冻结的来源记录读取缺失标记。成对记录只有一种结果时，零误差无法说明预测能区分两类。

显式挂载的样本和预测资料以 `source_categories` 保留原码及其在原始资料中的说明。引用某一条记录时，先按编码类型和值找到对应说明，再核对该观察及其来源。例如数字 `0` 与字符串 `"0"` 可以对应不同解释。训练或预测进程的隔离输入不因增加说明而扩大。缺失、排除项和未获支持的预测各有独立状态。

派生资料的 `origins` 逐项列出冻结记录保留的原始位置和输入观测号。书目不完整时，已知书目键仍参与重叠检查，要求隔离该列时排除书目不全的对象。

## 研究代码示例

先把目标 EA011、基准 EA005、候选 GB030 冻结为样本，在普通 Python 运行中将预测表命名为 `eligible.json`。下面按地区留出，剔除共享语言和已知书目重叠，检验 EA011 第 1 类的预测。代码中的列名取自挂载表，使用者需事先核对编码、派生关系和资料可用时间。普通运行能读完整资料，若需由宿主隔离自定义模型，请用独立的盲评运行。

```python
import json
from pathlib import Path
from grammosaic.research.auxiliary_views import compare_frame, write_auxiliary_comparison
from research_methods.holdouts import Holdout

record = json.loads(Path("files/eligible.json").read_bytes())
design = Holdout(name="按地区留出", blocks=["area"], purge_links=["linked_languages"], folds=3)
nominations = {
    k: dict(kind="categorical", available="at_prediction", relation="distinct", rationale=why)
    for k, why in {
        "dplace:EA005": "固定农业生计条件",
        "grambank:GB030": "比较加入语言特征后的跨地区预测",
    }.items()
}
result = compare_frame(
    record, event="EA011-1", nominations=nominations, required_predictors=["dplace:EA005"],
    outer=design, inner=design, seeds=[113], isolation="all",
)
write_auxiliary_comparison(result, title="辅助语言资料能否改善婚后迁居的跨地区预测")
```

`target` 隔离目标书目，`all` 还核对所有可用候选中有观测的资料。必要书目不全的对象无法证明隔离，列在未测试记录中。另列入 `purge_links` 的条件同样生效。若通过 `isolate_with` 同时比较多个配对版本，内外层都应剔除 `linked_languages` 和 `source_works` 的跨版本并集，查看各版本的实际留出成员。

## 回到记录

打开 `auxiliary.science.json` 的三项结果，分差均为同一批记录上方案减基准的平均概率平方误差。负值表示该方案在这一批记录上误差更低。

- `strict` 在训练中只接受能覆盖基准全部可评分记录的候选，再核对外折实际成对人数。
- `expanded` 只比较真正使用新增资料的留出记录。
- `strategy` 还包括新增资料不足时退回该记录基准的情形，以及本折未选中新变量的情形。没有基准的记录另计。

从每项结果可回读逐条预测、成对评分记录、筛选过程、训练和留出成员、校准分组、配对方案及书目依据。训练内的候选表显示相对基准的误差降幅，正值代表误差下降。留出结果显示方案减基准的误差差值，负值代表误差下降。两处分别检验选择理由与实际表现，方向和分母均须注明。

逐条评分表保留原行号、划分及本次实际使用的预测来源。按筛选条件查看时，回读和引用仍指向未筛选原表。核对实际扩展时同时检查有多少次评分、涉及多少个不同的社会、来自多少个外层留出组。比例误差按同一批有支持的记录计算。若科学问题是组间差异，需要用相同贡献和分母另行复算。参阅[统计方法与实测复核](../../../../research-methods/docs/auxiliary-prediction.md)。
