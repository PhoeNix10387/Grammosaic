# 最大化纳入模型

当前方法 `language-inclusion-logit-bm-spde-v1` 是独立结果种类，用于描述有效 Y 语言总体的接入差异。
它不是关系模型中的另一个OR，也不是强制建模前关卡；打开结果或页面不会自动计算。

## 总体与观察模型

参照总体是所选 Y 源实质且非空的原语言记录，沿完整目录已有固定社会分配判断纳入。
一个语言至少有一个社会具备全部所选X的可用值时 S_l=1，否则为0；不重新配对、不插补、不加额外组筛选。
一个语言只有一个纳入响应；多社会贡献不增加语言观察数。
源Y须有明确二值事件和补集，语言最大化状态与实际关系样本逐语言核对，不符明确失败。

S_l ~ Bernoulli(π_l)，logit(π_l)=α+βY_l+g_l+f(q_l)。

这里 q_l 是语言采用位置，区别于关系模型在社会位置上计算再语言内平均的空间项。
语言BM使用同一完整树归一化分支基，不新增分支／jitter；球面SPDE复用实际mesh与积分约束，
为整个有效Y总体建立语言位置投影。依赖场重新估计，不复制关系拟合后验。
这是缺失空间结构的辅助分析：没有社会对应的语言也属于参照总体，所以整项任务采用一致的语言位置；不是逐条按纳入状态切换语言点和社会点。主线关系模型仍保持语言—谱系、社会—空间，展示上的补充定位不改变其空间输入。
α起始为Normal(0,1.5²)、β为Normal(0,1²)，BM／SPDE先验与资源复用实际关系输入；
配置含义见[关系模型](additive-relationship-v3.md)和[空间范围](spatial-range-prior.md)。
这些是起始配置，不代表先验敏感性已验证。

OR比较原Y事件相对补集、控制当前BM和空间后的纳入优势，不是Y与X的关系OR。
π_l 是固定数据库联立状态的条件统计概括，不是确定性配对算法随机选中语言的概率。
结果不能证明缺失可忽略、校正接入偏倚、区分MAR／MNAR或识别因果。

## 构造、执行与保存读取

普通源变量入口依赖已完成的当前v3关系数值输入，不要求已有关系拟合；复用规格、共同样本核心、固定树与实际资源。
当前最大化入口拒绝额外语系／社会Area范围或使实际关系样本不同于最大化状态的排除。
衍生X须有明确冻结的特征定义来确定可用性，不能伪装为普通源变量；该入口不提供通用派生变量构造。

从责任模块 `grammosaic.modeling.methods.inclusion_service` 直接导入以下入口；不再经过模型层重导出：

```python
prepare_inclusion_saved(
    reader, relationship_input_directory, output_directory, *,
    expected_relationship_input_id, resources,
    intercept_prior=None, y_prior=None, stop_requested=...,
) -> InclusionInputView
fit_inclusion_saved(input_directory, result_directory, *, expected_input_id,
                    stop_requested=..., on_process_started=None) -> InclusionResultView
read_inclusion_input_view(directory, *, expected_input_id, expected_relationship_input_id)
open_inclusion(input_directory, result_directory, *, expected_input_id,
               expected_result_id, expected_relationship_input_id, catalog=None)
read_inclusion_result_view(input_directory, result_directory, **bindings)
read_inclusion_members(input_directory, result_directory, query=None,
                       *, offset=0, limit=50, **bindings)
read_inclusion_location(input_directory, result_directory, location, **bindings)
```

实现集中在 `inclusion_core.py`、`inclusion_types.py`、`inclusion_service.py` 与 `inclusion_runner.R`。

`inclusion_core.language_states` 必须明确传入 Y；未提供既有可用社会集合时也必须传 X。没有题目专用的 GB059／EA066 默认，现行正式入口使用真实规格中的变量。
输入必须自带 `relationship_definition` 和 `source_bindings`，不从旧实验、目录名或外部PCA记录猜补。
先验在创建输出前验证。执行沿宿主队列、停止和进程登记；完成产物须能被正式读者完整读取才返回成功。
无效结果登记failed，保存／读取完成时收到停止登记stopped，不以目录或manifest存在代替成功。

`open_inclusion` 返回一次操作内可复用的 `SavedInclusionReader`，验证内容与完成状态后提供
`result_view()`、`page(query, offset=0, limit=50)` 和 `read_location(location)`；不跨请求缓存，也不读取旧大准备包。
回读不比较无关源码／环境版本，不重新拟合；旧科研文件不转换或换挂。

