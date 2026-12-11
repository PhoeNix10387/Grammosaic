# 贝叶斯二元 logistic 混合模型

该二元执行器以冻结的二值语言 Y 为响应，对齐的语言／社会 nominal、ordinal、continuous X 作任意加性组合。社会X使用明确的冻结社会集合；纯语言且无社会空间项时不要求社会集合。
一个 nominal X 是同一方法的特例。本页的 v3 契约适用于语言级 Bernoulli 结局。统一回归接口还可冻结 Gaussian 和有序结局，见[结局声明和拟合](../../../../research-methods/docs/regression.md#freeze-and-fit-an-outcome)。

## 方法与观察单位

方法／规格为 `wide-additive-binary-relationship-v3`；输入为 `wide-relationship-numeric-input-v3`，
结果为 `wide-relationship-result-v3`，公共视图为 `relationship-input-view-v3`／`relationship-result-view-v3`。
`relationship-support-review-v3` 的 review_id 不是可执行 input_id。
严格类型在 `grammosaic/modeling/methods/additive_contracts.py`。
`Specification.observation_model` 必须为 `language-mean-linear-predictor-v1`；缺标记不推断或转换旧结果。

对语言 l 及其共同可用社会 s：

η_ls = α + Σ_h u_h[X_h,ls] + Σ_j β_j z_j,ls + g_l + f(q_s)。

η_l = Σ_s η_ls/n_l；Y_l ~ Bernoulli(logistic(η_l))。

平均的是完整线性预测量，不是概率、原编码或坐标。类别块使用语言内类别比例，
连续项使用冻结变换／尺度后数值的语言内均值，空间项平均各原社会位置上的场。
1/n 只用于聚合；每语言一个响应，似然权重为1。
语言X在该语言每条贡献中使用同一数值；纯语言设计每语言保留一条贡献、权重1，不补造社会。社会SPDE需要真实社会位置。
当前没有额外自由聚合参数、交互、插补或接入倾向修正。

## 固定项与先验

截距 α ~ Normal(0,1.5²)。它是零依赖、连续参考位置、等权类别组合的平均 log-odds 基线，
不是平均人口概率；对应约95%先验概率范围0.05–0.95。

每个类别块按共同样本实际纳入类别等权零和，不按频率中心化。
以两两 log-odds 差异 SD d=1 配置，τ=d/√2，联合先验 covariance=τ²(I−11′/K)。
块内评分相关、不同变量块独立；类别边际 SD 为 τ√(1−1/K)，每对 OR 约95%先验范围0.14–7.1。
展示参照类别不改变该模型或先验。

ordinal 仍是自由 index variables；冻结完整顺序和依据，顺序用于呈现／对比，不施加单调、平滑或等距假设。
连续项 β_j ~ Normal(0,1²)，z=(X−reference)/amount。
amount 必须是明确的有意义原单位增量，或最终共同样本的语言等权总体 SD；
每个 amount 增量的 OR 约95%先验范围0.14–7.1。
多X组合不自动缩小各项先验或按变量数校正；另选先验须写入实际规格并形成新的输入身份。

## 谱系与空间

谱系使用固定 EDGE 全局根、原枝长和逐叶单位方差归一化的 BM，不按 Glottolog 语系切块，样本子集不重新定根；空间使用社会采用点上的球面 SPDE。
起始 PC 配置是 P(σ_g>1)=0.05、P(σ_f>1)=0.05、P(ρ<1000 km)=0.5，mesh_globe=32。
实际先验与数值参数在规格明确保存，不从浏览状态或环境暗取。
空间范围是球面 SPDE 名义范围，不能解释为确定的接触传播距离；依据见[空间范围先验](spatial-range-prior.md)。
分类展示、精确树叶、借用参照与实际数值 BM 的区别见[准备方法](../../system-design/sample-and-analysis.md#准备宽表与冻结输入)。

## 共同样本、设计与对比

从[当前单宽表](analysis-wide.md)读取原码、源有效性与固定配对，按规格选择共同可用 Y/X、编码和组范围。
同一原社会不重复贡献；同一测量组合的重复展开不增加信息。
语言在最终社会成员中按1/n聚合，总权重1；共同支持改变后重算权重与连续尺度。
不能按各X边际样本分别标准化，也不能用社会行数增加语言观察数。

固定项秩与对比可估计性在语言级平均设计矩阵检查。当前执行入口拒绝零和约束之外的固定项精确共线，
公开原因为 `fixed_design_rank_deficient`。
这表示当前实现支持边界；正规先验可能仍给出有定义后验，不能解释为数学上无后验。
设计秩通过不证明依赖项可识别、模型合适或后验区间已校准。

类别比较是同块 u_h[k]−u_h[j]；连续比较是增加一个冻结 amount 的 β_j，控制其他X及依赖效应。
类别 OR 表示全部对应社会从 j 类改为 k 类；连续 OR 表示各社会同时增加一个 amount。
若关注X为语言测量，对比表示该语言的相应类别或数值变化，所有对应贡献同步使用该语言值。
只改变一个社会时，其 log-odds 贡献按1/n缩放。OR是优势比，不是概率比。
95%等尾贝叶斯后验区间来自实际联合后验线性组合，不能相减两个边际区间。
结果保留事件方向、原码／单位、实际 input/result 与可定位来源。

## 服务与保存读取

直接从责任模块导入：`additive_contracts.parse_specification` 解析规格，`additive_support.review_support` 读取支持事实，其余以下保存与执行入口位于 `additive_service`。不再经过 `relationship_pipeline` 转发：

```python
parse_specification(value) -> Specification
review_support(reader, specification) -> SupportReview
prepare_saved(source_directory, catalog_path, specification, output_directory,
              *, resources, stop_requested=..., on_process_started=None) -> InputView
fit_saved(input_directory, output_directory, *, expected_input_id,
          authorization_note=None, stop_requested=..., on_process_started=None) -> ResultView
read_input_view(directory, *, expected_input_id) -> InputView
read_result_view(input_directory, result_directory,
                 *, expected_input_id, expected_result_id) -> ResultView
read_measurement(directory, variable_id, *, expected_input_id)
read_contribution_page(directory, *, expected_input_id, scope=None, offset=0, limit=20)
read_location(input_directory, location, *, result_directory=None)
read_contribution_sources(directory, reader, *, expected_input_id, contribution_index)
```

预检与数值准备复用共同样本、编码与设计核心；预检不生成网格、R产物或 input_id。
ready 要有实际数值准备、审计与提交。准备冻结原码、尺度、设计／先验、语言聚合、BM／SPDE及实际依赖资源。
输入视图逐变量给原名／类型／单位、采用表示、变换、尺度、共同样本与计划对比；
连续 distribution 是实际经验数值分布，区别于缺失状态计数。

执行保存实际参数、环境与执行代码，并响应宿主停止／进程登记。
一次明确运行意图贯通保存、准备和执行；`authorization_note` 可记录该意图，不要求新增独立确认。
源码／包版本差异记录为溯源，不独立阻断内容不变的输入；`execution_code_matches` 只描述是否相同。
应用仍检查研究归属、实际输入、代次与活动运行，不把内容ID当权限。

读取核对保存内容、完成状态与原 input/result，不重新标准化、构造或拟合。
结果页、图表解读与冻结测量读件核对原输入和结果身份、封存清单、目录及实际读取文件的校验和。展示已保存的概率不读取拟合对象和联合抽样文件。拟合接续、重新产出概率、完整性核查与后验样本导出执行完整读取校验。后验导出发现原件发生变化时返回原件变更错误。
同次贡献来源读取复用已验证输入事实。独立操作继续验证身份。
`FrozenLocation` 定位原宽表／卡片／catalog，`ArtifactLocation` 定位原数值输入／结果；
宽表单元格不能称为原数据库完整观察记录。
助手与界面消费同一类型化 value，pointer 相对该 value。
预测检查与参数／对比 ESS 是独立附属计算，定义见[研究检查](research-review-methods.md)。

当前实现不自动证明测量、配对和代理假设适用，也不证明区间校准、完整先验敏感性或因果识别。
保存结果必须符合当前契约；原科研文件不改标、不补推缺失方法身份，不为它们恢复旧执行器。

## 方法文献

拟合使用潜在高斯模型的集成嵌套拉普拉斯近似。谱系项的协方差依据共同祖先路径，空间项以网格逼近连续随机场。实际树、归一化、坐标角色和先验取值随研究输入保存。[Rue 等，2009](https://doi.org/10.1111/j.1467-9868.2008.00700.x)、[Felsenstein，1985](https://doi.org/10.1086/284325)、[Lindgren 等，2011](https://doi.org/10.1111/j.1467-9868.2011.00777.x)

连续预测项的组内与组间分解分别解释偏离组均值的变化和组均值之间的差异。语系划分、类别组成和具体对比由研究定义。[van de Pol 与 Wright，2009](https://doi.org/10.1016/j.anbehav.2008.11.006)
