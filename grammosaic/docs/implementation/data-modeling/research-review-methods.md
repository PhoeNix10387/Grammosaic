# 关系模型预测检查与近似 ESS

这些计算附属于实际保存的[关系模型](additive-relationship-v3.md)，不成为分析前审批。
读取检查不触发计算、准备或重新拟合；没有保存检查时如实返回未计算状态。
[纳入模型](inclusion-model.md)的模拟响应与检查单独定义。

## 先验与后验预测

每次从完整联合先验或后验抽取固定项、BM、SPDE及其超参数和约束场。
按语言内1/n平均完整线性预测量，经logistic得到每语言一个概率，再生成一个Bernoulli Y。
同语言的社会贡献共享该概率与模拟Y，不平均社会概率。
后验使用INLA保存的联合配置，不独立抽取参数边际；缺少联合配置明确失败，不自动重拟合。

保持原共同样本、X、固定树、网格与实际位置投影。输出总体／语系／社会Area／X类别组的观察和模拟、
概率直方图、极端概率比例及成员身份。
语言只观察一次；社会Area与类别组按原语言贡献权重汇总，组可共享语言，须保留重叠分母。
未知X/Y语言不额外模拟，临时浏览范围不改原模拟输入。
尾部比例是描述，不是校准p值；检查不能证明MAR／MNAR、代表性、因果或后验区间覆盖。

从 `grammosaic.modeling.methods.predictive_service` 直接导入：

```python
calculate_predictive_review(
    input_directory, output_directory, *, kind, expected_input_id,
    result_directory=None, expected_result_id=None, draws=None, seed=20261013,
    stop_requested=..., on_process_started=None,
) -> PredictiveReview
read_predictive_review(directory, *, expected_input_id, expected_result_id=None) -> PredictiveReview
```

图形可使用每语言概率与语言内社会概率跨度、逐次直方图、极端比例、组观察事件率和模拟分位数。
当前语言级模型的同语言社会行概率相同，跨度为0，不表示社会没有差异。
原语言／社会键和贡献索引用于地图、树、表联动。
先验检查未指定draws时默认300次，不保证尾部估计精度。后验检查使用全部保存的联合抽样，不接受显式draws，也不另行抽样。先验完整超参数和分项预测在 `probability-draws.json` 保存，
后验保留联合的合成预测量，不虚构分项独立性。

## 条件局部 ESS 定义

估计针对冻结设计中的某个参数或对比。数值工具包定义独立参照、潜在协方差、约束投影和可计算性条件。报告这一指标时应同时给出实际语言数和对比名称。抽样链的 ESS 与这里的条件信息量分别读取。[数学定义与求解](../../../../research-methods/docs/binary-model.md#conditional-information-equivalent-sample-size)

## 数值判断与消费

读者返回已存估计或具体的不可计算原因。接口以原输入和原结果为核对条件。

```python
calculate_local_ess(input_directory, result_directory, *, expected_input_id,
                    expected_result_id, stop_requested=..., on_process_started=None)
read_local_ess(directory, *, expected_input_id, expected_result_id) -> ConditionalLocalESS
```

入口位于 `grammosaic.modeling.methods.local_ess_service`。附属结果保存在原 result 的 `ess/`，格式为
`conditional-local-contrast-ess-v1`，绑定原 input/result、完整设计及实际对比。
`ResultView` 中未计算为 `not_computed`，退化为 `unavailable` 并保留原因；前置支持与输入不增加ESS步骤。
接近语言数只说明相对该参照的信息差异小，不证明稀疏类别精确、依赖项可删或区间已校准。
当前缺失分布与候选共同可用性使用[单宽表](analysis-wide.md)，不从ESS推断缺失机制。

## 方法文献

后验预测检查将观测到的特征与模型产生的重复观测对照。留一预测比较在共同观察单位上比较预测分数，Pareto 诊断说明相应近似的数值可靠性。本页的局部 ESS 则以本页所链接的冻结设计和方差比定义为依据。[Gelman、Meng 与 Stern，1996](https://www3.stat.sinica.edu.tw/statistica/j6n4/j6n41/j6n41.htm)、[Vehtari 等，2017](https://doi.org/10.1007/s11222-016-9696-4)、[Vehtari 等，2024](https://www.jmlr.org/papers/v25/19-556.html)