## 结果、成员与来源

`InclusionInputView` 保留原关系input_id、准备／目录／树、集合、Y码映射、X定义、分母／纳入语言数、模型与先验。
`x_ids` 是共同可用性所需源变量；存在 `derived_x` 时另外说明实际预测量、变换、载荷和尺度，不把它误读为源变量加性组合。

`InclusionResultView` 提供实际纳入率、截距、Y纳入log-odds差／OR及正向概率、BM尺度、SPDE名义尺度与km范围。
参数给均值／中位数／95%等尾区间及原定位；语系／地区汇总不是独立组参数，也不附伪造的联合区间。
依赖尺度不是方差贡献比例。

`InclusionMemberPage` 的单位是 `original_language_record`，包含原language_key／ID／名称、语系、谱系参照、
语言采用位置、Y码与事件、纳入状态、配对／可用社会数、概率边际摘要、BM／空间项后验均值和空间组。
空间组按保存均值>0与<=0划分，没有传播分组不确定性。
`InclusionMemberQuery` 可按语系、纳入状态、空间组、语言Area和area_known筛选；
null为全部，[]为空，未知组拒绝。offset非负、limit为1–500，临时查看不改模型或样本。

地图区分纳入概率与空间项；树沿原language_key和谱系参照联动，同码原记录不合并。
source定位实际输入／结果JSON、members.csv或绑定目录；`facts.pointer` 相对相同类型化value，助手与界面不另造数值。

## 语言 Area

语言Area复用绑定 `catalog-context-v1` 对象的既有采用点赋值，不使用社会Area替代，也不重新抽供体或拟合。
`grammosaic.data.samples.language_area.read_language_areas(catalog, language_keys)` 按原object_key读取并核对point_id与方法。
`open_inclusion` 默认打开原绑定目录，也可传同身份catalog复用验证；语言采用点与拟合成员位置不一致时拒绝。

`by_area` 提供有效Y语言分母、纳入／未纳入数、实际比例、平均后验纳入概率与依赖场均值。
`area_catalog_id`、`area_method=paper_nearest`、`area_point_role=language_adopted_point` 和 `area_options`
保留分类身份与角色。24个合法标签即使无语言也保留0计数、null比例／模型均值；未知Area单列，不丢分母。
成员带 `language_area`、`language_area_state` 和可定位原目录的 `area_source`，不改写原members.csv。
平均概率包含总体未纳入者；不能平均成员区间拼成组区间，也没有Area多边形几何。

## 纳入状态的预测检查

先验／后验联合抽取固定项、BM、SPDE和依赖超参数，生成每语言一个Bernoulli纳入S。
模拟响应是S，不是Y；没有社会重复响应、1/n似然或语言内概率平均，也不重配社会。
先验使用保存的实际先验／积分约束；后验使用保存INLA联合配置，不独立抽边际，缺配置明确失败而不重拟合。

```python
calculate_inclusion_predictive(
    input_directory, *, kind, expected_input_id, expected_relationship_input_id,
    result_directory=None, expected_result_id=None, catalog=None,
    draws=300, seed=20261014, stop_requested=..., on_process_started=None,
) -> InclusionPredictiveReview
read_inclusion_predictive(directory, *, expected_input_id, expected_result_id=None)
read_inclusion_predictive_location(directory, location, *, expected_input_id, expected_result_id=None)
```

附属格式 `language-inclusion-predictive-review-v1`：先验在原input的 `predictive/prior/`，
后验在原result的 `predictive/posterior/`，分别绑定实际input或input/result，不改变原ID。
保存请求、视图、日志和manifest；停止复用现有数值守护，相同完成请求可复用。
结果区分not_performed、running、complete、failed、stopped，普通结果不内嵌完整抽样数据。

`groups` 按整体／Y码／语系／语言Area给实际纳入数／率及同次完整联合模拟的预测带；
`members` 给概率摘要与原成员身份，区别概率不确定性和包含Bernoulli状态变化的模拟纳入数。
另有概率直方图及<0.01／>0.99的极端概率比例。
地理聚集使用每语言五个最近语言采用点、球面距离、行标准化等权的Moran I，距离并列按language_key排序。
全0／全1模拟不能定义Moran I，保留undefined_draws，不冒充0或静默删除。
邻接只用于描述，不改配对；预测尾部比例不是校准p值，预测通过不证明消除选择偏倚或区间覆盖。
当前不提供纳入ESS。
