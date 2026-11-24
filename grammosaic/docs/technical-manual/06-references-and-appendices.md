# 第六篇：参考文献与附录

[全书目录](README.md) · 当前实现与设计参照 · 2026-10-25

本篇提供正文的研究背景、术语和实现入口。文献解释方法来源，代码和原保存资料说明项目实际做了什么。
二者不能互相替代：引用一篇论文不表示已复现其全部分析；功能可运行也不表示方法已经获得科学验证。

## 参考文献与引用边界

本节按资料、建模、助手和交互整理正文的参考入口，并说明每项文献与项目的对应关系。具体变量定义、软件参数与来源版本仍由原资料和实现记录确定。

### 数据资源

以下论文介绍当前语言与社会数据库的资源背景。复现具体研究还需要读取所用固定版本、变量代码本和原观察来源。

1. Skirgård, H., et al. (2023). **Grambank reveals the importance of genealogical constraints on linguistic diversity and highlights the impact of language loss.** *Science Advances*, 9, eadg6175.
   [原文](https://pmc.ncbi.nlm.nih.gov/articles/PMC10115409/)。
   对应第二篇的语言结构资料及谱系、地理相关背景。本文献报告 Grambank 的研究；本项目的 GB059 × EA066 跨来源分析是另一项具体分析，不能继承其研究结论。
2. Kirby, K. R., et al. (2016). **D-PLACE: A Global Database of Cultural, Linguistic and Environmental Diversity.** *PLOS ONE*, 11(7), e0158391.
   [原文](https://journals.plos.org/plosone/article?id=10.1371/journal.pone.0158391)。
   对应社会、文化、环境资料的组织背景。数据库总体说明不替代某变量的原定义、原社会记录、参考时期和原始文献；这些应从实际来源链读取。

### 贝叶斯建模与数值方法

以下书目连接类别参数表示、INLA 与 SPDE的理论背景。项目采用的具体模型和先验在第二篇给出，不能从方法名称直接推断实现参数。

3. McElreath, R. (2020). **Statistical Rethinking: A Bayesian Course with Examples in R and Stan.** Second edition. CRC Press.
   [作者与教材入口](https://xcelab.net/rm/statistical-rethinking/)。
   对应 index variables、模型表达与先验解释的教学背景。当前全局截距、零和类别块及两两差异尺度是项目采纳的具体选择，不能写成该书要求所有模型使用同一种联合先验。
4. Rue, H., Martino, S., & Chopin, N. (2009). **Approximate Bayesian inference for latent Gaussian models by using integrated nested Laplace approximations.** *Journal of the Royal Statistical Society: Series B*.
   [出版页面](https://rss.onlinelibrary.wiley.com/doi/10.1111/j.1467-9868.2008.00700.x)。
   对应 INLA 的近似推断背景。项目以 R-INLA 执行当前模型，实际版本、控制参数和输出保存在运行材料中；没有据此宣称近似误差已经单独评估。
5. Lindgren, F., Rue, H., & Lindström, J. (2011). **An explicit link between Gaussian fields and Gaussian Markov random fields: the stochastic partial differential equation approach.** *Journal of the Royal Statistical Society: Series B*.
   [作者机构提供的全文](https://joeid.folk.ntnu.no/StatGr/Lindgren_etal.pdf)。
   对应空间场与稀疏数值表示的背景。项目的球面网格、坐标、投影和具体先验应按第二篇与当前实现理解，不能只凭“SPDE”一词推断其所有配置。
### 研究助手

本节提供语言模型结合信息读取与行动的背景阅读。Grammosaic 的上下文、工具和动作接续由第三篇及其源码说明。

专题阅读见[科研 Agent 与 Grammosaic Harness 设计研究](../research/agent-harness.md)
及[配套 BibTeX](../research/agent-harness.bib)。报告比较科研 Agent、Codex／DSH 和
DeepSeek 官方接口，并结合真实连续对话分析上下文与反馈问题；其中设计提案需放到[完整研究需求](../design/requirements.md)中共同讨论，不替代第三篇的当前行为说明，也不构成已确定的开发安排。

报告第 3.6、3.11 节已依据 [Biomni／Science 正式论文](https://doi.org/10.1126/science.adz4351)和
[CellVoyager／Nature Methods 正式论文](https://doi.org/10.1038/s41592-026-03029-6)及补充材料，
细化专业环境、上下文、执行观察与人工修订机制。Biomni 的工具结果可见性、CellVoyager 的既有分析与当前轨迹分工，
为项目的设计提供具体参照；CellBench 评价分析方案预测，不能用其得分表示完整科研执行成功率。
正式来源、修订说明和评价分母集中在专题报告维护。

6. Yao, S., et al. (2023). **ReAct: Synergizing Reasoning and Acting in Language Models.** *ICLR 2023*.
   [作者论文](https://arxiv.org/abs/2210.03629)。
   作为模型结合外部行动与信息读取的背景阅读。Grammosaic 的任务宿主、技能装配、工具调用与建议接续以第三篇源码路径为准；本手册不声称完整复现 ReAct 实验或其效果。

以上是当前章节的起始书目，不是完整文献综述。类型学比较概念、具体测量、区域资源、谱系树、
可视分析和人机协作评价仍需在形成论文论证时补充针对性的原文阅读。
关于本系统的“降低研究负担”“提高发现质量”等效果，目前只能提出研究目标，尚无用户研究支持。
固定来源的实际版本和变量级文献应优先从来源记录读取，不用本书目覆盖。

### 预测检查、信息量与交互设计补充阅读

本组资料帮助理解预测检查、信息等效和渐进呈现等概念，供进一步阅读。项目具体计算和界面设计仍应结合其实际条件解释。

7. Stan Development Team. **Posterior and Prior Predictive Checks.** *Stan User’s Guide*.
   [官方说明](https://mc-stan.org/docs/stan-users-guide/posterior-predictive-checks.html)。
   支持第二篇区分先验与后验预测的基本解释；项目现行语言级生成有明确设定，不由该文档直接推出。
8. Lin, X., Pittman, J., & Clarke, B. (2007). **Information Conversion, Effective Samples, and Parameter Size.** *IEEE Transactions on Information Theory*, 53(12), 4438–4456.
   [原文入口](https://pmc.ncbi.nlm.nih.gov/articles/PMC2600563/)。
   为依赖资料相对于独立参考的信息等效提供背景；不是当前 INLA 对比级 ESS 的现成计算规范。
9. Nielsen, J. (2006). **Progressive Disclosure.** Nielsen Norman Group.
    [原文](https://www.nngroup.com/articles/progressive-disclosure/)。用于区分主要内容与按需细节，不等于要求科研过程使用线性向导。
10. Nielsen Norman Group. **Proximity Principle in Visual Design.**
    [原文](https://www.nngroup.com/articles/gestalt-proximity/)。用于解释相关控件的空间归属，项目具体布局仍需实际使用审阅。
11. IBM Carbon Design System. **Data Visualization Overview.**
    [官方入口](https://www.carbondesignsystem.com/building-blocks/data-visualization/overview)。作为经典组件与可视表达参考，不要求整体替换现有前端技术栈。
12. **Counterfactual Comparisons.** *Model to Meaning*.
    [作者维护的在线章节](https://marginaleffects.com/chapters/comparisons.html)。用于理解在明确参考数据上计算预测比较并汇总；本项目采用的语言内聚合及样本解释另见第二篇 7.19，计算条件比较本身不建立因果识别。
13. Stan Development Team. **Posterior Predictive Sampling.** *Stan User’s Guide*.
    [官方说明](https://mc-stan.org/docs/stan-users-guide/posterior-prediction.html)。用于区分后验函数变换、事件概率与新观察的预测随机性；Grammosaic 的概率输出从实际保存的联合后验材料计算，数值执行仍使用当前 INLA 方法。

以上补充针对当前文稿的解释需要；没有开展系统性文献综述，也不把设计指南的普遍建议当作本项目用户研究结果。


## 附录 A　术语、单位与符号

本附录统一研究对象、观察单位与数学符号，并指出容易混淆的含义。尤其区分语言聚合权重、实际语言数与结果中的近似 ESS。

| 术语／符号 | 本手册中的含义 | 易混之处 |
|---|---|---|
| 研究 | 保存问题、选择、讨论、输入和结果联系的工作对象 | 不等同于一次拟合 |
| 原语言记录 l | 语言源中参与连接和建模的记录 | 不直接代表独立语言学抽样单位 |
| 社会贡献 s | 与某语言相联系并进入共同样本的社会记录贡献 | 不把每条贡献当作独立语言 |
| Y_l | 当前语言侧二值响应 | 事件及对照编码必须明确 |
| X_lsj | 第 j 个社会侧预测变量的实际分析表示 | 原编码与分析值分开 |
| n_l | 语言 l 在最终共同样本中的有效社会贡献数 | 随实际 X 组合与缺失情况变化 |
| w_ls=1/n_l | 现行模型语言内线性预测量的聚合权重 | 现行语言响应权重为 1；不是抽样接入概率的倒数 |
| 共同样本 | 满足所选测量、表示、范围和实际模型输入要求的记录 | 宽表全部行数不是模型样本量 |
| η_ls | 线性预测量，即模型的 log-odds | 不是概率 |
| p_l | logistic(Σ_s w_ls η_ls)，现行模型的语言事件概率 | 与先将各贡献概率求平均不同 |
| α | 全局截距 | 类别零和与连续中心点下的基线，不是人口平均概率 |
| b_jk | 第 j 个类别变量第 k 类的效应 | 当前同块参数具有零和约束及联合先验 |
| index variables | 用类别索引选择相应参数的表示方法 | 本身不指定独立、中心化或平滑先验 |
| ordinal | 有顺序类别 | 当前保留顺序但不假定等距、单调或相邻平滑 |
| β_j | 连续项斜率 | 必须结合单位、变换和 amount 解释 |
| BM | 由谱系树构建的 Brownian motion 依赖项 | 不是自动的因果控制 |
| SPDE | 空间场的稀疏数值表示 | 网格顶点不等于观察数量 |
| Δ | 已定义方向的 log-odds 线性对比 | 正负取决于分子／分母及增量方向 |
| OR=exp(Δ) | 同一对比的优势比 | 不是风险比或概率差 |
| 平均概率 p̄(x) | 在指定 X 条件下对本次实际语言等权平均的模型概率，见第二篇 7.19 | 已实现；保留其他条件与原依赖背景，不是原资料频率 |
| Δ_p(a→b) | p̄(b)−p̄(a)，100Δ_p 为百分点差 | 联合后验中逐次求差；不是 log-odds 对比 Δ 或 OR |
| q025、q975 | 保存分布的 2.5% 与 97.5% 分位数 | 不可将不同对比的分位数拼接 |
| 内容 ID | 某份准备、输入或结果内容的身份 | 不是账户所有权凭证 |
| 应用句柄 | 研究拥有的准备、输入任务、运行和结果标识 | 不替换原数值内容身份 |
| 焦点 | 本轮研究对话或视图正在指向的对象 | 改变观看焦点不自动重跑模型 |
| 先验预测 | 按先验及指定生成机制得到资料情形 | 不使用拟合后的参数分布 |
| 后验预测 | 按后验及指定生成机制得到资料情形 | 不自动证明校准或泛化能力 |
| ESS | 结果中按目标报告的条件局部近似信息等效量 | 不是原语言数或 MCMC 抽样精度的别名 |
| 工具 | 可实际执行的有类型能力接口 | 不是自然语言建议本身 |
| 技能 | 对任务选择、读取和解释的短指导 | 不能保证模型绝不误述 |
| locator／pointer | 来源对象位置／对象内的相对路径 | 必须读取真实返回值，不能猜根路径 |

### 样本数量如何阅读

宽表行数、有效语言数、社会贡献数与实际模型语言数描述不同层面。一个语言可对应多个社会，最终贡献按语言内 1/n 汇总，但聚合权重和不等于依赖结构下的 ESS。近似 ESS 的定义与限制见第二篇 7.11。

K 个类别产生的 K(K−1) 个有方向对比不是相互独立的新研究。改变展示参照只是选择原对比；改变 X、表示或共同样本则形成不同输入。

## 附录 B　当前方法参数与读数

精确契约在[加性关系 v3](../implementation/data-modeling/additive-relationship-v3.md)，推导和实现见第二篇。
下面是已采纳的起始设置。实际运行以保存规格为准，不能把起始值覆盖到旧结果上。

| 项目 | 当前起始含义 | 阅读时注意 |
|---|---|---|
| Y | 二值，明确事件及对照 | 未实现任意 Y 模型族自动选择 |
| 固定部分 | 多 X 加性主效应 | 没有自动生成交互或非线性项 |
| 截距 | α ~ Normal(0, 1.5²) | 1.5 是 SD；不同代码接口可能以 precision 表达 |
| 类别块 | 等权零和；两两差异 SD d=1 | τ=d/√2，Cov(b)=τ²(I−11′/K) |
| 类别块之间 | 先验独立 | 增加 X 会扩大总线性预测量的先验变动 |
| 连续斜率 | 独立 Normal(0,1²) | 一个 amount 的科学单位必须明确 |
| 连续尺度 | 明确自然尺度，或最终共同样本语言等权总体 SD | 尺度和中心值随输入保存 |
| ordinal | 自由类别效应，保留排序 | 顺序没有进入平滑先验 |
| 聚合权重 | 最终共同样本中每语言各社会条件 1/n_l | 用于平均线性预测量，不做语系或区域平衡修正 |
| BM／SPDE | 当前方法中指定的依赖结构及超参数 | 数值取保存规格；不能从界面示意图反推 |
| 当前正式读数 | 概率、概率差、连续曲线及 log-odds／OR，中位数及 95% 等尾后验区间 | 各估计层次按实际支持和保存值读取；不自动变成因果效应 |

## 附录 C　实现与领域文档索引

本附录按开发问题列出源码和领域契约入口。手册解释机制，精确类型、工具 schema 和接口字段在对应实现中维护。

| 想理解的内容 | 入口 | 与正文关系 |
|---|---|---|
| 当前总体行为与开发分工 | [开发指南](../README.md) | 第一篇的简明开发入口 |
| 源、变量、连接与样本 | [数据与建模](../implementation/data-modeling/README.md)、[data 源码](../../grammosaic/data/) | 第二篇第 4—5 章 |
| 单宽表与样本标签 | [单宽表契约](../implementation/data-modeling/analysis-wide.md) | 第二篇区分资料候选与实际样本 |
| 实际模型与读取接口 | [v3 方法](../implementation/data-modeling/additive-relationship-v3.md)、[消费契约](../implementation/data-modeling/additive-relationship-v3.md)、[modeling 源码](../../grammosaic/modeling/) | 第二篇第 6—7 章 |
| 应用保存和执行事务 | [关系应用](../implementation/app/relationships.md)、[app 源码](../../grammosaic/app/) | 第一篇对象链和一次开始 |
| 工具、技能与消息接续 | [助手](../implementation/assistant/README.md)、[assistant 源码](../../grammosaic/assistant/) | 第三篇 |
| 当前文献资料读取 | [知识库](../../../research-literature/docs/reading.md)、[literature 源码](../../../research-literature/research_literature) | 第三篇文献路线 |
| 桌面组件和 API 客户端 | [前端](../implementation/frontend/README.md)、[前端源码](../../frontend/src/) | 第四篇 |
| 设计目的与视觉语义 | [设计](../design/README.md) | 第四篇的领域补充 |
| 当前可用性及不足 | [状态](../status.md)、[问题](../status.md) | 供审阅时判断实现边界 |

本手册解释主要机制，完整工具 schema 和字段列表继续在领域维护处更新。
普通 coding task 只读取相关章节和代码，不需要把全书放进每轮上下文。

## 附录 D　从审阅问题定位章节

本附录将常见审阅问题映射到章节，帮助读者按方法、助手或交互兴趣阅读。各入口可独立使用，不要求按固定顺序完成审阅。

| 你想判断的问题 | 先读什么 | 可据此提出的意见 |
|---|---|---|
| 系统到底怎样帮助一项研究？ | 第一篇 2.7、第三篇 10.7 | 用户选择、助手行动和界面转场是否自然 |
| 语言与社会这样连接是否合理？ | 第二篇第 4—5 章 | 观察单位、对应、时期和缺失的科学假设 |
| 权重和先验是否表达我的研究意图？ | 第二篇 5.7—5.8、6.2—6.9 | 估计目标、类别对称性和连续尺度 |
| 怎样判断设定与资料是否相容？ | 第二篇 7.8—7.10 | 生成单位、固定条件和希望比较的统计量 |
| ESS 到底在说明什么？ | 第二篇 7.11 | 对比、独立参照和先验信息处理 |
| 图形能否帮助我发现缺口？ | 第四篇 12.11—12.12 | 地图／树聚合、分母、未知对象与联动 |
| 页面是否轻松可读？ | 第四篇 11.11—11.12 | 主次、控件、空间及按需细节 |

这些入口供自由审阅，不构成必须逐项填写的检查单。
后续领域实现完成后，由统筹本人将对应设计改写为实际行为，补真实输出或截图，并保留限制。
代码接口的内部变化只更新相关实现索引；不因每次小修重复写整章或积累逐日流水账。
