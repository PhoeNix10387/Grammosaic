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

ESS按参数／对比报告，没有单一有效语言数。
它是固定依赖参数、局部线性化条件下，相对指定独立参照的信息等效估计，
不是Kish ESS、MCMC ESS或实际保留语言数。

使用原语言级完整固定设计 X_L，含截距及全部调整项。
每个类别块的等权零和约束转成正交满秩坐标 T：X=X_LT，对比 c=Tᵀc_full。
坐标变换不改模型或先验；连续对比沿用原冻结增量。
依赖参数固定在保存后验中位数；语言聚合BM矩阵 B_L 给出 C_BM=σ_g²B_LB_Lᵀ。
原SPDE精度 Q 使用保存名义范围（转弧度）与标准差，保持原积分约束 H：

C_SPDE=A_L[Q⁻¹−Q⁻¹Hᵀ(HQ⁻¹Hᵀ)⁻¹HQ⁻¹]A_Lᵀ，C=C_BM+C_SPDE。

这是固定超参数下的模型协方差，不是潜在效应后验协方差；保留原BM缩放、社会位置投影的语言内平均和SPDE约束，
不把位置投影改成平均坐标。

p_l=logistic(保存语言APredictor后验均值)，D_ll=1/[p_l(1−p_l)]。
p_l不是后验平均概率。工作高斯近似下：

V_dep=[Xᵀ(D+C)⁻¹X]⁻¹；V_ind=[Xᵀ(D+diag C)⁻¹X]⁻¹；

ESS_c=L·(cᵀV_ind c)/(cᵀV_dep c)。

两个V均不加固定效应先验精度，不用边际后验方差比替代。
保留全部nuisance固定项的联合信息，不能只取单参数信息对角项。
独立参照只移除跨语言协方差，保留设计、概率与各语言边际潜在方差。
这是局部工作模型，非原二值模型精确Fisher信息；条件点仍受原拟合先验影响，其不确定性未传播。

## 数值判断与消费

使用无jitter的正定求解和原约束投影。
固定信息先按列尺度规范化检查条件数，倒数条件数≤√机器精度时返回不可计算，不添加先验。
秩不足、协方差不可用、概率为0/1、零对比等均返回明确原因。
ESS不裁剪到[1,L]；超过L表示指定对比相对该独立参照的局部信息优势，不表示更多实际独立语言。
共同相关可在差值中抵消，截距与类别差异的信息方向不同。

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
