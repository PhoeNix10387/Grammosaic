# 专题讨论文献与证据索引

本页按研究问题记录可供论文引用的依据。用反引号中的引用键在 [BibTeX 书目](discussion-references.bib)中查找完整条目。专题 01–03 见[样本与科学推断](sample-analysis.md)，专题 04 见[研究知识的积累](archive/research-knowledge.md)，专题 05–06 见[自主科研助手](archive/autonomous-research.md)。本页的专题号沿用本轮审阅议程，与早期系统重构的编号独立。

## 记录方式

每次讨论同步记录发布日期或版本、可定位的出处、它支持的命题和限制。沿用已有书目时复用引用键。引用数据时另记实际版本、变量、单位、编码和排除条件。仅见于数据库的引文标为转引，未核对原文前不据此引述原作者。证据有冲突时保留差异及采用理由。

引用时区分三类材料。外部研究支撑方法或已有发现。项目复算的数字须注明数据版本、分析设计和可复核记录。研究者采纳的设计及暂缓的方向见各专题决定。项目复算和设计选择均不得直接归给所引作者。此后其他主题也依此追加。

## 公共数据与版本

### 当前公共资料

2026 年 12 月 28 日更新。[来源清单](../../../research-data/research_data/preprocessing/public_sources.json)记录六库的固定提交与校验值。以下列出此次变动的资料。Grambank、AUTOTYP 和 EDGE 的提交未变。复核旧结果时，应先按该次研究保存的版本与原值确认编码含义。

| 资料与引用键 | 对分析的影响 |
|---|---|
| [D-PLACE v3.3.0](https://doi.org/10.5281/zenodo.18229037) `DPlace330`，含 [EA v3.3](https://doi.org/10.5281/zenodo.17984267) `DPlaceEA33` 和 [SCCS v3.3](https://doi.org/10.5281/zenodo.18223072) `DPlaceSCCS33` | [组成清单](https://github.com/D-PLACE/dplace-cldf/blob/6c2008c187a297d1955b41d8ae80d8e31d404f6c/etc/contributions.csv)确认了两个社会资料集的版本。逐项对照下表中的旧快照，EA012 有 37 条由 11 改为 9，107 条由 12 改为 10。EA011 另有 144 条变动。两个变量区分婚后不同阶段，须分别读取定义。 |
| [WALS CLDF v2020.6](https://github.com/cldf-datasets/wals/releases/tag/v2020.6) `WALScldf20206` | 76,475 条观察和 152 章原文与下表所用版本相同。[勘误](https://github.com/cldf-datasets/wals/blob/v2020.6/ERRATA.md)提供进一步核查依据。 |
| [Glottolog v5.4](https://doi.org/10.5281/zenodo.24100665) `Glottolog54` | 新版有 27,275 个节点。重建关联后，逐条比对 10,782 个来源对象的参照与纳入状态、5,198 条语言与社会的对应决定，均与更新前相同。这一核对只涉及本项目使用的关系。 |

### 前期复算所用资料

2026 年 12 月 22 日核对。快照链接指向计算所依据的提交。归档号供引用，不能仅凭版本名推定快照与归档逐字节相同。

| 资料与引用键 | 所用范围与复核入口 |
|---|---|
| [Kirby 等，2016](https://doi.org/10.1371/journal.pone.0158391) `Kirby2016`，聚合库 [v3.3.0](https://doi.org/10.5281/zenodo.18229037) `DPlace330` | D-PLACE 的社会、文化与语言资料。实际用[聚合库快照](https://github.com/D-PLACE/dplace-cldf/tree/d82fbb6e955d3b33317b80ddc49455fe8a8b1b68/cldf)的 societies、variables、codes 和 data 四表。 |
| [民族志地图集 v3.2.1](https://doi.org/10.5281/zenodo.17602181) `DPlaceEA321`，Gray（1999）`Gray1999` | 版本取自该快照的[组成数据清单](https://github.com/D-PLACE/dplace-cldf/blob/d82fbb6e955d3b33317b80ddc49455fe8a8b1b68/etc/contributions.csv)。EA043 注明采用 Gray 的派生编码。Gray 的文章题录经[作者书目](https://uwm.edu/anthropology/wp-content/uploads/sites/204/2015/01/gray_cv.pdf#page=2)核对，变量说明以数据库为准。[在线数据说明](https://d-place.org/contributions/EA)列出的 v3.3 与本次采用版本有别。 |
| [Skirgård 等，2023](https://doi.org/10.1126/sciadv.adg6175) `Skirgaard2023`，Grambank [v1.0.3](https://doi.org/10.5281/zenodo.7844558) `GrambankArchive` | [快照](https://github.com/grambank/grambank/tree/37f73da55cf8b426c82383f46a972bc59ce6cf76/cldf)的 values、languages 与 sources.bib。逐条核对变体、编码注记与页码，勿把数据库全覆盖视为单项测量覆盖。 |
| [WALS Online v2020.5](https://doi.org/10.5281/zenodo.21389919) `WALSarchive` | [快照](https://github.com/cldf-datasets/wals/tree/f97440d6edbaed0097d1bd307a5a20ea3f09e271/cldf)用于取数。各章作者负责具体分类，单章另引。 |
| [Glottolog 5.3](https://doi.org/10.5281/zenodo.18840935) `Glottolog53`，[AUTOTYP v1.1.1](https://doi.org/10.5281/zenodo.7976754) `Autotyp2023` | [语言分类快照](https://github.com/glottolog/glottolog/tree/8fdbc6f1347328f0bdb3333f7cf8a6fffe586ced)用于层级对应。地区划分按[项目地理参照](../../../research-data/docs/geographic-areas.md)，AUTOTYP 实际使用[默认分支的固定快照](https://github.com/autotyp/autotyp-data/tree/a8f294f4810ed882ae6dbffa4e5490e3bafa041e)。正式版书目只作资料出处。EA 遮盖试验另用社会表自带的 region 列。 |
| [Bouckaert 等，预印本第 2 版](https://doi.org/10.31235/osf.io/f8tr6_v2) `Bouckaert2026` | 谱系输入为 [EDGE v2.0.0](https://github.com/rbouckaert/global-language-tree-pipeline/releases/tag/v2.0.0) 中的 global-language-summary-tree-relabelled_cartoonised.tree.gz。单棵汇总树的试算未传播不同可能树之间的不确定性。 |

## 专题 01　语言与社会的对应

[回到决定与算例](sample-analysis.md#样本方法专题-01语言与社会的对应)。一项语言观测可能同时涉及多个社会，也可能只能对应其中一个。两类问题需要不同的证据。

| 引用依据 | 支持的论点与限度 |
|---|---|
| [Tranmer、Steel 与 Browne，2014](https://doi.org/10.1111/rssa.12021) `Tranmer2014` | 多重成员归属模型可表达多个群体对一次观测的共同贡献。不能据此确定某语言实际受哪些社会影响，或为等分权重提供经验概率。 |
| [Sadinle，2018](https://doi.org/10.1214/18-AOAS1178) `Sadinle2018` | 记录连接的不确定性可以传至后续估计。原研究估计人口规模。枚举语言与社会的可行对应是本项目借鉴，须另证候选集合和概率。 |
| [Helmbrecht，WALS 第 45 章](https://wals.info/chapter/45) `Helmbrecht2013`，[Grambank GB415](https://grambank.clld.org/parameters/GB415) | 礼貌区分的语言形式、分类与语用范围要分别核查。两库的编码方案不可直接互换。 |

**原始描写的定位。** 以下页码来自 Grambank 的 GB415 引文，均为转引，尚未逐页复核原书。

| 观测 | 原书与页码 | 对应问题 |
|---|---|---|
| English，stan1293 | Huddleston 与 Pullum（2002）`HuddlestonPullum2002`，第 426、1465 页 | 对照 EA 的 Cf1、Cf3 记录与变体备注。英语这一条观测不能自动覆盖两个社会的具体用法。 |
| Urali Irula，irul1244 | Lal（1991）`Lal1991`，第 212 页 | 与下行同属一个更高语言层级，先核对资料范围和判准。 |
| Mele Nadu Irula，mele1247，Kasaba，nort2701 | Zvelebil `Zvelebil1973`，第 19–20 页。书目合列 1973、1979、1982 年，分卷待核。 | 两条编码共享出处。不可用条目数代表独立材料数。 |
| Shoshoni，shos1248 | Crum 与 Dayley（1993）`CrumDayley1993`，第 17 页 | GB415 注明由 HG59 转码。对应多个社会时保留原始测量身份。 |

## 专题 02　谱系、空间与接触

[回到设计与收尾结论](sample-analysis.md#样本方法专题-02谱系空间与语言接触)。筛选直接对照、改变权重、在同一样本中改变依赖假设，分别回答不同的问题。

| 引用依据 | 支持的论点与限度 |
|---|---|
| [Guzmán Naranjo 与 Becker，2022](https://doi.org/10.1515/lingty-2021-0002) `GuzmanNaranjo2022`，[Becker 与 Guzmán Naranjo，2025](https://doi.org/10.1515/lingty-2023-0076) `Becker2025` | 类型学中同时处理地理和谱系依赖的实例，以及分析设定改变时的复核。没有一种依赖结构对所有问题都合适。 |
| [Felsenstein，1985](https://doi.org/10.1086/284325) `Felsenstein1985`，[Lindgren 等，2011](https://doi.org/10.1111/j.1467-9868.2011.00777.x) `Lindgren2011` | 共同演化历史下的非独立性，以及以随机偏微分方程表示一类空间随机场。前者来自生物比较方法，后者是空间表示方法，采用条件需在语言资料上另证。 |
| [Rue 等，2009](https://doi.org/10.1111/j.1467-9868.2008.00700.x) `Rue2009`，[Fuglstad 等，2019](https://doi.org/10.1080/01621459.2017.1415907) `Fuglstad2019` | 分别对应潜在高斯模型的近似推断与空间随机场的先验。区分推断算法、模型结构和先验选择。 |
| [Roberts 等，2017](https://doi.org/10.1111/ecog.02881) `Roberts2017` | 训练与验证资料存在谱系、空间等依赖时，划分方式应与预测任务对应。整地区留出考察跨地区迁移。 |
| [Stassen，第 63 章](https://wals.info/chapter/63) `Stassen2013`，[Haspelmath，第 64 章](https://wals.info/chapter/64) `Haspelmath2013` | 63A 比较名词短语并列标记和伴随标记。64A 第一类包含大体相同的情形，涉及动词性成分与分句。复算保留 64A 第三类为非事件，另查[查莫罗语条目](https://wals.info/valuesets/64A-cha)。 |
| [Di Garbo 与 Napoleão de Souza，2023，表 6](https://doi.org/10.1515/lingty-2022-0005) `DiGarbo2023`，[Dryer，第 37 章](https://wals.info/chapter/37) `Dryer2013` | 三语言对照要求现象定义一致。表中的定冠词位置与 WALS 37A 涉及的形态地位有别，见[马其顿语条目](https://wals.info/valuesets/37A-mcd)。 |

### 接触资料的覆盖核查

2026 年 12 月 22 日。本项目在 WALS 63A 与 64A 的 91 种共同语言上复算，其中 90 种有 Glottocode。只在两端都能用非空编码精确对上时计入。下列数字来自项目重合检查，各库总体规模和调查单位不同，结果不能相加，也不能据此推断语言之间没有接触。

| 原始资料与版本 | 样本内匹配 | 计数方式 |
|---|---:|---|
| [Kashima 等，2025](https://doi.org/10.1038/s41597-025-06192-1) `Kashima2025`，[GramAdapt v1.2](https://doi.org/10.5281/zenodo.15196305) `GramAdapt12` | 0 对 | 共 34 对社群、35 个时期记录。保留社群身份，合并同一对的时期。32 对两端均未匹配，2 对仅一端匹配。 |
| [Seifart 与 Gardani，AfBo v2.0.3](https://doi.org/10.5281/zenodo.22977923) `AfBo203` | 11 项 | 按借入、借出双方的词缀借用案例计数，每个案例可以含多个词缀。 |
| [Haspelmath 与 Tadmor，WOLD](https://wold.clld.org/) `WOLD2009`，[CLDF v4.2](https://doi.org/10.5281/zenodo.21415389) `WoldCLDF42` | 28 对 | 仅取明确借入、唯一直接来源且来源确定的词。按不同的来源与接收 Glottocode 有序对去重。 |
| [Grossman 等，2020](https://aclanthology.org/2020.lrec-1.654/) `Grossman2020`，[SegBo CLDF v1.1](https://github.com/cldf-datasets/segbo/releases/tag/v1.1) `SegBoCLDF11` | 12 对 | 仅取单一可识别来源的语音借用，按不同的来源与接收 Glottocode 有序对去重。 |

WOLD 的 forms、languages、borrowings 三表与归档统一换行后逐字节相同。SegBo 的 languages、values 两表与 CLDF v1.1 对应表一致。可核查的个案线索有 [Vajda 与 Nefedov 的 Ket 词表](https://wold.clld.org/vocabulary/18) `VajdaNefedov2009` 的 Ket-17-51-2、Ket-17-51-3，以及 [Nefedov（2015）](https://www.lotpublications.nl/Documents/408_fulltext.pdf#page=119) `Nefedov2015` 第 4.2.2 节、例 4.33 和 4.36。借入形式的记录与并列用法的描写可作为不同证据，不能直接确定结构变化的原因。

## 专题 03　缺失补全与科学推断

[回到决定与案例](sample-analysis.md#样本方法专题-03缺失补全与科学推断)。2026 年 12 月 22 日确认以恢复科学推断为主要目标，助手可主动试验社会侧方案，语言侧暂缓插补。自动化范围属于项目决策。

### 确定比较的对象

| 引用依据 | 支持的论点与限度 |
|---|---|
| [Dow 与 Eff，2009](https://journals.sagepub.com/doi/10.1177/1069397109333362) `DowEff2009` | 跨文化研究对缺失资料进行多重插补已有先例。论文需另外检验助手挑选的辅助资料能否改善特定推断。 |
| [Rubin，1976](https://doi.org/10.1093/biomet/63.3.581) `Rubin1976`，[Molenberghs 等，2008](https://doi.org/10.1111/j.1467-9868.2007.00640.x) `Molenberghs2008` | 明确缺失机制及可忽略条件。不同缺失机制可以对已观测资料给出同样的拟合。人为遮盖下成功不能识别实际缺失机制。 |
| [Manski，2005](https://doi.org/10.1016/j.ijar.2004.10.006) `Manski2005` | 缺失资料下可以先求可能范围，再检视额外假设缩小了多少范围。EA 的上下界是本项目在固定分组下推导的有限样本极值。 |
| [von Hippel，2007](https://arxiv.org/abs/1605.01095) `VonHippel2007`，[Bartlett 等，2015](https://pmc.ncbi.nlm.nih.gov/articles/PMC4513015/) `Bartlett2015` | 前者讨论回归中结局缺失的处理，后者讨论协变量插补与实质分析模型的相容性。结局、解释变量和分组信息缺失的任务须区分。两文均未给出本案例中一概纳入或排除世系的规则。 |

### 评价预测、估计与不确定性

| 引用依据 | 支持的论点与限度 |
|---|---|
| [Oberman 与 Vink，2024](https://onlinelibrary.wiley.com/doi/full/10.1002/bimj.202200107) `ObermanVink2024`，[Morris、White 与 Crowther，2019](https://onlinelibrary.wiley.com/doi/full/10.1002/sim.8086) `Morris2019` | 按目的设计插补评价。模拟先定义目标、数据生成过程、待估量、比较方法和评价指标，并报告重复试验本身的随机误差。 |
| [Gneiting 与 Raftery，2007](https://doi.org/10.1198/016214506000001437) `Gneiting2007` | 概率预测评分可评价逐项预测。在二分类中，本项目原检验按两类平方误差求和，等于只取事件一类的 Brier 分数的两倍。不能单凭此分数判断比例差是否保真。 |
| [Andridge 与 Little，2010](https://doi.org/10.1111/j.1751-5823.2010.00103.x) `AndridgeLittle2010`，[Seaman 与 White，2013](https://doi.org/10.1177/0962280210395740) `Seaman2013` | 分别供参考有记录的相似个体怎样用作填补依据、观测概率加权及其适用假设。本轮的简单加权直接使用已知世系组规模，没有估计个体观测概率。 |
| [Rubin，1981](https://doi.org/10.1214/aos/1176345338) `Rubin1981`，[Rubin，1987](https://doi.org/10.1002/9780470316696) `Rubin1987` | 前者为随机赋予观测权重提供依据，后者讨论多重插补后的估计和方差合并。随机生成多份完整表并核对点估计，尚不足以证明区间有标称覆盖率。 |

### 语言侧的文献边界

- [Graff 等，2025](https://pmc.ncbi.nlm.nih.gov/articles/PMC11742702/) `Graff2025`，Densification 一节与图 9，[GBI、TLI 归档](https://doi.org/10.5281/zenodo.14606326) `Graff2025Archive`。提高数据密度的步骤筛选语言与特征。此前将其描述为可直接回填 WALS 或 Grambank 的预测值，依据不足，现予更正。
- [Bjerva 等，2020](https://aclanthology.org/2020.sigtyp-1.1/) `Bjerva2020` 和 [Jäger，2020](https://aclanthology.org/2020.sigtyp-1.5/) `Jaeger2020` 分别提供类型特征预测任务和借助谱系推断的实例。可供以后讨论预测验证与参照特征选择。未据此在语言侧实施填补。

### 土地继承案例的原始依据

按公共数据表中的 `DPlace330` 和 `DPlaceEA321` 快照核对。EA043 第 3 类为母系，其他六类已知世系构成比较组。[EA043 定义](https://d-place.org/parameters/EA043)由 EA017、EA019、EA021 派生。三者不能当作独立于世系的新证据。[EA074 定义](https://d-place.org/parameters/EA074)限于男性土地财产权的传承，排除寡妇的特定权利。第 2、3 类循母系传承，第 4–7 类为其他路径。第 1 类明确没有个人土地权或相应继承规则，NA 表示资料缺失。网页转述了 Murdock 对分类可靠性的保留意见，尚未据 1963 年原件核对，论文应引用变量注记并说明其限度。

原表 `data.csv` 中，Ag18 的 ea-94496 注明根据世系推定传承规则。Cd11 的 ea-23747 与 ea-54731 注明母系世系判定借助了继承和继任材料，另查 ea-94752。两处可能的循环方向相反。明确剔除前者，另剔除后者核查敏感性。未发现注释的记录也不能据此保证材料相互独立。检验用的五项辅助资料为 EA004、EA005、EA028、EA030、EA054。本项目的复算结果只适用于[讨论案例的分母及遮盖设计](sample-analysis.md#样本方法专题-03缺失补全与科学推断)，不代表原数据编者的结论。

## 第一阶段的跨专题方法依据

2026 年 12 月 22 日。以下是[迭代计划](sample-analysis.md#第一阶段迭代方案)中几项交叉设计的依据。各批次的范围、验收数值和例题均由项目决定。在系统内引用时，沿用[统计方法书目](../../../research-methods/src/research_methods/method_references.json)已有的方法身份；论文的引用键不代替运行时的方法标识。

| 计划中的问题 | 可引用的依据 | 用途与限制 |
|---|---|---|
| 语言之间的差异能否说明语言内部差异 | [van de Pol 与 Wright，2009](https://doi.org/10.1016/j.anbehav.2008.11.006) `VanDePolWright2009` | 分解重复观测内与观测间的变异。原文为动物行为研究。应用于语言内部差异时，必须先有独立描写的变体或社群观测，共享一个语言编码的多条对应无法提供这种信息。 |
| 平衡抽取与总体比例的关系 | [Miestamo、Bakker 与 Arppe，2016](https://doi.org/10.1515/lingty-2016-0006) `Miestamo2016` | 语言类型学中为覆盖多样性而设计样本。使用语系和地区配额检验稳定性时，仍需另证对目标总体的代表性。 |
| 下一条原文值不值得查 | [Jackson 等，2019](https://pmc.ncbi.nlm.nih.gov/articles/PMC7034331/) `Jackson2019` | 在明确概率与损失函数的前提下衡量补充资料的价值。原文研究贝叶斯证据综合。项目中只枚举可能答案时，能报告范围如何变化，无法据此计算期望收益。 |
| 选辅助量、选算法和打分能否使用同一批答案 | [Varma 与 Simon，2006](https://link.springer.com/article/10.1186/1471-2105-7-91) `VarmaSimon2006`，[Kapoor 与 Narayanan，2023](https://doi.org/10.1016/j.patter.2023.100804) `KapoorNarayanan2023` | 把基于取值的选择放进训练过程，独立评价整套程序。共享原件、别名、对话、检索和代码文件属于本项目另需核查的信息路径。公共资料曾被模型见过的可能性仍然存在。 |
| 同时有多种配法和多份补全时怎样表达不确定性 | [Siddique、Harel 与 Crespi，2012，3.3–3.4 节](https://pmc.ncbi.nlm.nih.gov/articles/PMC3596844/) `Siddique2012` | 多模型插补中区分模型间和模型内变异。原文讨论连续数据与临床研究。此处借鉴分层记录的思路，不能由此给任意候选配法赋予概率，也不能将该合并公式直接套到语言与社会的对应上。 |

## 第一阶段独立验收的资料与方法

以下来源对应[独立复核](sample-inference-validation.md)。比较数字均为项目计算，查询网页时须区分在线版本和实际冻结版本。

| 核查对象 | 资料位置与证据范围 |
|---|---|
| 包容式与婚姻规则 | [GB028](https://grambank.clld.org/parameters/GB028) 包括明确表示听话人参与的人称标记。[EA015](https://d-place.org/parameters/EA015) 第 1 类与第 4、5 类区分社区婚姻倾向，不能换算为实际婚姻中跨社区的比例。参见上文 Grambank 和 EA 的快照。 |
| 同一语言对应两条社会编码 | [Cb8](https://d-place.org/society/Cb8) 的 ea-18559 与 [Cb24](https://d-place.org/society/Cb24) 的 ea-18548 引用 `Stenning1959`。GB028-nige1253 引 `Arnott1970` 第 183 页。见[该书导言](https://webpulaaku.site/defte/dwarnott/nominal-verbal-systems-fula/general-introduction.html)。此处引用到相关页的依据来自数据库。未据原书逐段核定两地两时期的婚姻或语法事实。 |
| 政治层级和至上神 | [EA033](https://d-place.org/parameters/EA033) 的原始类别 1 至 5 对应社区以上 0 至 4 层。[EA034](https://d-place.org/parameters/EA034) 以第 4 类为事件，明确缺测和第 1 类分别核查。辅助量为 EA030、EA004 和 EA066。 |
| WALS 德语例证 | [Dryer，第 81 章](https://wals.info/chapter/81) `Dryer81`，第 1、3 节和例 4，另见 [81A 的德语记录](https://wals.info/valuesets/81A-ger)。无主导语序与语法限制可以同时成立。 |
| 已知与未知记录的差异 | [Sterne 等，2009](https://pmc.ncbi.nlm.nih.gov/articles/PMC2714692/) `Sterne2009` 讨论缺失机制假定及多重插补的局限。与 `Molenberghs2008`、`Roberts2017` 和 `Morris2019` 分别对应缺失机制识别、依赖结构下的检验设计及模拟评价。项目选定的遮盖比例、辅助量与算法均为具体实验条件。 |

## 研究资料解读与分析单位

2026 年 12 月 22 日核对。本节记录保留原始关系、按照研究问题决定何时归并的依据。下列研究支持两种语言学场景中的资料组织方式。助手如何推荐、如何保存决定以及何时检查输入，仍属本项目的设计选择。

| 资料与引用键 | 支持的判断及适用边界 |
|---|---|
| [Chousou-Polydouri 等，2023](https://doi.org/10.1515/ling-2022-0021) `ChousouPolydouri2023Possession`，[正文第 1368 页](https://d-nb.info/130985050X/34#page=4)及[补充资料](https://osf.io/zurd6/) | 领属类别依据名词可用的整组领属和非领属构式划分。两个语义域在同一语言出现、出现在同一类别、有关名词具有相同构式分布，是不同的命题。表 11 另区分语义类型与句法配价。类别标签不足以还原每个词的行为。 |
| [Inman 等，2024](https://doi.org/10.15398/jlm.v12i2.360) `Inman2024Alignment` | 论元标记资料可保留语境和范式，在整门语言或特定指称类型等层面归并。该方法支持在不同分析中复用底层记录。每门语言的记录量不能直接解释为使用频率或独立语言数。 |
| [Inman 等，2025](https://doi.org/10.1038/s41597-025-05169-4) `Inman2025ATLAs`，[ATLAs 2.0 数据归档](https://doi.org/10.5281/zenodo.24726259) `ATLAs2026v1` | 数据库论文与后续发布的数据分开引用。[领属模块](https://atlas.evolvinglanguage.ch/contributions/NounPoss)区分类别数、语义域、构式及配价。同名或同编号参数须按各版本的定义读取。对照语言的标签与核查可用构式需要不同的表。 |

**项目复算。** 核对 [Git 快照](https://github.com/davidainman/atlas-data/tree/736dc9bdd236474b9e89a8e47441d0b9c0ac8a72)与 [v2026.1 标签](https://github.com/davidainman/atlas-data/tree/v2026.1)的以下三份 CSV，逐文件字节一致。以下数字来自该快照的全表核对，未对用户研究作筛选，也未校验整个 Zenodo 压缩包。

- [领属类别表](https://github.com/davidainman/atlas-data/blob/736dc9bdd236474b9e89a8e47441d0b9c0ac8a72/cldf-possession/classes.csv)共 754 行。按 `dd_Semantic_Type = Inalienable` 选中 298 行，依模块的派生指标规则去除构式汇总类型为 `SUPPLETION` 的 12 行，余 286 个类别。这个筛选只用于复核相应派生指标。
- [论元标记语境](https://github.com/davidainman/atlas-data/blob/736dc9bdd236474b9e89a8e47441d0b9c0ac8a72/cldf-alignment/generic-cldf/contexts.csv)共 15,477 个唯一 `ID`，涉及 325 个不同的 `Glottocode`。按后者分组，每组行数为 3 至 757，中位数为 22。用 `Selector_ID` 对应[选择项表](https://github.com/davidainman/atlas-data/blob/736dc9bdd236474b9e89a8e47441d0b9c0ac8a72/cldf-alignment/generic-cldf/selectors.csv)的 `ID`，并核对所在语言，2,858 个选择项中有 2,856 个被这些语境引用。没有关联语境的两行不能据此认定为资料错误。

### 英语量词的两种研究口径

2026 年 12 月 27 日核对。[Gil（2013），WALS 第 55 章](https://wals.info/chapter/55) `Gil55` 第 1 节区分提供计量单位的量词和给可数名词分类的量词，地图只考察后者。第 2 节将英语列为缺少分类量词的例子。[英语记录](https://wals.info/valuesets/55A-eng)标为 Absent。[项目快照](#公共数据与版本) `WALSarchive` 的 `values.csv` 第 `55A-eng` 条记录取值为 `55A-1`，在 `codes.csv` 中对应 Absent。

[工作台讨论接续案例](workbench-research-flow.md#专题-04助手引用与讨论接续)中，研究者的原表另计度量单位。这个定义允许保留计量例证。是否可选仍取决于原表如何界定发生交替的语法条件。Gil 的英语编码适用于修订表，无法代替原表的判定。

## 专题 04　研究知识的积累

2026 年 12 月 22 日。对应第二阶段[已确认的四项决定](archive/research-knowledge.md#已确认的四项决定)及[拟议的验收方案](archive/research-knowledge.md#第二阶段综合验收)。下列资料用于区分单语描写、跨语言的分类标准、某次编码和该编码在研究中的用途。复算使用本地保存的资料版本，数字与应用中的取舍均为项目工作。三组数值用于核对既定条件下的计算和复用边界，尚未验证跨研究功能对科研工作量的影响。

### 理论与数据组织

| 文献与引用键 | 可据以讨论的命题和限制 |
|---|---|
| [Haspelmath，2010](https://doi.org/10.1353/lan.2010.0021) `Haspelmath2010Comparative`，[作者存档](https://zenodo.org/records/1303024) | 区分特定语言的描写范畴和为比较而构造的概念。同名范畴能否按同一判据编码，仍须根据资料检验。 |
| [Chousou-Polydouri 等，2023](https://doi.org/10.1515/ling-2022-0021) `ChousouPolydouri2023Possession`，[Inman 等，2024](https://doi.org/10.15398/jlm.v12i2.360) `Inman2024Alignment` | 保留类别、构式、语境的细粒度记录，可以按新问题重新归并。两项具体研究分别说明领属和论元标记，不能据此为任一资料集推定统一的分类法。 |
| [Slingerland 等，2020](https://doi.org/10.1017/ehs.2020.30) `Slingerland2020Coding` | 讨论比较文化数据库的编码依据、不确定性、专家参与和可复核性。项目中的个人保存范围与采用权限属于产品设计选择。 |
| [Forkel 等，2018](https://doi.org/10.1038/sdata.2018.205) `Forkel2018CLDF` | 跨语言数据格式（CLDF）可表达多表数据、键、列和书目引用。字段仍须按发布版本解释，文件格式合法无法保证不同版本的概念可比。 |

### 查莫罗语的连接形式

- [Stassen，第 63 章](https://wals.info/chapter/63) `Stassen2013` 与 [63A 查莫罗语条目](https://wals.info/valuesets/63A-cha)给出名词短语连接与伴随表达的关系。[Haspelmath，第 64 章](https://wals.info/chapter/64) `Haspelmath2013` 第 4 节例（8a–c）区分名词短语、动词短语和分句。例句中前两种使用 *yan*，后一种使用 *ya*。章节说明这种情况下以分句作比较，归入不同。与之对应的 [64A 数据点](https://wals.info/valuesets/64A-cha)及 `WALSarchive` 的 `64A-cha` 均为 Identity（大体相同）。同一组例句也列在数据点下。
- [Topping，1973](https://wals.info/refdb/record/Topping-1973) `Topping1973Chamorro` 第 146 页系 WALS 转引。64A 数据点与章节使用相同来源，不能累计为两次独立观察。未据原书判定是录入差错还是另一种取舍。
- 复算以两个参数共同覆盖的 91 个 WALS 语言标识为范围。算 64A 第 1 类在 63A 第 2 类中的比例，减去它在 63A 第 1 类中的比例。原表为 11/30 减 42/61（−32.19 个百分点），仅调整查莫罗语一条为 10/30 减 42/61（−35.52），仅排除它为 10/29 减 42/61（−34.37）。64A 第 3 类并置的 3 个语言标识留在第二组分母。此处检验局部选择，没有把全部语言按新判据重编。

### 两版领属资料

- 早期材料采用前次隔离核查保留的 120 个语言标识的表格，含 218 个类别。论文及[补充资料入口](https://osf.io/zurd6/)见上文。此处数字仅指实读副本，未认证它与该网址现有文件完全相同。后期材料为 `ATLAs2026v1`，引数据时同时给出实际[参数表](https://github.com/davidainman/atlas-data/blob/736dc9bdd236474b9e89a8e47441d0b9c0ac8a72/cldf-atlas/parameters.csv)、[值表](https://github.com/davidainman/atlas-data/blob/736dc9bdd236474b9e89a8e47441d0b9c0ac8a72/cldf-atlas/values.csv)及[类别表](https://github.com/davidainman/atlas-data/blob/736dc9bdd236474b9e89a8e47441d0b9c0ac8a72/cldf-possession/classes.csv)。
- 两表按 Glottocode 相交，早期 120 个标识全在后期的 325 个标识内。早期 `NounPoss-05` 问概念不可让渡类数，后期同号问混合类数，两列有 62 处数值不同。此为错误对接的对照，其余 58 处数值相同也不能据此认定两列可比。后期按题意取 `NounPoss-03`，再按各版类别表复核汇总。后期在概念不可让渡类中按上述派生规则排除 `SUPPLETION`。两版计数不同的 5 项是 Bangime、Nuu-chah-nulth（均由 1 到 2），Lomeriano-Ignaciano Chiquitano、Guató、Imonda（均由 0 到 1）。这只证明记录的计数不同。
- 对同一批 120 个标识另问亲属和身体部位两个域是否同类。用分号切分标签，亲属域合并 `kin`、`blood_kin`、`nuclear_kin`，身体部位只取 `body`。两域至少共一类的由 17 到 20，仅分列的由 6 到 7，其余无法按此条件比较。采用仅含 `kin` 的窄口径，共一类的由 16 到 19，仅分列的仍为 6 到 7。两种口径下发生变化的同为 4 项。Lomeriano-Ignaciano Chiquitano、Guató 和 Maybrat 的标签变为可认定同类，Nuu-chah-nulth 变为可认定分列。分类标签相同并不证明所有词可用的构式都相同。
- Maybrat 的 `maib1239_inalienable` 在早期写为 `kin;body,part`，后期[对应行](https://github.com/davidainman/atlas-data/blob/736dc9bdd236474b9e89a8e47441d0b9c0ac8a72/cldf-possession/classes.csv#L434)为 `kin;body;part`。名称也由 Maybrat-Karon 到 Maybrat。两版均指向同一著作第 85–86 页。[Dol，2007](https://openresearch-repository.anu.edu.au/server/api/core/bitstreams/28a03405-0577-491e-b869-6a98c3a0f453/content#page=102) `Dol2007Maybrat` 第 84–86 页，第 4.3、4.3.1 节，区分人称前缀和领属语序方面的判据，并将亲属词和身体部位词列入不可让渡名词。两版类别数均为 1。原文和后期标签支持该行的局部判读，未说明早版标点的成因。不能将这种解释推广到所有文件，或据此把概念不可让渡等同于强制领属。

**回溯性对照。** 在广义亲属域口径下，只把早版 Maybrat 这一行按同类处理，早版由 17/23 变为 18/24。将这 24 个标识逐一与后版比较，同类的 18 项与分列的 6 项均未变组。后版新增的 3 个可比标识为 Guató、Lomeriano-Ignaciano Chiquitano（同类）和 Nuu-chah-nulth（分列），共 20/27。这次局部解释参考了后版和原书，属于回溯性核查，不构成独立验证。这里的“新增”指在相同 120 个标识内达到比较条件。

### 社会层面的分类与语言词表

- [Passmore 等，2023](https://doi.org/10.1371/journal.pone.0283218) `Passmore2023Kinbank` 说明同一亲属关系可对应多个词形，以及词表的来源、变体和后续修订。实际用 [Kinbank v1.2](https://zenodo.org/records/18501543) `Kinbank2026v12` 的 [Git 快照](https://github.com/kinbank/kinbank/tree/bdf4c05ec63a8a4446741af9463fc885aafe9ed6/kinbank/cldf)及上文 `DPlace330`、`DPlaceEA321` 的 EA026、EA027。词形、语言、参数和书目四表与先前隔离试验的对应文件逐字节相同。
- EA027 将第 5、7 类合在区分组，第 3、4 类合在同称组。这是为本题选择的对照，省略了与兄弟姐妹是否同称、交表亲各分支如何区分等差别。EA026 第 1–3 类为偏好交表婚，第 4、5、9 类为其他偏好或无偏好，缺失不入分母。此量并非实际婚姻发生率。两变量的[编码表](https://github.com/D-PLACE/dplace-cldf/blob/d82fbb6e955d3b33317b80ddc49455fe8a8b1b68/cldf/codes.csv)另可核查。
- 词表对照从父亲的姐妹、母亲的兄弟、父亲的兄弟和母亲的姐妹的子女四路关系取数。依说话人和所指的性别，区分不标长幼、表亲长幼及父母同辈长幼等条件。80 个参数选中 78,393 行，按先前试验的单一出处、形式与注释筛选保留 34,472 行。要求至少一份同源记录含完整系列，对可比语境逐对检查交表路径与平表路径，比较词形集合完全相等或互不相交，要求 Form 和 Value 的结论一致且无相反资料。546 个 Glottocode 符合此规则。筛选可能舍弃真实变体，词形重合也不能证明意义完全等同。
- 按社会表原始 Glottocode 对照，两边都可分组的 141 个社会涉及 125 个不同标识。116 个社会分组一致。另 25 个的方向见下表。去掉 EA026 缺失的 15 个社会，余 126 个社会、116 个不同标识。用社会等权描述，不作独立性假设或总体推广。

| EA 分组 | 词表分组 | 社会数 | 有交表婚偏好的社会数 |
|---|---|---:|---:|
| 区分 | 区分 | 29 | 11 |
| 区分 | 同称 | 19 | 12 |
| 同称 | 区分 | 6 | 0 |
| 同称 | 同称 | 72 | 2 |

固定 126 个社会，按 EA 分类为 23/48 减 2/78，按词表为 11/35 减 14/91。两组差由 +45.35 降至 +16.04 个百分点。固定词表规则再纳入 51 个有 EA026 资料但未进入 EA 四型对比的社会（新增组 1/27 与 5/24），177 个社会的差为 12/62 减 19/115，即 +2.83 个百分点。这是按指定顺序计算的描述性分解，第一步同时改变来源、分类办法及语言记录对社会的适用假定。不能分离为某一数据库的测量误差，也未检验婚姻许可、谱系与空间条件。

**核查独立性和适用范围。** [EA 社会记录](https://github.com/D-PLACE/dplace-cldf/blob/d82fbb6e955d3b33317b80ddc49455fe8a8b1b68/cldf/societies.csv#L962-L970)中 Nunamiut（Na12，焦点年 1950）与 Tareumiut（Na2，1880）同为 `nort2944`，其上级语言标识为 `nort2943`。[Kinbank 语言表](https://github.com/kinbank/kinbank/blob/bdf4c05ec63a8a4446741af9463fc885aafe9ed6/kinbank/cldf/languages.csv#L556)在这个方言标识下仅有 Nunamiut。[EA027 的两条记录](https://github.com/D-PLACE/dplace-cldf/blob/d82fbb6e955d3b33317b80ddc49455fe8a8b1b68/cldf/data.csv#L140096-L140103)分别为第 3 类与第 5 类。记录号为 `ea-34441` 与 `ea-34448`，大文件可依编号离线定位。

- EA 对 Nunamiut 的注释指明采用 Pospisil 与 Laughlin 的判断，同时提到 Spencer 的异说。Kinbank 此处的词表也引 [Pospisil 与 Laughlin，1963](https://www.jstor.org/stable/3772818) `PospisilLaughlin1963Nunamiut`。已核书目和数据库引证，未逐页核读该文。对两库的相合不能计作两套独立田野资料。
- [Spencer，1959](https://repository.si.edu/handle/10088/15465) `Spencer1959NorthAlaska` [第 66–67 页](https://repository.si.edu/server/api/core/bitstreams/65e6f95c-1443-4102-a576-f2852e18fdac/content#page=84)涉及两个群体、局部用词差别与平表亲称谓。上述类型归属据 EA 注释转述，本次没有依该书重编任何社会。焦点年、出版年与田野调查年份分开使用。

### 名词两侧的形容词与指示词

**参照定义。** [Dryer，第 87 章](https://wals.info/chapter/87) `Dryer87` 讨论修饰性形容词与名词的次序。第 3 类没有优势次序，第 4 类只有内中心关系从句中的谓语性用法。两者都不能当作普通修饰词的前置或后置。[Dryer，第 88 章](https://wals.info/chapter/88) `Dryer88` 区分独立指示词、前后缀、名词前后同时出现及混合型。第 1、2 类可直接回答独立词次序问题。把第 3、4 类加进来后，研究对象扩展至指示形式相对于名词的位置。

**固定来源与复算。** 采用 [WALS CLDF v2020.5](https://doi.org/10.5281/zenodo.21389919) `WALSarchive`。从 `values.csv` 按 `Parameter_ID` 分开 87A、88A，以 `Language_ID` 一对一连接。从 `codes.csv` 检查各列的 `Code_ID` 和定义。87A 有 1,367 种语言，88A 有 1,225 种，并集 1,461 种，交集 1,131 种。在 88A 的 1,104 条独立词记录中，87A 未记录 79 条，无优势次序 68 条，只有内中心关系从句 5 条。三者互斥，共排除 152 条。

| 在名词两侧的位置 | 形容词前、指示形式前 | 形容词前、指示形式后 | 形容词后、指示形式前 | 形容词后、指示形式后 | 同侧 |
|---|---:|---:|---:|---:|---:|
| 两项均限第 1、2 类 | 266 | 25 | 184 | 477 | 743/952 |
| 另加的前缀和后缀 | 2 | 2 | 2 | 23 | 25/29 |
| 纳入单侧词缀 | 268 | 27 | 186 | 500 | 768/981 |

**解释范围。** 88A 的前缀共 9 条、后缀共 28 条，须再与可比较的 87A 取交集，实际增加 4 条前缀和 25 条后缀。88A 的第 5、6 类始终不归入任一侧。以上为项目在固定快照上的描述性复算，章节提供类别定义。比例没有校正谱系、地理依赖或两种语序各自的总体倾向，不能据此断言存在独立的同侧偏好。

## 专题 05　科研助手的主动程度

2026 年 12 月 23 日。下列论据用于[讨论谁推进研究、谁决定采用](archive/autonomous-research.md#专题-05助手应该主动将研究推进多远)。作者没有测试 Grammosaic 或本次模型。产品行为依据本次工作台观察。[研究者已确认的三项决定](archive/autonomous-research.md#专题-05-已确认的三项决定)是后续设计依据，实施效果仍待验证。

### 主动权与科学判断

| 原文和引用键 | 可支持的判断 | 不能据此推出的结论 |
|---|---|---|
| [Horvitz，1999，作者稿第 1–2 页，原则 2–8](https://www.erichorvitz.com/chi99horvitz.pdf) `Horvitz1999MixedInitiative` | 主动服务应考虑目标的不确定性、干预收益、打断成本以及用户随时终止的能力。 | 文中的应用是日程安排。它没有给出语言研究应自动拟合哪些模型或应在第几步询问。 |
| [Parasuraman、Sheridan 和 Wickens，2000，第 286 页](https://www.cs.uml.edu/~holly/91.550/papers/sheridan-autonomy.pdf) `ParasuramanEtAl2000Automation` | 获取信息、分析信息、选择行动、执行行动可以有不同的自动化程度。由此可分别讨论试算与正式改变研究选择的权限。 | 文中的四类功能不直接对应本项目的权限或交付类型。 |
| [Amershi 等，2019，表 1，第 3 页 G8–G11、G16](https://www.microsoft.com/en-us/research/wp-content/uploads/2019/01/Guidelines-for-Human-AI-Interaction-camera-ready.pdf#page=3) `AmershiEtAl2019Guidelines` | 用户应容易拒绝和纠正服务，目标不清时可收窄行动，行动理由和后果应当可见。 | 通用交互指南无法证明某个进度界面能提高语言学家的研究质量。 |
| [Steegen 等，2016，第 702–703 页](https://stat.columbia.edu/~gelman/research/published/multiverse_published.pdf) `SteegenEtAl2016Multiverse` | 多个有理由的数据处理选择可以产生不同的结果。呈现变化有助于识别哪些选择影响解释。 | 本次只检查指定的配对与分组选择，未枚举所有合理加工路径。选择少数有辨别力的对照是本项目的设计建议。 |

### 外婚倾向与包容式标记

**资料。** 复用[第一阶段的数据版本](#公共数据与版本) `DPlace330`、`DPlaceEA321`、`GrambankArchive` 和[原配对复算](sample-inference-validation.md)。[EA015](https://d-place.org/parameters/EA015) 第 1 类和第 4、5 类分别代表本比较的社区内婚与外婚倾向。其他类未收入本表。[GB028](https://grambank.clld.org/parameters/GB028) 的 Summary 和 Procedure 第 1 条明确允许代词或动词上的人称标记。它不能单独回答独立代词是否有两种形式。本次使用已完成两组选择且语言测量有明确值的 129 个社会，未评价全库的缺失和覆盖。

**复算。** 以社会编号为单位，外婚组有标记的比例减内婚组的比例。全表 35/80 减 20/49 为 +2.93 个百分点。两边语言代码一致时为 24/62 减 18/38，即 −8.66 个百分点。其余 29 条的单独结果为 11/18 减 2/11，即 +42.93 个百分点。两种范围涉及不同社会，不能由差值方向改变推断方言映射错误。

**组内证据。** 按上传表里的 EA 地区和语系联合分组，10 组同时有两种婚姻倾向，共 27 个社会。外婚组有标记的比例较高、相同、较低的分别为 1、7、2 组。Na3 和 Na22 共用 `west2618`，Cb8 和 Cb24 共用 `nige1253`。这两组各只有一条语言编码，组内两边按构表方式必然相等。其余 8 组有 23 个社会，分别为 1、5、2 组。不同语言代码不保证观察独立，组数也不能用作支持或反对某项假说的票数。这里使用 EA 地区，其他分析所用的宏区或地理单元不能直接替换。

## 专题 06　持续执行与研究交付

2026 年 12 月 23 日。[专题 06 的三项决定](archive/autonomous-research.md#专题-06-已确认的三项决定)已由研究者确认。主要实验方向为同一线程内连续操作，工作台掌握研究状态和交付，暂缓默认启用多个自主助手。下列研究与协议为设计和对照实验提供依据。原生执行的生产适用范围取决于[第三阶段综合验收](archive/autonomous-research.md#第三阶段综合验收)。

| 原文和引用键 | 可支持的判断 | 不能据此推出的结论 |
|---|---|---|
| [Yao 等，ICLR 2023，作者稿 v3 第 1、3 页](https://arxiv.org/pdf/2210.03629v3) `YaoEtAl2023ReAct` | ReAct 讨论如何依据行动带回的观察调整计划，在出现异常时修正后续工作。适合讨论哪些步骤值得让助手重新判断。 | 文中没有测量语言学工作台，也没有规定每次读取都要经过一次单独的模型调用。 |
| [Wang 等，ICML 2024，论文集第 50208 页摘要](https://proceedings.mlr.press/v235/wang24h.html) `WangEtAl2024CodeAct` | CodeAct 用可执行代码组合操作，并根据新的观察修改行动。可据此提出直接传递已知字段的实验假设。 | 研究使用的解释器、模型和任务不同。文中结果无法估算本项目的耗时、缓存或授权风险。 |
| [OpenAI，Codex App Server，动态工具](https://learn.chatgpt.com/docs/app-server#dynamic-tool-calls-experimental)及[执行期间追加输入与中断](https://learn.chatgpt.com/docs/app-server#interrupt-a-turn) `OpenAICodexAppServer` | 2026 年 12 月 23 日查阅。实验能力开启后可在创建线程时注册工具。执行中由客户端接收并响应工具请求。追加输入与请求中断是两种操作。 | 文档持续更新。协议未承诺追加输入自动撤销先前安排的动作，也不能代替工作台的成果登记、后台任务处置或权限检查。 |

**本机协议。** 用项目所用 Codex CLI 0.177.4 分别生成默认和启用实验功能的 JSON Schema。仅实验版本的 `ThreadStartParams` 包含 `dynamicTools`，`ThreadResumeParams` 不含此字段。工具声明可描述返回对象，客户端可按请求格式回送 `structuredContent`。重启进程后同一线程无需重新注册这两个工具。未验证更换 CLI 版本、存量线程变更工具定义或强制压缩后能否沿用。

**本项目复核。** 工作台实测复用[专题 05 的同一份材料](#外婚倾向与包容式标记)、四项独立任务及对应日志。按研究逐次核对 23 份模型回执的输入、命中与输出。浏览器用可打开数表的提示和最终答复的开头分别计时。CLI 协议小实验另有两组各四对，顺序交替。计时使用实验程序的单调时钟，用量按响应标识去重，再与线程累计值核对。中止、重启、改口与试跑单列，不进入两组中位数。每项操作都对相同数据计算，数值与公开材料独立复算一致。

**解释边界。** 实验把「先取得新引用，再按其读取」设为条件。若工作台本身能从当前对象一步得到所需证据，连用两个工具可能没有收益。仅验证了同一题的协议可行性。能否缩短真实科学研究、保留专家纠正、处理多个用户并发，以及计算中断后能否只交付一次，仍需专门对照。本机记录以 `runtime/development/assistant-execution-20261223` 为目录，由本机验收索引维护。

### 分步执行对照的材料与测量

采用 [WALS Online](https://doi.org/10.5281/zenodo.21389919) `WALSarchive` 的数据库快照 `f97440d6edba`，以 WALS 语言编号连接同一语言的不同测量。下表所列章节均由 Matthew S. Dryer 撰写，章名与书目信息取自对应快照的 `chapters.csv`，编码方向以 `codes.csv` 为准。脚本、保存的输入、实际用量和独立核算结果归入本机第 05–07 批验收记录。以下取样条件供系统检验使用，不作为普遍的语言学分类规则。

| 材料与引用键 | 可复核的比较 | 解释边界 |
|---|---|---|
| [定冠词](https://wals.info/chapter/37) `Dryer2013`，[不定冠词](https://wals.info/chapter/38) `Dryer38`，[附置词位置](https://wals.info/chapter/85) `Dryer85` | 两章第 1 节给出词缀的编码依据。按大区统计前置词、后置词及两项冠词测量均有记录的语言 | 两列均有记录并不要求语言同时有两种冠词。明确记录为无、记录为空、无优势语序须分别处理 |
| [宾语与动词](https://wals.info/chapter/83) `Dryer83`，[属格与名词](https://wals.info/chapter/86) `Dryer86`，[指示词与名词](https://wals.info/chapter/88) `Dryer88` | 在可比较语系中分别按语言和按语系等权计算，再更换名词短语内部的测量 | 估计对象、可比较语系及样本均可能改变。两个比较的分母须分别确定 |
| [形容词与名词](https://wals.info/chapter/87) `Dryer87`，[指示词与名词](https://wals.info/chapter/88) `Dryer88` | 固定形容词位置的纳入条件，核查把单侧指示词缀计入后增加的成员和比例变化 | 独立词与词缀是有意区分的两种口径。新口径不能覆盖原图所用的成员 |
| [数词与名词](https://wals.info/chapter/89) `Dryer89`，[关系从句与名词](https://wals.info/chapter/90) `Dryer90` | 分别与附置词位置、宾动顺序联查。在二分语序下核对选中组、其余成员和全组 | 仅依据位置无法推断是否使用量词或关系代词。混合型、其他结构及缺测不归入任一明确方向 |

### 连续执行的独立材料

以下两项核查使用同一版 WALS 的章节、编码表和语言记录。将提问所用的上传表与原始编码分别保存，按语言编号核对成员。下列数字是对该快照的复算，章节提供定义和语言实例。

| 材料与引用键 | 可复核的观察 | 解释边界 |
|---|---|---|
| [关系从句与名词](https://wals.info/chapter/90) `Dryer90` | 上传表的 1,536 种语言中，824 种在 90A 有记录，其中 64 种归入 Mixed。一种语言 Kombai 被编码为双中心语。90B 的 RelN or NRel 有 29 种，90C 的 NRel or RelN 有 31 种。逐一对照后，多出的两种是 Bodo 和 Kyirong，两者在 90A 均归入关系从句前置 | 同一语言有多种策略与同一构式内具有两个中心语是两个问题。不能把 Mixed 的语言数均分为两种语序的使用频次。不同表的归类差异需要保留，记录本身不足以解释差异成因 |
| [语法性的数量](https://wals.info/chapter/30) `Corbett30`，[语法性是否以生理性别为区分依据](https://wals.info/chapter/31) `Corbett31` | 两项均有记录的 257 种语言中有 145 种明确无语法性。在有语法性的语言中，区分 2 至 4 类的 88 种里有 76 种以性别为区分依据，区分至少 5 类的 24 种里有 8 种。第 31 章中 Bininj Gun-Wok 的例子限定在 Kunwinjku 方言的年长使用者 | 第 30 章依据一致关系识别语法性，第 31 章考察类别划分的语义基础。类别数本身不能推出这种基础。分组是本次描述性比较的选择，未经谱系和地理控制，不能据此推断演化方向 |

### 领属分类词与管辖层级

**定义。** [GB058 的编码指南](https://grambank.clld.org/parameters/GB058) `Grambank058` 要求至少两个显性的领属分类标记，随领有者或领属物的语义类别而异，且与其他名词分类系统有别。仅以有无领属标记区分两类，不能据此记为 1。指南使用斐济语例子，原引为 `PawleySayaba1990Wayan` 第 148 页。原章讨论 Wayan，例句据编码指南核读，不能将这一编码直接解释为语言是否区分可转让与不可转让领属。

**抽样。** [Grambank GB058](https://grambank.clld.org/parameters/GB058) 记录语言是否有领属分类词。[EA033](https://d-place.org/parameters/EA033) 记录社区以上的管辖层级，编码 1 至 5 分别表示 0 至 4 层。采用[公共数据版本](#公共数据与版本) `GrambankArchive`、`DPlace330` 和 `DPlaceEA321`。在 1,291 条 EA 记录中限定语言标识精确对应、只对应一个社会、两项测量及语系和大区信息均齐全，得 479 对。为比较同一份模型的区间，只取两类结果均出现的大区，保留北美、南美和巴布亚及大洋洲（Papunesia）共 216 种语言、69 个语系。这项限制将问题限定在三个大区，其他大区的记录仍然是有效观察。

**计算。** 以领属分类词的有无为结果，以每增加一级的对数胜算变化为目标量，大区分别设截距。二项广义线性模型的依据见 [Nelder 与 Wedderburn，1972](https://doi.org/10.2307/2344614) `NelderWedderburn1972`。固定样本和模型，以语系为组汇总得分，比较常规标准误和带小样本修正的聚类稳健标准误，见 [Cameron 与 Miller，2015](https://doi.org/10.3368/jhr.50.2.317) `CameronMiller2015`。计算可查 [statsmodels 协方差修正](https://www.statsmodels.org/stable/generated/statsmodels.stats.sandwich_covariance.cov_cluster.html)与[置信区间](https://www.statsmodels.org/stable/generated/statsmodels.genmod.generalized_linear_model.GLMResults.conf_int.html)。本题两次均用标准正态分位数，聚类后的区间可以缩窄，相关解释见 [Stata 的说明](https://www.stata.com/support/faqs/statistics/standard-errors-and-vce-cluster-option/)。这一对照依赖语系间独立的工作假设。整组重抽另外检验重新抽取语系对估计的影响，二者不能互换。

限于 0 至 2 级时，目标变为这三档间的平均趋势。以同一规则保留 210 种语言、68 个语系，0 至 2 级中有领属分类词的语言分别为 20/131、12/59、4/20。需在这一范围内对照普通标准误和按语系聚类的标准误。若与 216 种语言的估计比较，还包含样本和层级范围变化。计算说明对应书目 `StatsmodelsClusterCovariance`、`StatsmodelsGLMIntervals` 和 `SribneyClusterSE`。

### 复数形式及使用条件

[Dryer 第 33 章](https://wals.info/chapter/33) `Dryer33` 区分名词复数的表达手段。[Haspelmath 第 34 章](https://wals.info/chapter/34) `Haspelmath34` 另按名词指称类型和标记是否必须出现分类。第 34 章的两端以指人名词和指离散无生命物体的名词为据。涉及数词、量词或泛指的特殊环境要另外判断。两个问题须分别查证。

普通话和日语在 33A 中均为后缀，在 34A 中均为仅指人名词可选。来源分别见 [普通话记录](https://wals.info/valuesets/34A-mnd)引用的 `LiThompson1981Mandarin` 和[日语记录](https://wals.info/valuesets/34A-jpn)引用的 `Hinds1986Japanese`。[韩语 33A](https://wals.info/valuesets/33A-kor) 引用 `Sohn1999Korean` 第 300 页，同版 34A 没有韩语记录。这里核对了数据库、章节和出处，未将数据库所引的三部语法书算作本次独立阅读的原著。

在[项目使用的 WALS 版本](#分步执行对照的材料与测量)中，按语言编号保留全部 33A-2，再接入 34A。513 种语言中 119 种有 34A，其中 72 种为 34A-6，在已观测子样本中占 60.5%。其余 394 种全部不满足或全部满足时，比例分别为 72/513 和 466/513。按 [Manski（2005）](https://doi.org/10.1016/j.ijar.2004.10.006) `Manski2005` 所述的部分识别思路，固定这 513 种语言，不额外假设缺失机制，便可由两种极端情形得到可能的比例范围。范围宽度取决于缺失多少，不能把已观测子样本的多数推广到全部 513 种。逐条记录可从该版本的 `values.csv` 和 `codes.csv` 复算。

### 同一语言的几种语序记录

下表区分章节给出的测量规则与本次对 [WALS 快照](#分步执行对照的材料与测量)的逐行复算。章节中的语言例子用于解释分类。汇总数由语种编号连接后的表得到。

| 来源 | 可以复核的判断 |
|---|---|
| [第 81 章](https://wals.info/chapter/81) `Dryer81`，[第 82 章](https://wals.info/chapter/82) `Dryer82` | 前者取主宾语均包含名词的及物陈述句。后者在已知及物句与不及物句的主语位置不同时以不及物句为准。第 82 章例（2）根据 `VandenBerg1989` 第 150、163 页说明 Muna 的 SVO 与 VS 可以并存。1,168 种两项均有明确方向的语言中，直接从 81A 去掉宾语会有 17 种与 82A 方向相反。有明确 81A 而 82A 无主导序的另有 17 种 |
| [第 83 章](https://wals.info/chapter/83) `Dryer83`、[第 85 章](https://wals.info/chapter/85) `Dryer85`、[第 87 章](https://wals.info/chapter/87) `Dryer87` | 单项中的非主导类型仍为有效观察。第 87 章第 1 节以他加禄语说明，没有证据支持某一种顺序更占优势，也可以归入这一类。不能据此给两种顺序各分配一半频数 |
| [第 95 章](https://wals.info/chapter/95) `Dryer95`、[第 97 章](https://wals.info/chapter/97) `Dryer97` | 95A 连接宾动语序和附置词位置，97A 连接宾动语序和形容词位置。两项均有方向且组合项有记录时，分别有 980、1,115 行与组合项相符。缺一项单项记录时仍有 48、26 行组合记录，其中分别有 4、3 行给出具体组合。反过来单项均有方向而组合项空白也有 1、3 行。Other 是有编码的剩余类。重建表必须把推导值同有出处的原观测区分开 |

[第 87 章](https://wals.info/chapter/87) `Dryer87` 与[第 89 章](https://wals.info/chapter/89) `Dryer89` 分别界定形容词、基数词和名词的相对位置。两项都记录为后置，仍不能推出两种修饰语同时出现时的内部顺序。对比同侧比例时需区分两项均有记录、两项位置均可二分，以及同一语系中两项都有变异这三个范围。语系内部固定边际的比较是本次验收的描述性分析，不是这两章提出的结论。

Dryer 的[第 85 章](https://wals.info/chapter/85) `Dryer85` 记录附置词与名词短语的相对位置，[第 86 章](https://wals.info/chapter/86) `Dryer86` 记录名词性领属语和中心名词的相对位置。按同一快照的 WALS 语言编号连接两项，限定前者为后置词或前置词且后者有记录。以领属语前置为主的分别为 442/473 和 54/444。后置词组余下 31 种中，13 种以中心名词在前为主，18 种有记录且两种语序均无优势。若研究对象进一步限定为具有优势语序的语言，两组分母分别减去 18 和 39。另有 104 和 67 种缺少 86A 记录，在两种计算中均未纳入。以上是快照复算数，不能用两组观察比例的差异判断因果关系。

### 鼻化元音对立与前圆唇元音

[Hajek 的第 10 章](https://wals.info/chapter/10) `Hajek10` 考察元音鼻化是否构成音位对立，不能把邻近鼻音引起的语音变体一并计入。[Maddieson 的第 11 章](https://wals.info/chapter/11) `Maddieson11` 按前圆唇元音出现的高度区分取值。将 11A 中的三个有此类元音的取值合并，只能回答有没有前圆唇元音。

[第四阶段验收](workbench-research-flow.md#第四阶段验收记录)按同一 WALS 语言编号联查。全样本与去掉欧亚大陆后的读数来自本地快照的复算。移除一个地区用于检查结果对样本构成的敏感性，不能据此认定地域解释了观察到的差异。

### 跨库核对后置词及其来源

将 `WALSarchive` 的附置词位置和 `GrambankArchive` 的 [GB075](https://grambank.clld.org/parameters/GB075) `Grambank075` 按语言连接。前者在多种形式并存时关注优势类型，后者询问是否有符合条件的后置词，包含作用于名词短语的后附着词。两者的肯定值没有相同的推论范围。GB075 的 0 与问号要分开，某项记录中的 0 也须结合编码指南判断其依据。

| 语言 | 两项记录的出处 | 证据边界 |
|---|---|---|
| Achagua | [WALS 书目](https://wals.info/refdb/record/Wilson-and-Levinsohn-1992) 引第 3、71 页，[Grambank 书目](https://grambank.clld.org/sources/gWilsonAchagua) 只列 Wilson | 两库编码相符。[原书](https://es.scribd.com/document/473824531/Gramatica-achagua) `Wilson1992Achagua` 题名页列 Wilson 撰写、Levinsohn 翻译与编辑，第 3 页例（3）给出后置词。署名与出版地差异不足以认定为独立调查 |
| Adang | `Haan2001Adang`。[WALS](https://wals.info/refdb/record/Haan-2001) 引第 239–241 页，[Grambank](https://grambank.clld.org/sources/gHaanAdang) 引第 141–146、307–309 页 | 同一部学位论文对应相反的编码。[Klamer（2023）](https://doi.org/10.1093/oxfordhb/9780198852889.013.30) `Klamer2023TAP` 例（29）显示 *mi* 有后置词和动词两种用法。该例提供了可检查的分析线索，不能确定两位编码者如何理解原论文 |
| Mekens | `Galucio2001Mekens`。[WALS](https://wals.info/refdb/record/Galucio-2001) 引第 136 页，[Grambank](https://grambank.clld.org/sources/gGalucioMekens) 标第 137 页，来源说明写该页及以后 | WALS 记为后置词，GB075 保留问号，备注提及语音依附。[Galucio 的后续论文](https://revistas.ufrj.br/index.php/rl/article/download/4610/3377#page=4) `Galucio2014Mekens` 例（2c–e）给出后置词短语分析。后续论文能支持这一分析，不能代替核读学位论文原页 |
| Chácobo | [Prost（1967）](https://wals.info/refdb/record/Prost-1967) `Prost1967Chacobo` 第 318–320 页，[Tallman（2018）](https://grambank.clld.org/sources/gTallmanChacobo) `Tallman2018Chacobo` | WALS 编为后置词，GB075 编为 0。材料不同。核实分类分歧须检查两份描写和对应构式 |
| Abau、Awtuw、Chimariko | Abau 见 `Bailey1975Abau` 与 `Lock1999Abau`。Awtuw 两库同引 `Feldman1986Awtuw`。Chimariko 见 `Dixon1910Chimariko` 与 `Jany2009Chimariko` | 在新的三种语言中分别检查相符、冲突和不确定三种记录。书目信息取自存档的 `sources.bib`。除另有原文位置的说明外，页码只表示数据库所引位置 |

核查 Chácobo 时，[Tallman 的语法书](https://www.academia.edu/37280176/A_Grammar_of_Ch%C3%A1cobo_a_southern_Pano_language_of_the_northern_Bolivian_Amazon_PhD_thesis_The_University_of_Texas_at_Austin_2018_1422_pages_) 第 331–332 页例（5.117）在带箭的例子中明确分析了一个后置词短语，第 373 页讨论了与复数标记的相对位置。该分析与 GB075 的编码理由有张力，不能直接改写数据库中的 0 值。Prost 原引页仍待核读。

Mekens 的名词短语末标记还见 [Galucio（2011）](https://doi.org/10.1075/tsl.97.02vil) `Galucio2011Mekens` 第 37 页例（24）。[Storto 与 Wolski（2025）](https://periodicos.sbu.unicamp.br/ojs/index.php/cel/article/download/8678086/36968/204285#page=11) `StortoWolski2025Tupi` 第 11 页例（30）讨论同一条关于大雨的语料。两文可用于核对转引及构式分析，不能当作两条独立例句。

在 Awtuw 中，[Feldman（1986）](https://openresearch-repository.anu.edu.au/bitstreams/a274e16f-d7c1-4f76-9075-2d344f41d85e/download#page=139) `Feldman1986Awtuw` 第 133 页 §7.7.1 指出通常承载格标记的是名词短语的最后一个词。例（55b）的处所标记附于程度词。该证据与[GB075](https://grambank.clld.org/parameters/GB075) 接受短语末附着词的条件有关，可据此复核编码。单凭作者所用的“后缀”术语无法确定两库为何分歧，也不能把同一部语法书算成两份独立证据。

在 Chimariko 中，[Dixon（1910）](https://dotycoyote.com/pdfs/sources/dixon_chimariko.pdf#page=45) `Dixon1910Chimariko` 第 335 页暂定了两个表示处所的后置词。[Jany（2009）](https://escholarship.org/content/qt8309x2k0/qt8309x2k0.pdf#page=67) `Jany2009Chimariko` 第 47 页对该词类的地位存疑。[第 66–67 页 §4.8.2](https://escholarship.org/content/qt8309x2k0/qt8309x2k0.pdf#page=86) 复引 Dixon 的例子，并据 Harrington 的材料讨论后缀分析。须分开记录转引的例句、额外资料和新的判断。Grambank 的问号不能转成否定值。

### 一组观察可否当作多份证据

在[外婚倾向与包容式标记](#外婚倾向与包容式标记)中，只比较同一 EA 地区、同一语系内的不同婚姻倾向。两个社会分别作一次配对后，17 对中有 12 对标记一致。排除两对共用语言记录的社会，余 10/15 一致。同组的同一语言组合只计一次，余 8/13。限定两端语言代码均直接对应后只有 5 组，3/8 一致。各组等权和各对等权估计不同的平均值。重复使用同一社会、共用同一语言记录和需要上溯到上一级语言是三种不同的依赖与测量问题。

在语序回归中，以语系为单位有放回地重抽取样本，保留一个语系内部的所有语言，并按抽中次数重复计入。方法依据及极端组和共线性风险见 [Cameron 与 Miller（2015）](https://cameron.econ.ucdavis.edu/research/Cameron_Miller_JHR_2015_February.pdf) `CameronMiller2015` 关于整组重抽的讨论。语系间独立是工作假设。控制大区截距后须分开检查大区截距是否有限和共同斜率是否仍可估。重抽区间描述这一取样方案下的变动，不能由此推断语言接触或历史演变机制。

## 综合审阅后的样本与推断

2026 年 12 月 26 日。[已确认的七项决定与预处理审查方向](sample-analysis.md#综合审阅后的七项科学决定)。下文区分外部研究和项目实例。项目复核基线为 `bb0b0643e2be82853d205aa63979cce0af343d77`，使用[公共数据与版本](#公共数据与版本)所列固定快照。

### 方法来源与可支持的命题

| 对应决定 | 依据与限制 |
|---|---|
| 01、03 | [Sadinle（2018）](https://doi.org/10.1214/18-AOAS1178) `Sadinle2018` 讨论记录关联不确定性如何传播到目标量。[Tranmer 等（2014）](https://doi.org/10.1111/rssa.12021) `Tranmer2014` 讨论多重归属和群组依赖。两者均未为当前语言与社会资料指定对应或权重。 |
| 04 | [Cameron 与 Miller（2015）](https://cameron.econ.ucdavis.edu/research/Cameron_Miller_JHR_2015.pdf) `CameronMiller2015` 关于少量独立簇与整组重抽的讨论。单侧只有一种语言的诊断来自项目构造例。 |
| 05 | [Varma 与 Simon（2006）](https://doi.org/10.1186/1471-2105-7-91) `VarmaSimon2006` 讨论模型选择与误差评价的分离。[Roberts 等（2017）](https://doi.org/10.1111/ecog.02881) `Roberts2017` 讨论按预测目标与资料依赖划分验证集。项目中按资料可用性回退的策略需独立检验。 |
| 06 | [Resche-Rigon 与 White（2018）](https://doi.org/10.1177/0962280216666564) `RescheRigonWhite2018` 区分整组和组内零散缺失。该文提供多层插补的研究依据，无法直接验证本项目的语言社会配对、结局类型或缺失机制。 |
| 07 | [Lindgren、Rue 与 Lindström（2011）](https://doi.org/10.1111/j.1467-9868.2011.00777.x) `Lindgren2011` 讨论连续空间随机场的离散近似。所需网格精度和可接受的科学差异应在本项目的研究条件下确定。 |

### 推断与外推的复算依据

| 设计与可复算的检验 | 引用及适用边界 |
|---|---|
| [不同语言贡献的分母](../../scripts/experiments/sample_evaluation/paired_weights.md) | [Williamson、Datta 与 Satten（2003）](https://doi.org/10.1111/1541-0420.00005) `WilliamsonEtAl2003` 讨论群体大小与观察有关时的反向加权。[Davison 与 Hinkley（1997）](https://doi.org/10.1017/CBO9780511802843) `DavisonHinkley1997` 提供重抽方法依据。语言是否适合作为抽取单位、在哪份名录分摊和如何解释跨组语言，由研究目标决定。 |
| [固定资料上的空间近似](../../scripts/experiments/sample_evaluation/spatial_reading.md) | [Felsenstein（1985）](https://doi.org/10.1086/284325) `Felsenstein1985` 讨论共享演化历史引起的依赖。空间项另见 `Lindgren2011`。[Gelman 等（2013）](https://sites.stat.columbia.edu/gelman/book/) `GelmanEtAl2013` 第 10、11 章解释模拟、重要性权重与误差。试算中固定的尺度与方差不构成对其真实取值的估计。 |
| [资料覆盖不全时的预测](../../scripts/experiments/sample_evaluation/conditional_prediction.md) | 选择与留出分别依据 `VarmaSimon2006`、`Roberts2017`。事件概率的平方误差见 [Gneiting 与 Raftery（2007）](https://doi.org/10.1198/016214506000001437) `Gneiting2007`。评价扩大候选集的收益时必须固定留出划分，并另查实际采用了哪些变量。 |
| [整组遮盖](../../scripts/experiments/sample_evaluation/group_recovery.md) | 不设外推假设的界限见 [Manski（2005）](https://doi.org/10.1016/j.ijar.2004.10.006) `Manski2005`。[Jansen 与 Holling（2023）](https://doi.org/10.1002/bimj.202200132) `JansenHolling2023` 第 2.4 节给出贝塔二项分布与组内相关的参数关系。[英国国家统计局（2022）](https://www.ons.gov.uk/peoplepopulationandcommunity/populationandmigration/populationestimates/methodologies/itemeditingandimputationprocessforcensus2021englandandwales) `ONS2022Imputation` 的 Imputation groups 说明按家庭规模组织联合插补的先例。研究中的语系能否互借、组内成员能否交换，仍需独立论证。 |

### 来源解释与成员复核

**土地处置。** `DPlace330` 的 variables 表将 SCCS1655 追溯至 Ember 与 Ember（1992），*Warfare, aggression, and resource problems: Cross-cultural codes*，此处为数据库转引。按 data 表的 Var_ID 取 186 个不同社会，用 Code_ID 连接 codes 表的 ID。99 为没有或极少发生此类战争（54），0 为未形成确定评级（32），88 为不知道（30），余 70 个有具体处置评级。NA 和 99 在代码表中的 ord 都为 99，含义不同。默认解释路径将前三类也标为可用。70 只回答具体评级覆盖数。

**对象层级。** `GrambankArchive` 的 [languages 表](https://github.com/grambank/grambank/blob/37f73da55cf8b426c82383f46a972bc59ce6cf76/cldf/languages.csv)中 cent2060、east2449、ocea1241、poly1242 的原始 level 均为 family。按 Language_ID 查 values 表，共 109 条记录、80 个不同 Parameter_ID。原库可读，配对和谱系计算均有具名排除。nuuu1241 的来源层级为 language，见[来源与当前分类的差异](../../../research-data/docs/language-references.md)。问号的来源语义见同一快照的 [Basics of coding Grambank](https://github.com/grambank/grambank/blob/37f73da55cf8b426c82383f46a972bc59ce6cf76/raw/grambank.wiki/Basics-of-coding-Grambank.md)，限于相应原始取值字段。

**跨库连接。** 将 `GrambankArchive` 的 GB059、`WALSarchive` 的 81A（`Dryer81`）、`DPlace330` 的 EA066 分别加入同一隔离研究。对同一组材料依次省略配对来源、指定 Grambank 和指定 WALS，冻结完整样本并按社会键逐项比较。结果依次为 311、311、310 条完整配对，均涉及 271 个不同的 Grambank 语言对象。前两种结果一致。共同的 310 条在两侧语言对象和三个测量上均相同。仅前两种保留 EA 的 Awuna（Ag37），其主码 angl1262 直接对应 WALS 的 Ewe (Anlo)（ewa），该条无 81A。经 Grambank 参照上级语言 ewee1241 时关联到 WALS 的 Ewe（ewe），该条有 81A-2。按语言等权，GB059-1 均为 122/271。换用 GB043 后仍仅差同一社会，分别为 350、350、349 对，均涉及 305 个语言对象。这里检验的是资料路径，能否以 Ewe 代表该社群还需语言学依据。

**共有标识的范围。** D-PLACE 的 Nama 在 EA（Aa3）与 SCCS（SCCS1）均为 xd3，焦点年份分别是 1840、1860，坐标也不同。相同社会关联可用于查找两侧记录，时间对齐另作判断。见[关联规则与原始观察单位](../../../research-data/docs/language-society.md)。

## 真实探索后的科学核查

2026 年 12 月 28 日。[本轮讨论](scientific-checks.md)独立编号。专题 01 延续[主动权与科学判断](#主动权与科学判断)中的 `Horvitz1999MixedInitiative`、`ParasuramanEtAl2000Automation`、`AmershiEtAl2019Guidelines` 和 `SteegenEtAl2016Multiverse`。是否增设独立复核助手须由本项目实验判断。

### 构成、组内比例与分解次序

| 文献与定位 | 支持的命题和适用边界 |
|---|---|
| [Kitagawa，1955](https://doi.org/10.1080/01621459.1955.10501299) `Kitagawa1955Rates`，题录及方法出处。分解原理另核对 [Chevan 与 Sutherland，2009](https://pmc.ncbi.nlm.nih.gov/articles/PMC2831344/) `ChevanSutherland2009` 的历史回顾与方法部分 | 分组比例的总差可以区分组内比例和组别构成两项。使用共同参照才有明确的加权解释。此处采用的对称分解仅用于两边均有观察的分组，不能据此填补空格或断定历史机制。 |
| [Horiuchi、Wilmoth 与 Pletcher，2008](https://pmc.ncbi.nlm.nih.gov/articles/PMC2832329/) `HoriuchiEtAl2008`，方法 A、B、C 及表 4 | 参照和顺序会影响分项，按多种顺序平均也是一种选择。论文的连续变化假设没有直接用于离散的样本进出。 |
| [Comrie，2013，第 98 章第 2 节](https://wals.info/chapter/98) `Comrie98` | WALS 98A 描述完整名词短语的格标记配列。Grambank 与 WALS 两项同时命中是本研究设定的判据，不等于已核对同一句中的施受辨识。 |

### 全球关联的取样与依赖建模

2026 年 12 月 28 日。对应[专题 02 的决定](scientific-checks.md#专题-02全球关联的样本依据与稳健性)。沿用[谱系与空间方法](#专题-02谱系空间与接触)中的 `GuzmanNaranjo2022` 和 `Becker2025`，补入同期评论和作者回应。下列文献讨论类型学的研究设计，未检验本项目助手的自主分析能力。

| 文献与定位 | 支持的命题和适用边界 |
|---|---|
| [Becker 与 Guzmán Naranjo，2025，摘要及第 1 节](https://doi.org/10.1515/lingty-2023-0076) `Becker2025` | 用四项既有研究的原始资料检验方法稳健性，结合谱系回归和地理高斯过程。具体个案中的变化不保证任何一种模型在所有资料上更可靠。 |
| [Miestamo 与 Sinnemäki，2025，第 3、5 节](https://doi.org/10.1515/lingty-2025-0040) `MiestamoSinnemaki2025`，另见 [Miestamo 等，2016](https://doi.org/10.1515/lingty-2016-0006) `Miestamo2016` | 确保样本覆盖语言多样性，与在统计分析中处理相互依赖有不同目的。评论主张将两者结合。下文从既有样本反复抽取子样本，只检验对选取方式的敏感性。 |
| [Becker 与 Guzmán Naranjo，2025，作者回应第 3.6.3 节](https://doi.org/10.1515/lingty-2025-0063) `BeckerGuzmanNaranjo2025Response` | 两位作者明确赞同建库时重视多样性覆盖。模型无法纠正某些语言群体根本未被收录造成的缺口。不能将前文理解为在任何便利样本上拟合即可推广到全球。 |
| [加拿大统计局，2021，第 3.2.2 节 Stratified sampling](https://www150.statcan.gc.ca/n1/edu/power-pouvoir/ch13/prob/5214899-eng.htm) `StatCan2021ProbabilitySampling` | 分层后在各层独立抽取单位。各层如何划分、配额多少和结果如何加权均为本次复算的选择。 |

### 同样抽取 24 种语言的复算

从下文词序研究的 57 种语言出发。两组分别有 26 和 31 种语言，12 个语系均有两侧观察。每次可变组与固定组各取 12 种，层内均匀无放回。前两种设计分别用 `research_methods.sampling.stratified_draws` 抽取 20,000 次，随机生成器 MT19937，种子 20261228。第三行用 `estimate_draws` 重算第二行的逐次名单。各次均核对成员、层内配额及计数，没有不合格抽取。另按每层满足与不满足判据的语言数计算可能组合的重数，合并各层得到精确分布。

| 选择和计权规则 | 全部可能抽取的平均差（百分点） | 差为正、零、负的精确占比（%） | 20,000 次实抽平均差（百分点） |
|---|---:|---:|---:|
| 两侧各抽 12 种，不分语系，语言等权 | +13.90 | 74.11 / 14.34 / 11.56 | +14.03 |
| 每个语系两侧各抽 1 种，语系等权 | 0.00 | 31.25 / 38.43 / 30.32 | +0.09 |
| 复用上一行名单，每侧按该语系在原 26 或 31 种语言中的份额加权 | +13.90 | 81.02 / 0.00 / 18.98 | +14.10 |

第一种设计的可选名单数为 1,362,899,694,292,500，第二种为 1,935,360。语系内仅有一个候选时该语言必然入选。恢复原份额后，抽样平均在数学上回到原样本比例差，单次抽取的分布仍有区别。正负占比受这份资料和抽取规则限定，不能解释为全球关联的概率或假阳性率。数字为独立离线复算，未重新拟合，也未测试工作台助手能否自行提出该对照。

### 本轮实测的复算条件

**词序与格标记。** 见[公共数据与版本](#公共数据与版本)。将 `WALSarchive` 的 98A 中非空且唯一的 Glottocode 与 `GrambankArchive` 的语言层级匹配。GB136 为 0 或 1 的 136 种中，GB070 缺行两种、问号两种，余 132 种。以 GB136 可变组（0）减固定组（1），分子要求 GB070 为 1 且 98A 为 2–6。可变组 34/65，固定组 21/67。用 Grambank 的 Family_level_ID 分组，67 个不同的非空值，另有 10 条空值逐种单列。仅有一侧的 65 组不参与共同构成计算。在两侧都有记录的 12 个语系中分别为 12/26、10/31。

取各语系中可变与固定组的比例差，分别用两组各自的语系份额、两组合计语言数份额和每系 1/12 做共同权重，得到 +4.4872、−4.3011、−0.2924、0 个百分点。按两组份额的算术平均加权，组内项为 3/3224。按两组比例的算术平均乘以份额之差再求和，构成项为 445/3224。两项合计 56/403，即 13.8958 个百分点。两组各占一半与 57 种语言合并后求份额的权重不同。各自先在所有可见组内等权（50 组与 39 组）得到 157/300 减 151/468，差 20.0684 点。两侧此时仍有不同的谱系集合，仅用于核对运算顺序。

**婚后居住。** `DPlace330`、`DPlaceEA321`、`Glottolog53`、`Bouckaert2026`。以 EA 社会为单位，EA043-1 表示父系。EA012-8、10 对照 5、9，扩展时分别加入 12 和 11。沿用同年、子群字段相同或均空、有效坐标和 EDGE v2.0.0 原树叶条件。新增候选 144 个中有 21 个没有合格树叶，实收偏夫方 90 个、偏妻方 33 个，其中父系各 4 个、1 个。扩展拟合的 4,800 份后验结果中，每份全体平均均等于原有与新增群体各自的平均按 829∶123 加权，最大绝对误差小于 1.4 × 10⁻¹³ 个百分点。两次独立拟合的抽样编号不能充当配对依据。

**疑问助词。** `GrambankArchive` 的语言级记录，GB326 为 0 或 1，1 记为原位。宽组要求 GB263 为 1，窄组另要求 GB262、GB264 均为 0。参照组要求 GB263 为 0 且另两项至少一项为 1。两种定义在每轮共同可比较的语系内求差后等权平均。Kaska 的 GB326 原值为 0，注释为 “Probably no”。移出这条记录后，其所在语系失去唯一窄组观察，宽比较连同另六种语言一起退出。详见[本轮复核表](scientific-checks.md#可复核的反例)。

### 第 01 批基线的测量与交叉复算

以下数字来自[独立研究基线](scientific-checks.md#第-01-批基线与后续验收)，使用 2026 年 12 月 28 日的项目资料版本。上节保留此前研究的分子与筛选条件。两次即使分母相同，判断也可能不同。

**语序和格标记。** [Levshina（2021）](https://doi.org/10.3389/fpsyg.2021.648200) `Levshina2021Cues` 第 6–7、9–12 页及附录以 30 种语言的语料考察主宾相对词序的固定程度和格形式对辨别主宾角色提供的信息。每个语属抽一种语言，1,000 次抽样的 Spearman 相关系数均值为 −0.67。[Shcherbakova 等（2024）](https://doi.org/10.1038/s41598-024-51542-5) `Shcherbakova2024Arguments` 第 4、8 页在 1,705 种语言的演变模型中得到已有格标记后语序更容易变灵活的结果。前文第 13、15 页的探索性方向分析另有解释。两项工作所测的格与词序、所用资料和推断对象均有区别。后者和下列复算共用 Grambank，不能当成两份独立样本。

- `GrambankArchive` 取语言层级、GB136 和 GB070 均为 0 或 1 的记录。GB136 可变组和固定组中 GB070 为 1 的分别为 316/717 和 301/1,143。78 种语言缺少语系标识。67 个两侧都出现的语系等权平均，组内差为 +1.59 个百分点。若混入 53 条方言记录，差变为 +0.79。GB136 包含相对动词的位置变化，GB070 的 0 也可来自文献未提及。有效编码、明确否定和听者能够辨认角色是三种不同的事实。
- `WALScldf20206` 仅在有 98A 值的记录内按 Glottocode 一一对应，共 132 种。[Comrie 第 98 章](https://wals.info/chapter/98) `Comrie98` 的完整名词短语区分包含附置词和条件性标记。单看 GB070 为 1 得 36/65、25/67，单看 98A 为 2–6 得 38/65、27/67。两者同时成立的分子见上节。再要求 [Dryer 第 51 章](https://wals.info/chapter/51) `Dryer51` 有记录，只剩 120 种。即便有名词格形态，也不能由这几项编码直接断定同一名词在两个角色上词形不同。

**聚落人口和辅音档。** `DPlace330` 中的 `DPlaceEA33` EA031 与 [Maddieson 第 1 章](https://wals.info/chapter/1) `Maddieson1` 的 1A 按项目跨库对应得到 176 个社会、162 种语言。EA031 最高两档依据是否存在达到规模的城镇，主比较用前六档，余 130 个社会、123 种语言。取语言不同、聚落档不同的无序社会对。每种语言的权重在其对应社会间均分，社会对取两端权重之积。以辅音档更高的权重份额减去更低的份额，同档计入分母。以下结果为项目描述性复算，社会对可重复使用同一语言。

| 比较范围 | 可比社会对 | 参与语言 | 权重和 | 比例差（百分点） |
|---|---:|---:|---:|---:|
| 六档中的全部对应 | 6,666 | 123 | 5,922.25 | +9.54 |
| 仅双方语言代码完全对应，重新分配语言权重 | 4,668 | 109 | 4,595 | +7.40 |
| 同语系且同一地理大区 | 148 | 76 | 119.5 | +4.18 |
| 同一组内再限完全对应，沿用筛选前权重 | 88 | 62 | 84.5 | −7.10 |
| 上一行相同成员，重新分配语言权重 | 88 | 62 | 87 | −5.75 |

原 130 条对应中有 20 条涉及语言与方言两个层级。组内排除的 60 对来自 7 个分组，同向、同档、反向的权重分别为 17、12、6。沿用原权重时差值已变号。重新分配权重使差值向正方向移动约 1.35 个百分点。这一分解依赖所选参照，不能据此断定某条对应错误，也不足以断言存在反向的总体关联。

**社会样本重合。** `DPlaceEA33` 与 `DPlaceSCCS33` 按跨库社会标识核对，SCCS 的 186 个社会均可在 EA 找到。184 对资料齐全，124 对年份不同，28 对在居住或世系分类上不同。采用从夫居与其余有记录情形对照的口径，EA 移除重合后为 512/774 对 11/294。这 1,068 条记录有 1,067 个跨库标识，不能据此声称有 1,068 个不同的社会。比较须保留记录年份、分类定义和一对多关系。

### 第 02 批的原件与对应复算

2026 年 12 月 28 日。[第二批验收](scientific-checks.md#第-02-批从判断回到原件)使用两个研究问题共用的样本。测量和记录来自公开资料。工作材料的改动、问题的采用决定、改配与撤去对应都是隔离研究中的试验条件。

| 核对项目 | 资料与定位 | 读取边界 |
|---|---|---|
| 冠词测量 | Grambank [GB020](https://grambank.clld.org/parameters/GB020)，[名录](https://github.com/grambank/grambank/blob/37f73da55cf8b426c82383f46a972bc59ce6cf76/cldf/languages.csv)与[原始编码](https://github.com/grambank/grambank/blob/37f73da55cf8b426c82383f46a972bc59ce6cf76/cldf/values.csv) | 询问是否有定冠词或特指冠词。将 0、1 作为明确编码。问号、没有这项观测和未配到社会分别核对。对象层级采用本版名录的标注。 |
| 社会测量 | [SCCS v3.3](https://doi.org/10.5281/zenodo.18223072) `DPlaceSCCS33`，取自 `DPlace330` 的[变量定义](https://github.com/D-PLACE/dplace-cldf/blob/6c2008c187a297d1955b41d8ae80d8e31d404f6c/cldf/variables.csv)与[取值](https://github.com/D-PLACE/dplace-cldf/blob/6c2008c187a297d1955b41d8ae80d8e31d404f6c/cldf/data.csv) | SCCS1 测量社区间贸易作为食物来源的情况。变量表引 Murdock 与 Morrow（1970），*Subsistence economy and supportive practices: Cross-cultural codes 1*，*Ethnology* 9(3)，302–330。 |
| 原始对应与替代读法 | [语言和社会的对应规则](../../../research-data/docs/language-society.md)，社会 `SCCS83` 的记录 `sccs-169`，冠词记录 `GB020-java1254` 与 `GB020-cire1240` | 1954 年 Pare 镇及周边。固定对应为 Javanese，语言层级，编码 1。演练改配 Cirebon Javanese，方言层级，编码 0。另一问题暂撤该对应。资料不足以据此识别调查对象实际使用的变体。 |

**核对分母。** 名录有 2,467 个对象。编码 1 有 824 条，0 有 1,374 条，问号 205 条，无观测 64 条。186 个社会中按原始 Glottocode 对应 156 个，再按语言层级编号对应 24 个。余下 6 个没有对应。180 对中有 10 对冠词为问号、3 对无冠词记录。其余 167 对中 `SCCS5`、`SCCS39`、`SCCS87` 缺贸易值，故共同样本为 164 对。问“配上社会了吗”时这三个社会仍有对应。

| 同一名录下的比较 | 固定对应 | 改配演练 | 暂撤对应 |
|---|---:|---:|---:|
| 两列均有可用值的配对 | 164 | 164 | 163 |
| 其中冠词编码为 1 和 0 的配对 | 73 和 91 | 72 和 92 | 72 和 91 |
| 明确为 0 或 1、未配到社会的对象 | 2,031 | 2,031 | 2,032 |
| 上一行只计语言层级 | 1,963 | 1,964 | 1,964 |
| 明确为 1、未配到社会的对象 | 751 | 752 | 752 |
| 上一行只计语言层级 | 736 | 737 | 737 |
| 语言原始 Glottocode 与社会记录中的 Glottocode 相同 | 156 | 155 | 155 |
| 上一行两项测量均有明确值 | 140 | 139 | 139 |
| 其中冠词编码为 1 | 60 | 59 | 59 |

**核对名单。** `GB020-abar1238` 记 Mungbam 为 1，未配到 SCCS 社会。该条引 Lovegren（2013，164–166 页），本次只核对数据库引注，未另核原著。未配到社会且编码为 1 的对象在各方案均包含 14 条方言和 1 条语族记录。后者是 `GB020-poly1242`（Polynesian）。改配后新增的只有 Javanese。Cirebon Javanese 的编码为 0，所以它只改变包含两种编码的未配名单。合计不变仍可能伴随成员和层级构成的变化。

**先选配对，再检查原始编号。** 逐对比较 SCCS 社会表的 `Glottocode` 与所配 Grambank 对象的 `Glottocode`。Bemba（`SCCS7`）的原始编号是 `town1238`，经语言层级编号 `bemb1257` 才能配到原表的语言。因此它有两项观测，仍不满足严格条件。爪哇社会（`SCCS83`）的原始编号是 `java1254`，满足条件的只有原配。改配与暂撤两种方案的严格样本逐对相同，均为原表严格样本去掉爪哇这一对。两种方案在筛选前仍相差一对。此处编号相同仅说明资料中的标识相同，不提供调查地点实际使用哪一变体的新证据。

**层级核对。** 暂撤爪哇对应后，163 对联合可用记录中有 24 对原始编号不同。逐对核对 [Glottolog 5.4 原件](../../../research-data/databases/glottolog/README.md)的 48 个节点。每一对中，社会资料所指节点均为方言，沿分类树向上可找到语言资料所指的语言节点。例如 Town Bemba（`town1238`）与 Bemba（`bemb1257`）。这一差异来自对应的层级，两项测量均有值。该结果只适用于本次配对和筛选条件。

### 第 03 批的成员与构成复算

2026 年 12 月 28 日。沿用[原始样本与计算条件](#第-01-批基线的测量与交叉复算)和[配对试验](#第-02-批的原件与对应复算)。以下是对原资料的复算，文献提供测量与比较方法。

**配对。** 从 Grambank 名录出发，分别按原配对、改配和暂撤后的对应关系汇总社会。原配对中 180 个对象有对应，164 个有联合可用值，16 个对应存在但测量不全。爪哇改配前后的未配对象均为 2,031 个（只选 GB020 明确为 0 或 1），语言层级从 1,963 增至 1,964。另在多社会案例中撤去 Shoshoni（`shos1248`）的一项对应，仍余 16 项联合可用对应。两例都按[语言侧名单](../../tests/app/test_pairing_languages.py)核对原行和所选情景。

**组内对照。** 以 GB136 可变组减固定组，事件为 GB070 取 1 且 WALS 98A 取 2 至 6。原样本为 34/65 减 21/67，差 +20.96 个百分点。只保留两侧都有观察的 12 个语系，得到 12/26 减 10/31，差 +13.90 个百分点。在这 57 种语言上，让双方共同按可变组或固定组的语系构成加权，差分别为 +4.49 和 −4.30 个百分点。两侧语系份额各取一半时，[对称分解](#构成组内比例与分解次序)的组内项为 3/3224，构成项为 445/3224。给每个语系同等权重则恰为零。南亚、印欧各为 +1/3，南岛为 −1/6，汉藏为 −1/2，其余八组为零。对称参照和语系等权回答不同问题。

**保留原权重再重算。** 在 EA031 和 WALS 1A 的同语系、同地理大区比较中，收紧对应后退出的 60 对分布在七个分组。按聚落人口档从小到大看，辅音档上升、相同、下降的退出权重分别为 17、12、6。余下 88 对沿用原权重时，差已由 +4.18 变为 −7.10 个百分点。`Af23` 退出后，Igbo 仍对应 `Af10`。重新均分语言权重只改变了 `Af10` 分别与 `Ab5`、`Ag8`、`Ah31`、`Ai14`、`Ai3` 组成的五对，权重各从 0.5 升至 1。差回到 −5.75 个百分点。变号出现在限制对应范围这一步，不能归因于随后的重新给权。

### 第 04 批的稳健性复算

沿用[全球关联的取样与依赖建模](#全球关联的取样与依赖建模)所列文献和[第 03 批原表](#第-03-批的成员与构成复算)。以下数字是项目在 2026 年 12 月 28 日的复算结果。模拟设定仅用于检验方法。

**抽取不同语言。** [每轮取 24 种语言](#同样抽取-24-种语言的复算)时，单位为 Glottocode。先按 GB136 字符串原码 `0`、`1` 分层，第二种设计依次按 GB136、语系分层。两组各 20,000 轮及后者的再加权均能复现，分别为 +14.03、+0.09、+14.10 个百分点。按语系分层时有 12 种语言必然入选。移出 Kannada 后，Brahui 失去对侧。若仍要求原 12 系各有两侧，明确保留 24 格配额即可识别空层。改为仅对仍可比的 11 系取等权平均，差为零，此时目标已经变了。

**对应与分组同时改变。** 在 EA031 前六档与 WALS 1A 的比较中，地理大区属于 WALS 语言。全部对应、仅同码、仅同语系同大区、两项并用的加权升降比例差分别为 +9.54、+7.40、+4.18、−5.75 个百分点。最后一项的 88 个社会对来自 17 个可比组。撤去尼日尔–刚果语系的非洲组，差为 +1.45 点。撤去汉藏语系的欧亚组则为零。逐组移出反映当前范围内的影响，不能把变号解释为更严格的规则发现了普遍负关联。

反例由两语系与两大区交叉组成。各组的低聚落档对应辅音档 1、2、4，高聚落档对应 2、3、4。第一组另有两套跨层级对应，分别复用原语言和使用新语言。四种条件下有 324、144、108、36 个社会对，按语言在所对应社会间平分权重后，升、平、降的比例均为 5∶2∶2，升降差恒为 1/3。可疑对应集中在一个组，仍不足以断定它左右了结果。

**固定观察位置，改变相依假设。** 真实资料仅提供 `Glottolog54` 的语言和坐标、`Bouckaert2026` 的 EDGE 2.0.0 树（STATE_1）。从直接对应树叶且有坐标的语言最多的八个语系中，各按 `scichecks04-20261228/Glottocode` 的 SHA-256 排序取前 24 种。每系取 Glottocode 字典序首个成员为参照，按与它的谱系和空间相关系数的平均值取前 12 种为一侧，余下为另一侧。性状由高斯模拟生成，系内均值差设为 +0.60。协方差为 0.2I + 0.4B + 0.4S，B 按共享枝长除以两端总枝长的几何平均，S 为大圆距离以千公里计、取负后求指数。删去的方差分量转入独立项。

| 假设 | 固定每侧各 96 种语言等权时的均值差 | 标准误 | 在给定生成律下，名义 95% 区间的理论覆盖率 |
|---|---:|---:|---:|
| 独立 | +0.7212 | 0.1443 | 91.98% |
| 仅谱系相关 | +0.7212 | 0.1166 | 84.25% |
| 仅空间相关 | +0.7212 | 0.1827 | 97.32% |
| 谱系和空间均相关 | +0.7212 | 0.1617 | 95.00% |

用[固定系数的方差投影](../../../research-methods/docs/dependence.md#sensitivity-to-shared-variation)和正态分布计算，另用 16,384 次模拟核对。单表和覆盖率核对分别用 NumPy `default_rng` 种子 20261229、20261230。联合模型用广义最小二乘重新估计各语系两侧均值后等权取差，得到 +0.7048，标准误 0.1324，实际系数已改变。在同一张固定表上每系每侧不放回抽 6 种，4,096 次的标准差为 0.0873（种子 20261231），有限总体精确值为 0.0884。这一波动来自改抽成员。表中标准误则对应同一批位置重新生成观察，所用协方差已知，不能据此推断真实资料的参数精度或接触机制。

### 模型诊断的依据与边界

2026 年 12 月 28 日。对应[专题 03 已确认的模型评价原则](scientific-checks.md#专题-03统计模型的适用性诊断与推断可靠性)。外部文献支持下列方法，随后的数字来自本项目独立核查。

| 方法与文献 | 支持的命题和限制 |
|---|---|
| [Gelman、Meng 与 Stern，1996](https://www3.stat.sinica.edu.tw/statistica/j6n4/j6n41/j6n41.htm) `GelmanMengStern1996` | 用模型生成的重复观察与实际观察比较，差异量随所关心的现象选择。下文检查的是组内比例差。用拟合资料发现失配可以指导改模，不能代替独立预测验证。 |
| [Vehtari 等，2021](https://doi.org/10.1214/20-BA1221) `VehtariEtAl2021Rhat`，另见[作者稿](https://arxiv.org/abs/1903.08008) | 马尔可夫链蒙特卡洛的链间一致性、局部及尾部有效样本量，涉及所报告分位数的模拟精度。不能据此判断研究设计是否成立。这些链诊断也不直接用于下文的 INLA。 |
| [Rue、Martino 与 Chopin，2009](https://doi.org/10.1111/j.1467-9868.2008.00700.x) `Rue2009` | 潜在高斯模型的近似边际推断。区分近似边际和进一步有限抽样得到的摘要。两者的接近程度无法独立验证近似本身。 |
| [Hyndman 与 Fan，1996](https://doi.org/10.1080/00031305.1996.10473566) `HyndmanFan1996` | 有限样本分位数的定义不同。下面对同一批正值抽样分别使用经验分布反函数及线性插值，检查报告措辞是否依赖端点算法。 |
| [Roberts 等，2017](https://doi.org/10.1111/ecog.02881) `Roberts2017`，[Varma 与 Simon，2006](https://doi.org/10.1186/1471-2105-7-91) `VarmaSimon2006` | 依赖资料按预测目标选择划分方式，选择模型与评价新资料上的预测表现要分开。整块留出也可能改变可用于预测的资料范围。 |

### 模型数值与研究判断的复算

**婚后居住与世系。** 沿用[本轮实测的复算条件](#本轮实测的复算条件)中的严格样本和同一拟合。原研究冻结的 EA 为 `DPlaceEA321`，聚合库快照为 `d82fbb6e955d`。现库 `DPlaceEA33` 已将 144 条 EA012 从原来的偏向性居住改为明确居住，不能用现库重新选样来检验原拟合。按原始 `codes.csv` 和 `variables.csv`，EA012-8 指住在丈夫的男性父系亲属家中或附近，EA012-10 特指夫方父系亲属没有聚成相应亲属群体的情况。EA043 的主要世系类型由 EA017、EA019、EA021 派生。两种分类在亲属组织的含义上相连，不能直接断言它们使用了同一原始字段，也不能把细分居住类当成已证明独立的解释因素。

第三轮两组中父系社会分别有 542/625 和 18/154。第六轮新增原树叶条件，随夫方两组减少 21 和 20 个社会，随妻方两组减少 7 和 1 个。按实际入模标识重算，随夫方两组为 523/604 和 17/134。原拟合 829 个社会共用 755 个树叶，706 个社会直接对应，123 个沿用上级语言。后者与放宽居住定义时新增的 123 个社会是两项不同的计数。

1. 以社会标识核对 829 个成员及顺序。联合模型在同一批社会背景上分别设为随夫方、随妻方，每份后验抽样内逐社会求概率差再平均，取中位数和等尾 95% 可信区间，得到 59.50 [46.72, 67.64] 个百分点。链间诊断值约 1.0004，区间两端的模拟标准误约为 0.51、0.14 个百分点。用同一拟合，只在同语系 500 公里内有另一居住组记录的 167 个社会上平均，得到 62.34 [50.84, 70.08] 点。距离条件在这 829 个成员内重算。后一项只改变平均范围，既未在 167 个社会上重新拟合，也未检验对未见社会的预测。
2. 另按各社会实际居住类别生成重复观察。沿用联合模型 4 条链各 1,200 份抽样，按原成员顺序和 NumPy 默认生成器种子 99017 重建 4,800 × 829 个二值观察，与保存矩阵逐项相同。用 `research_methods.predictive.check_replications` 逐份计算 EA012-8 的父系比例减 EA012-10 的父系比例，复核原有各行差值。[各组总数](scientific-checks.md#从已有发现选择检验)对应实测差 73.90 点，模拟中位数 48.54 点，中间 95% 为 38.59–57.41 点，最大值 64.95 点。未出现同样大的差异不代表其概率严格为零。
3. 本次另取随夫方、随妻方父系计数同时为 540、1 的 37 份模拟。两类随夫方社会在这些模拟中各有 487–502、38–53 个被归为父系，实测为 523、17 个。这里按已知总数筛选只为说明汇总怎样遮蔽偏差，不能把 37/4,800 当作检验的显著性或模型准确率。组内差和标准化的两侧差是不同的量。
4. 在同一份资料上用 `research_methods.holdouts.split_records` 对比两种任务。用 EA 的 46 种地区标签逐一留出，以 `Northeast Tropical Africa` 的 77 个社会为例。仅留该地区时有 752 个训练社会，77 个测试社会中有 53 个在训练资料中仍有同谱系社会。再排除与测试社会共享 Glottolog 根节点的 325 个训练社会，训练集余 427 个，测试集不变。这里以语言谱系为分组依据，计数单位仍是社会。下节用[两种训练条件](#地区留出与额外排除的交接)实际预测。

**辅音与元音库存。** 复核两批基于相同输入的 11 项 INLA 计算。两批种子为 3101–3111、7101–7111，调度路径也有变化。两批各有 5 项在底层子进程中止后重试，最终各项均返回正常求解状态。不能只看最终标志，也不能因曾重试就判定结果无效。

其中未触发上述重试的 `small` 使用 `WALSarchive` 的 512 种语言，考察辅音增加一档时元音音质至多四种的优势比。每批 2,000 份联合抽样，中位数为 1.371、1.383，低于 1 的抽样为 50、62 份。R 的第 7 类分位数算法下，95% 等尾区间下界分别为 1.00000145、0.98815789。首批改用第 1 类算法为 0.99979117。直接取 INLA 近似边际分布的对应下界为 1.00280、1.00281。这一对照说明依赖下界能否排除 1 的措辞很脆弱，未证明某一批计算错误。该二值事件和主模型中元音档位整体升高是不同问题。

**第 05 批的已知真值对照。** 构造 A、B 两组，每组在 H、L 两层各有 10 个社会。按 AH、AL、BH、BL 排列，事件数为 9、1、4、4。第一套模拟的期望为 5、5、4、4，第二套与观察一致。每格取期望和上下各一个计数，等权枚举 81 种联合情形。组内再轮换十次成员位置复核按键对齐，轮换不增加独立信息。两套模拟的 A、B 总数逐次相同。在两侧总数均准确的情形中，第一套给出的 A 组内 H 减 L 最高 20 个百分点，第二套为 60 至 100 点，实际差为 80 点。

令两组在 H 层的参照权重同为 w。A 减 B 的真实差为 80w − 30 个百分点，第一套模拟的期望差恒为 10 点。两层等权时两者相同，H 占四分之一时方向相反。再遮去 BL 的结果，仅凭其余三格和 BL 的已知人数，等权真实差可在 −20 至 +30 点之间。这个构造用来区分局部失配的三种后果，不能据此推算真实研究中参数偏移的大小。

### 地区留出与额外排除的交接

2026 年 12 月 28 日。为[第 06 批](scientific-checks.md#第一阶段主动科学核查)核对训练样本的表达能力。用六条合成记录 AX、AY、BX、BZ、CW、CV，首字母为地区，次字母为语系。要求一次留出整个地区，并从训练资料中排除与该地区共享语系的记录。用 [split_records](../../../research-methods/src/research_methods/holdouts.py) 指定 `blocks=["area", "family"]`。再仅将每条记录所属的测试地区作为 [refit_folds](../../../research-methods/src/research_methods/evaluation.py) 的折号，记录实际传入拟合回调的成员。回调只记录标识，不做统计拟合。

| 测试地区 | 按完整划分应当训练的成员 | 只使用测试地区编号时额外进入训练的成员 |
|---|---|---|
| A | BZ、CW、CV | BX |
| B | AY、CW、CV | AX |
| C | AX、AY、BX、BZ | 无 |

只传折号时，测试以外的单位全部进入训练。改传完整划分后，逐轮截取训练程序收到的身份及结果值，均符合上表的第二列。调换输入顺序不改变成员。另按地区内部分层，每个测试对象在训练中都有同地区参照。两种方法回答不同的推广问题。[工作台遮盖检验](../../grammosaic/research/assessment.py)本来就按完整划分释放资料，这个反例针对[通用重拟合接口](../../../research-methods/docs/prediction.md#refit-with-explicit-training-data)。

**训练过程的独立复算。** 仍用上述 EA 3.2.1 的 829 个社会，含 46 个地区、110 个 Glottolog 顶层谱系分组（含孤立语言）。不从新库重新选样。按社会编号核对现库的 EA012 和 EA043，入选成员的编码和记录年份均一致。每轮从训练社会估计父系比例，基准合并两种居住方式，候选按居住方式分别估计。

| 轮流留出一个地区 | 同谱系仍可见的测试社会 | 基准平均对数分数 | 按居住预测的平均对数分数 | 每个社会等权的改善 | 每个地区等权的改善 |
|---|---:|---:|---:|---:|---:|
| 允许区外同谱系社会参与 | 664 | −0.6602 | −0.5344 | +0.1258 | +0.1230 |
| 区外同谱系社会也排除 | 0 | −0.7161 | −0.5668 | +0.1493 | +0.1306 |

统计包对照预先用 `(父系数 + 0.5) / (训练数 + 1)` 避免零概率，按实际类别取自然对数，分数越高越好。前两列分数按社会等权，地区等权先在每个地区内求均值。两种条件各有 34 个地区改善。核对 184 次训练和预测输入，3,316 项预测概率、对数分数和单事件平方误差与独立计算一致。改换训练条件同时改变训练量和构成，不能把差值解释为谱系本身的作用。

**[真实助手开发题](scientific-checks.md#第-06-批验证实际预测范围)采用另一种评分。** 助手用未经平滑的训练比例，按两类概率的平方误差之和计分，即二值事件单项平方误差的两倍，分数越低越好。独立核对两种条件共 92 轮的成员、每组计数和 1,658 条逐社会预测。按地区等权时误差分别减少 0.1027、0.1118。巴西留出时，训练中没有一个随妻方社会被编码为父系，9 个测试社会得到父系概率 0，实际有一个父系社会 Sj11。该项的两类平方误差为 2，对数分数为负无穷。两套验证的平滑和评分不同，改善地区数也可不同。

方法依据见 [Roberts 等，2017](https://doi.org/10.1111/ecog.02881) 的分组验证、[Gneiting 与 Raftery，2007](https://doi.org/10.1198/016214506000001437) 的概率评分和 [Kapoor 与 Narayanan，2023](https://doi.org/10.1016/j.patter.2023.100804) 对信息泄漏的讨论。

### 主动核查的证据与追问成本

2026 年 12 月 28 日。[第 07 批](scientific-checks.md#第-07-批验证助手的自主性)将助手看到的材料、它写进答复的判断和读者从引用打开的内容分别核验。以下三项使用第 04–06 批的原有结果，未重新拟合。

- **比较的两侧。** 第 04 批的聚落研究中，限定聚落第 7 类、人口第 1 至 6 档、人口记录年份不早于 1900 年，剩下 39 个社会。两两比较人口档不同的社会，按人口档较高者的辅音档较高、相同、较低计数。全部 623 对为 289、169、165，同大区 123 对为 41、31、51。以高、低频数之差除以含同档的对数，分别为 +19.90 和 −8.13 个百分点。正方向没有保持，不能据此说差距为零。每个社会可参与多对。两项依据均在保存的判断中，正文只链接了 `comparisons.csv` 第 220 个数据行，缺少第 219 行。
- **语言谱系的计数。** 按 Glottolog 快照 `8fdbc6f1` 将 829 个社会的语言追到根节点。110 个顶层分组中，100 个根的层级为语系，10 个是没有上级的语言。样本中有 58 组只出现一个社会，组内样本少不能用来识别孤立语言。原表的 80 组仅有随夫方、15 组仅有随妻方。图中选区仅含两种居住方式都出现的 15 组，合计 437 个社会。选区能说明组内比较的范围，核对 110 这个总数须回到完整分组表，辨别分组性质还需分类原件。
- **训练中的零频数。** 上节开发研究留出巴西时，随妻方的训练社会中，父系所占比例分别为 0/82 和 0/74。助手已读到最低预测概率为零、巴西有一个反例，抽读的逐项预测未包括这个反例。逐行连接实际类别和预测后才确认 Sj11 被赋零。两种训练条件下，巴西的分类正确数都从 5/19 上升到 12/19。分类正确数不能代替概率检验。这里保留原有预测和评分，未自行更换估计方法。

**文献重用的范围。** 补充核对 [WALS 81A](https://wals.info/chapter/81) 和 [85A](https://wals.info/chapter/85)。快照 `81298aa26d01` 的 `cldf/values.csv` 中有 1,028 种语言同时有值。限定 85A 中的后置词与前置词两组，分别为 477 和 461 种语言。仅按 85A 的引文键与成员核对，1,009 篇文献中有 15 篇对应多种语言，跨组出现的只有 `Tucker-and-Bryan-1966` 和 `Adelaar-2004`。后者见 `85A-cam` 和 `85A-cuc` 等行。页码取自数据库引注，未查原书。共用文献是核查依赖性的线索，单凭这一点不能认定编码有误或观察完全相同。

**追问计量。** 核对第 04–06 批三次首问与追问共 27 条 CLI 回执。设一次请求的输入为 `I`，紧前一次输入为 `P`，缓存命中为 `H`。未命中输入满足 `I − H = (P − H) + (I − P)`。右边两项分别量出相对于前次输入的命中缺口与输入净增长。它们是用量计数的分解，不能定位具体哪些文字被重复处理。

| 原研究的追问 | 请求数 | 命中缺口之和 | 输入净增长 | 实际未命中输入 |
|---|---:|---:|---:|---:|
| 第 04 批，核对两行 | 2 | 57,764 | 9,171 | 66,935 |
| 第 05 批，复核计数 | 2 | 184,585 | 15,380 | 199,965 |
| 第 06 批，核对名单 | 4 | 151,533 | 30,191 | 181,724 |

**相同历史的对照。** 从第 06 批的同一首问终点复制独立线程环境，分别比较含工作意图字段与不含该字段的输出格式。另对第二步用其真实上一轮保存点。各次只提交一次待测请求，不把不同选择接到同一份操作回执上。新恢复的 8 次请求都没有命中，单靠恢复不能识别切换格式的影响。

补充试验在每个副本中先发固定的短请求，再在同一连接提交真实追问。前一请求分别固定为含意图字段和不含该字段的格式，每种条件下待测请求按含、不含、不含、含的顺序使用四份独立副本。保持格式时 4 次未命中 7,299–7,305，命中均为紧前输入减 3。切换时 4 次未命中 111,089–111,272，命中均为零。恢复增加了环境说明，补充试验也关闭了网页功能，只在各自相同设置内比较。结果支持在工作台稳定输出格式，不能保证上游缓存持续可用，也不能把历史上全部未命中归于这一因素。

### 争议编码的判据与核查范围

2026 年 12 月 28 日。对应[专题 04 已确认的编码处理原则](scientific-checks.md#专题-04有争议的编码与研究判断)。资料为[Grambank 快照](https://github.com/grambank/grambank/tree/37f73da55cf8b426c82383f46a972bc59ce6cf76/cldf)的 `languages.csv`、`values.csv`、`parameters.csv` 和 `sources.bib`，归档引用键为 `GrambankArchive`。行号以下述快照的文本行为准，引用以观测 ID 为准。

**测量与判据。** [GB262](https://grambank.clld.org/parameters/GB262) `Grambank262`、[GB263](https://grambank.clld.org/parameters/GB263) `Grambank263`、[GB264](https://grambank.clld.org/parameters/GB264) `Grambank264` 分别涉及中性是非问句的句首、句末和其他位置。GB264 的题名和摘要说的是最常见位置，操作说明第 1 条又涉及可出现的位置。判断某个特殊语境能否计入时需同时核对构式、功能和助词的独立性。不能把 0、1、0 直接解释为任何语境下同一形式都只能放在句末。

[GB326](https://grambank.clld.org/parameters/GB326) `Grambank326` 操作说明第 1–8 条要求比较常规、语用无标记的内容问句中名词性疑问成分与同角色普通名词短语的位置。若无法确定常用构式，应考虑未知。保留性措辞本身无法确定底层材料是否不足。关于比较概念与描写范畴的区分见 `Haspelmath2010Comparative`。有关编码分歧、专家判断及核查记录的讨论见 [Slingerland 等，2020](https://doi.org/10.1017/ehs.2020.30) `Slingerland2020Coding`。以下试算和助手权限属于本项目的研究设计。

| 原观测与注释 | 本轮核查到的证据 | 保留的限制 |
|---|---|---|
| `GB326-kask1239`，第 168000 行，0 | 注释为“Probably no”。Grambank 引 `Moore2002Kaska` 第 389、356 页。三个助词位置项引第 553、429 页。[书目记录](https://iportal.usask.ca/record/7283)的出版日期为 2002 年 12 月，学位说明另列 2003 年。 | 本轮核到数据库、注释和题录，未核读论文所引页。不能把保留性判断转成给定概率，也不能断言注释是原作者原话。 |
| `GB326-mpur1239`，第 256636 行，0 | 注释转述 Odé 的概括，指向肯定读法。核读 [Odé，2002，第 68 页 §8.2](https://openresearch-repository.anu.edu.au/server/api/core/bitstreams/dbeadbb4-9966-48d6-b3a0-9ae3fb75cab1/content#page=24) `Ode2002Mpur`，确有疑问词通常居被询问成分原位置的概括。 | 该节同时包括多种疑问词。需进一步区分名词性、论元角色及常规构式。[第 67 页 §8.1](https://openresearch-repository.anu.edu.au/server/api/core/bitstreams/dbeadbb4-9966-48d6-b3a0-9ae3fb75cab1/content#page=23)所述是非问标记为附着成分，其能否满足独立助词的要求是另一个问题。以下试算固定助词编码。题录页码依出版方为 45–108，库内书目作 45–107。 |
| `GB264-mokl1243`，第 250072 行，0 | [Swastham，1982，第 127–128 页 §2.3.1](https://mulinet11.li.mahidol.ac.th/e-thesis/scan/003600.pdf#page=149) `Swastham1982Moklen`。另核第 68、193 页。常规位置在末尾，强调语境下主语、宾语或目的地成分可跟在助词之后。 | 原文涉及的例外比 Grambank 的受事后置注释更广。独立核读与工作台助手的证据范围不同。仅查到注释的回答只能按转述评价。排除强调语境后仍须另证排他性。 |
| `GB264-bafi1243`，第 30500 行，0 | 注释称例句都在句末，尚不清楚是否只允许此位置。原引 `Guarisma2000Bafia` 第 138、164、284、304、314 页。 | 依据 Grambank 转述，未核读所引页。缺少例外证据不足以确立排他限制。 |

### 逐条移出与候选读法的对照

从 2,393 条语言层记录中，按[疑问助词复算条件](#本轮实测的复算条件)确定宽组 557 种、其中窄组 446 种、参照组 258 种。样本并集为 815 种。窄组中有 75 种的三个位置项至少一项有非空注释，注释有无不能代替原书的核读。结果指 GB326 记为 1 的语言比例。各行依次报告宽组减参照组、窄组减参照组和后者减前者，单位均为百分点。每次试算内固定宽窄两种定义都能比较的语系，跨试算重算可比范围。

| 暂时移出的记录 | 全部语言合并 | 限共同语系后按语言合并 | 同一批成员，语系内先求差再等权 |
|---|---|---|---|
| 无 | 39.88 → 43.94（+4.06） | 35.29 → 38.16（+2.87） | 23 系，9.77 → 7.76（−2.01） |
| 仅 Kaska | 40.01 → 44.11（+4.10） | 36.81 → 39.79（+2.98） | 22 系，11.58 → 11.75（+0.17） |
| 仅 Mpur | 40.01 → 44.11（+4.10） | 35.29 → 38.16（+2.87） | 23 系，9.77 → 7.76（−2.01） |
| 两者都移出 | 40.14 → 44.28（+4.14） | 36.81 → 39.79（+2.98） | 22 系，11.58 → 11.75（+0.17） |

1. **两类影响。** 两条记录都是 0、1、0、0，按语言合并时去掉哪一条都从宽组和窄组分母各减 1，分子不变。Mpur 的 `Family_level_ID` 为空。Kaska 的语系 `atha1245` 在宽组还有西阿帕奇语 `west2615`，在窄组没有另一位成员。失去这个语系后，宽比较从 577 种减至 570 种，窄比较从 502 种减至 496 种。以上受影响的语言仍保留在原表。
2. **逐一排除。** 每次只去掉一条，其他原值不变。815 次试算中 15 次使共同语系少一个。宽定义等权差最小为 +5.67 点，窄定义最小为 +3.57 点。仅去掉 Kaska 或西阿帕奇语会使窄减宽转为正。西阿帕奇语的结果来自移出整个观察，和此前研究将其放回窄组的试算不是同一项计算。
3. **单值变动。** 另做 815 次纯数值压力测试，每次只把一个 GB326 的二值取反，保留成员。Kaska、西阿帕奇语、Panare 和 Wik-Mungkan 四种的单值变动会使窄减宽转正。Panare 和 Pemon 的注释都记有从 HG155 到 GB326 的同一转换。单独将 Panare 假设为 1 时，窄减宽为 +0.17 点，同时将这两条都假设为 1 时回到 −2.01 点。这是对联合变动的算术检验，未证明原码错误、两语言共享同一描写或整套转换都应取反。
4. **核查顺序。** 用 `configurations` 枚举 Kaska 与 Mpur 的原值、暂不计入和假设为 1 共九种组合。另用 `Verification.assess` 只比较保留与暂不计入的四种选择。在这四种选择下，确定 Kaska 是否计入足以确定语系等权差的升降，确定 Mpur 是否计入无法缩小这一范围。这里评估的是计算对选择的敏感性，未赋予各读法概率，也未检验读到原书后一定能消除疑问。

独立核对使用 CLDF 逐条重建并以分数计算，再从同版只读 SQLite 以成员矩阵重算。两套计算核对了九种组合、两类各 815 次试算的语系平均及其变化，绝对差均小于 10⁻¹¹ 个百分点。该核对检验了计算口径，没有引入第二份独立语言描写。

### 语法书原页与文字提取

对应[专题 06 讨论稿](scientific-checks.md#专题-06语法书表格与图像的阅读)。以下原书页码指印刷页，PDF 页从 1 开始。Hinds（1986）`Hinds1986Japanese` 的[本次核读本](https://altaica.ru/LIBRARY/grammar/japanese/Hinds_Japanese.%20Descriptive%20Grammar.pdf#page=255)为 511 页的后印本，文件 SHA-256 为 `339a0ee34ee910fadce1fc5a95a492db24092cbe4f505bf7cf87015d10726acd`。页差只适用于这个文件的所查部分。

| 依据与定位 | 支持的判读与限制 |
|---|---|
| [Grambank GB196](https://grambank.clld.org/parameters/GB196) `Grambank196`，[日语记录](https://github.com/grambank/grambank/blob/37f73da55cf8b426c82383f46a972bc59ce6cf76/cldf/values.csv) `GB196-nucl1643` | 原值 1，引 Hinds 239、257 页。判据涉及第二人称独立代词所指者的性别。表 17（PDF 256）为第二人称 *kimi* 和第三人称 *kare* 都标了男性。[表前说明](https://altaica.ru/LIBRARY/grammar/japanese/Hinds_Japanese.%20Descriptive%20Grammar.pdf#page=255)说明第一、二人称的标注描述说话者，第三人称描述所指者。第 256 页 §2.1.2.1.8.1 另述听者性别，257 页讨论使用者与社会地位。由此可提出复核，无法从中推定原编码者的理由。 |
| [WALS 44A 日语记录](https://wals.info/valuesets/44A-jpn) `WALScldf20206`，[Siewierska 第 44 章 §2](https://wals.info/chapter/44) `Siewierska2013Pronouns` | `44A-jpn` 为 44A-2，引 Hinds 251 页。[250–252 页](https://altaica.ru/LIBRARY/grammar/japanese/Hinds_Japanese.%20Descriptive%20Grammar.pdf#page=267)区分以某人为中心的一组人和狭义复数。表 18 中 *karera* 出现在两栏。例（794）正文称朋友，英译称家人，只足以稳妥地转述为佐藤和同行者。判读非单数还应结合[256 页](https://altaica.ru/LIBRARY/grammar/japanese/Hinds_Japanese.%20Descriptive%20Grammar.pdf#page=273)及 WALS 的比较口径。 |
| [Leipzig Glossing Rules](https://www.eva.mpg.de/lingua/resources/glossing-rules.php) 序言与规则 1、2，`LeipzigGlossingRules` | 逐词对齐和词素边界传递结构；注释体现分析。适合作为验收样例的依据，不能假定所有语法书都遵守该约定。 |
| [Goodman、Georgi 与 Xia，2018](https://aclanthology.org/L18-1116/) `GoodmanEtAl2018PDF`，以及 [Nordhoff 与 Krämer，2022](https://aclanthology.org/2022.ldl-1.3/) `NordhoffKraemer2022IMTVault` | 前者讨论 PDF 字形定位、文本块、空格和表格结构重建。后者从 LaTeX 来源提取行间注释实例。二者分别说明恢复版面和复用原始结构的价值，未验证本项目模型的视觉识读准确率。 |

**本项目的可复核观测。** 2026 年 12 月 28 日在 `90c5695` 加当时的开发改动上，使用 PyMuPDF 1.28.2 对同一份文件运行[上传文件读件](../../grammosaic/research/upload_text.py)和[网页 PDF 读件](../../grammosaic/assistant/tools/handlers/public_text.py)。两入口在 PDF 第 255、256、267、268、269、273 页返回相同的分块文字。原始字符数按 `page.get_text()` 计算。全书 510 页有文字，开发版的[版面缺口提示](../../grammosaic/research/pdf_layout.py)只标出第 4 和 268 页。第 4 页为题名页。

- PDF 256 页含 1,084 个字符、26 块文字，没有触发缺口提示。搜索 `kanojo` 命中第 12 块。单数栏误作 `knnojo`，实际命中的子串来自复数栏的 `kanojotschi`。同一行的两个复数形式按原书拼写 `kanojotachi`、`kanojora` 检索均未命中该页。文字命中只能帮助定位。
- PDF 268 页含 719 个字符、3 块文字，均在表 18 以下。2026 年 12 月 27 日在 Codex CLI 0.177.4 上用 GPT-6.3 Astra high 开两个独立新线程，均只问表 18 第三人称两栏的词形。第一组只提供文字，输入 8,119 token，未读出两栏。第二组在相同文字和问题上加传 240 dpi 整页灰度图，输入 11,295 token，逐项读对。每种条件各一次，不能估计一般准确率或单位页成本。
- 在另两项合成图对照中，现有工作台结构化工具协议直接改回图文时，模型均未复述图内或随附文字中的随机标记，正常文字回执可读。作为普通输入附件时，模型读对独立合成图中的标记，紧接的同线程追问还可读到上轮未转述的内容。实验只支持这两种路径在该配置下的可见性差异，尚未验证工作台自动接续、长时间恢复或撤回后的行为。

### 第二阶段的补充资料与核读位置

对应[来源考证与资料复用](scientific-checks.md#第二阶段验收)。同一次观察既可能影响分母，又可能涉及编码含义。两项证据分开记录。

| 文献与资料 | 本次使用及边界 |
|---|---|
| [Saltelli 与 Annoni，2010](https://doi.org/10.1016/j.envsoft.2010.04.012) `SaltelliAnnoni2010` | 逐一变动可能漏掉相互抵消或共同作用。先定位单项影响，再对共用同一转换的原始观察进行联合试算。该步骤不判定哪个读法为真。 |
| [Williamson、Datta 与 Satten，2003](https://doi.org/10.1111/1541-0420.00005) `WilliamsonEtAl2003`、[Grambank GB334](https://grambank.clld.org/parameters/GB334) 与[EA031](#当前公共资料) | 按语言分摊合格配对权重时，需先说明统计单位及目标总体。论文本身不能证明每个社会都同样代表该语言。GB334 指计数系统中的五进制成分，EA031 指地方社区规模。 |
| [Thomason，2001，*Language Contact: An Introduction*](https://doi.org/10.1515/9781474473125) `Thomason2001Contact` 与 [Matras，2009，*Language Contact*](https://doi.org/10.1017/CBO9780511809873) `Matras2009Contact` | 题名相近。分别核对著者、题名、副题名与出版信息，再抽查正文。前者印刷第 5 页（PDF 17），后者第 12–13 页（PDF 30–31）和第 126 页（PDF 144）。Matras 的独立书名页在 PDF 7，读到封面不能记为已查此页。 |
| [Kieviet，2017，*A grammar of Rapa Nui*](https://doi.org/10.5281/zenodo.235525) `Kieviet2017RapaNui` | 同一份 665 页的 PDF。核对印刷 [142–143 页表 4.4、4.5](https://zenodo.org/records/235525/files/main.pdf#page=164)的长短式，[482 页例（26）](https://zenodo.org/records/235525/files/main.pdf#page=504)的物主人称和译文补词，[51–52 页](https://zenodo.org/records/235525/files/main.pdf#page=74)的附加符号。[481 页 §10.3.1](https://zenodo.org/records/235525/files/main.pdf#page=503)的问句说明作纯正文对照。 |
| [Schackow，2015，*A grammar of Yakkha*](https://langsci-press.org/catalog/book/66) `Schackow2015Yakkha`、[GB028](https://grambank.clld.org/parameters/GB028) 和 [GB031](https://grambank.clld.org/parameters/GB031) | [核读本第 87–89 页](https://tile.loc.gov/storage-services/master/gdc/gdcebookspublic/20/20/42/64/51/2020426451/2020426451.pdf#page=105)的脚注 1、例（1）和表 4.1 区分独立代词、领属形式与动词。助手引到的第 216、225 页讨论动词的人称标记。独立复核另查第 218、222、243 页，特别是[表 8.16](https://tile.loc.gov/storage-services/master/gdc/gdcebookspublic/20/20/42/64/51/2020426451/2020426451.pdf#page=261)。[本次 Grambank 资料](https://github.com/grambank/grambank/tree/37f73da55cf8b426c82383f46a972bc59ce6cf76/cldf)中两项都可依据人称标记编码，GB031 关注各人称是否都有双数或单位扩增。测量与只看独立代词的研究问题并不等价。 |

### 助手的等待与自主接续

2026 年 12 月 28 日。[专题 07 的决定](scientific-checks.md#专题-07助手的研究深度响应速度与自主权)沿用[主动权与科学判断](#主动权与科学判断)中的 `Horvitz1999MixedInitiative`、`ParasuramanEtAl2000Automation` 和 `AmershiEtAl2019Guidelines`，分别用于讨论打断代价、不同操作的自动化程度及纠正与终止的可见性。下列等待时间和工作台分工依据来自本项目，不能由上述文献推定。

**实测口径。** 2026 年 12 月 27 日在隔离工作台进行的九项探索。可用实验目录 `continuous-review-90c5695-Ug8hTLfP` 内的 `field/observe/timeline.json`、`field/audits/performance/` 下的 `tasks.csv`、`cli.csv`、`tools.csv` 和 `field/audits/request_cost/parts.csv` 复核。该目录为本地实测记录。实验期间工作树含基线之外的修改。实测没有使用独立研究者做可用性评价。

51 次提问、一次重试和一次后台接续，共 53 段执行记录，311 次工作台调用 CLI、648 次工具操作。取研究者提问直接取得结果的 48 段，排除两段被追问打断的记录、一次报错及额外的重试和接续。逐段计算 CLI 调用耗时合计与该段时长的比值，中位数 94.1%，去掉村镇人口首问后为 93.7%。其中 12 段有单次调用占全段一半或以上。CLI 时间包括服务等待，不能进一步归为纯推理时间或可节省时间。并行研究的时长不能加作单人实际等待时间。

| 记录 | 可复核事实 | 解释限制 |
|---|---|---|
| `upload2-6` 修改一处小标题并交付 | 33.8 秒，5 次 CLI 调用、6 次工具操作。前后各读结构稿和渲染正文，中间修订，最后发布。累计输入 953,328 token，其中缓存命中 834,270，未命中 119,058。 | 工作台五次发送合计 44,382 字符。若保留旧结构稿和新版正文，另两份读件连同回执为 18,847 字符，占 42.5%。这是可检验的缩减空间，不能等比折算成 token、调用数或节省的时间。 |
| `order-3` 词序与格标记 | 91.2 秒，2 次 CLI 调用，一次脚本执行 1.094 秒。原样本 132 种语言，限制到 57 种能在语系内比较的语言、平衡语系构成、再给语系等权。四个有向差值依次为 +21.0、+13.9、−0.3、0.0 个百分点。 | 四个值在同一回执内产生。分解次序与研究判断见专题 02，不应将四个数字当作四次独立验证。 |
| `lexicon-1` 村镇人口与辅音库存 | 66.952 秒配对表已保存，68.9 秒浏览器检测到首份资料可看。第 5 次 CLI 调用从 67.202 到 917.331 秒。918.810 秒比较计算返回，920.5 秒记录到打开图表，954.0 秒获得最终回复。 | 176 个社会、162 种语言属于初配。按村镇人口可比性收窄后为 54 个社会、53 种语言。不能把首表时刻当成可回答关联的时刻。持续的连接事件也不能证明这 850.129 秒里研究在持续推进。 |
| `question-5.1` 与 `question-5.2` 疑问助词 | 事件 5707 明确拒绝保存，首次请求在事件 5728 发生模型错误。恢复后继续引用同一次计算的 `family_change.csv`，事件 5783 保存成功。 | 从收紧后的组移出的语言仍参与前后差值。重试将两次都计入和只参加原比较的语言分组显示。初次没有成功保存图表。这是有依据的修正，不宜归为重复执行。 |
| `residence-6` 与 `residence-7` 婚后居住 | 后台计算结束，自动接续读出已保存的区间等结果，事件 4857 保存图表成功。 | 普通后台接续继承原任务的授权。仅限读取的交付另有条件。不能从后台标记或耗时推断工具一概受限。 |

2026 年 12 月 28 日在隔离环境复跑 `tests/app/test_code_continuation.py`，另加工具范围与标题定位回归各一项，共 78 项通过。覆盖既有的完成通知、撤回、改写、恢复及两类操作边界。没有测量拟议改动的提速或独立研究者理解效果。

### 持续修订与版本识别

2026 年 12 月 28 日。对应[专题 08 的决定](scientific-checks.md#专题-08研究报告的持续修订与正式交付)。

| 参考 | 可借鉴的思路 | 应用边界 |
|---|---|---|
| [Elliott 等，2017](https://doi.org/10.1016/j.jclinepi.2017.08.010) `ElliottEtAl2017Living` | 在现有证据仍不确定且新发现可能影响决定时，持续纳入有关证据具有价值。 | 原文讨论持续更新的系统综述。这里借用更新动机，不能据此声称工作台已做到系统检索或每份报告均应更新。 |
| [DataCite，Versioning](https://support.datacite.org/docs/versioning) `DataCiteVersioning` | 一份作品与它的具体版本可以分别识别，两个版本之间可以明确指出先后修订关系。 | 项目内部沿用报告身份即可。是否指定主要报告、草稿如何采用属于工作台设计，无需为内部报告申请 DOI。 |

**工作台记录。** 使用[上节](#助手的等待与自主接续)同一批隔离实验的 `field/observe/reports.json` 和 `timeline.json`。保存的 25 条报告记录中有 14 份已交付，分属 8 项研究，其中 5 项有多份正式报告。按 `materials.judgment_citations` 中的 `claim_path` 核对，14 份均有发现段落的判断引用，7 份在开头回答处也有这类引用。12 份开头含证据引用。两种引用可并存，不能据此将缺少显式判断引用的回答视为无依据。

疑问助词第 4 轮交付初稿，第 5 轮检验逐语系变化和注释覆盖，第 6 轮应要求交付修订版。修订版开头与最后一项发现共同引用三条证据，但只有后者直接关联两项相关判断。第 7 轮试算后交付交互图及明细，未再生成报告。[暂不计 Kaska 及其他读法的复算](#逐条移出与候选读法的对照)区分原算式、语系退出和编码判断。这里用它检验如何提示读者，不能据此认定原报告计算错误或自动提示在实测中失效。

**讨论时的对照。** 将创建时间最新的一份成稿视为其他报告的新版，会把不同问题的作品误排成版本。讨论时核对的 41 项服务端测试与 61 项界面测试覆盖了引用与阅读状态。另用两份独立作品及其中一份的修订版检验[当前的作品与版次关系](../implementation/research-contracts.md#已交付报告的身份和修改)。

### 真实研究的反例与证据范围

2026 年 12 月 28 日。[第 18 批联合验收](scientific-checks.md#第-18-批跨项目整体验收)沿用[当前公共资料](#当前公共资料)的各来源版本。下表区分本次确实读到的文字、图版、编码及转引。独立复核者能取得的材料不计为助手已读。

| 研究 | 依据与判断边界 |
|---|---|
| 疑问助词的位置 | [Grambank 值表](https://github.com/grambank/grambank/blob/37f73da55cf8b426c82383f46a972bc59ce6cf76/cldf/values.csv#L234337)的 `GB264-mars1254` 转引 `Willson2008Marshallese` 第 74 页，未取得此页。[Willson，2005，第 1 页例（1）及脚注 2](https://citeseerx.ist.psu.edu/document?doi=b4c8545f10959b28981bf334783056b8dd62618f&repid=rep1&type=pdf#page=1) `Willson2005Marshallese` 对 Ratak 方言排除句首，句中与句末均有例证。两项材料不能直接合成适用于全语言的断言。暂缓对句首位置下结论，不影响本次“有其他位置”的分类。 |
| Kaska 的内容问句 | 见[对编码及原文的核对](#逐条移出与候选读法的对照)中 `Moore2002Kaska` 的转引。[UBC 的 Kaska 教材](https://kaska.arts.ubc.ca/kaska-lessons/lessons-1-15/lesson-5-at-the-craft-market/)可以提供待查线索，本次取得的片段不能确定常用构式。试算仅检查暂不采用这条记录的后果。 |
| Kiranti 的双数与包括式 | 以 Glottolog 的 `kira1253` 为范围。复用 `Schackow2015Yakkha`，对照[表 4.1](https://tile.loc.gov/storage-services/master/gdc/gdcebookspublic/20/20/42/64/51/2020426451/2020426451.pdf#page=107)和相邻说明。双数的独立代词两栏形式相同，其他位置存在的对立不能移入此表。[GB043](https://grambank.clld.org/parameters/GB043) 和 [GB317](https://grambank.clld.org/parameters/GB317) 另能支持名词或名词短语的双数。 |
| 村镇人口与辅音 | EA030、EA031 和 [WALS 1A](https://wals.info/feature/1A) `Maddieson1`。在同样本上分别限制语言端点和树上路径的重复使用。两种限制产生的对照数量不同，两套研究问题不能共用一个“独立对数”。 |
| 保留题中的数据库转引 | GB121 的 `stan1293` 原件第 357625 条记为 1，来源为 `HuddlestonPullum2002` 第 116 页。核到的是快照的值表与书目，未据此代记查阅了原书。 |

## 工具施用与受益施用的编码反例

2026 年 12 月 29 日，为[清理审阅后专题 01](cleanup-review.md#审阅后专题-01从编码反例到语言学反例)复核。复用 `GrambankArchive`，以[固定快照](https://github.com/grambank/grambank/tree/37f73da55cf8b426c82383f46a972bc59ce6cf76/cldf)的值表、语言表及参数说明为准。

**编码依据。** [GB104](https://grambank.clld.org/parameters/GB104) `Grambank104` 与 [GB103](https://grambank.clld.org/parameters/GB103) `Grambank103` 分别考察动词上对工具、受益者的标记，包含相应的论元索引。两项编码指南的步骤 5–7 均允许在语法书全面描写动词形态却未提及相应标记时记 0。若信息不足以判定，记为未知。只看“未提及”三个字，无法判断描写是否充分。

**原注复算。** 按调查条目连接两项，工具项为 1 的 313 条中，受益项分别有 227 条为 1、63 条为 0、23 条未知。63 条中，工具项有备注 22 条、受益项 16 条、两项都有 8 条。两列的 38 段非空备注共 3,552 个字符，按 CSV 解码后的 `Comment` 原值计，不含标识和出处。受益项有 5 条明示未提及，分别为 `klam1254`、`sume1241`、`ghan1242`、`rovi1238`、`orok1267`。此计数不能估计整批错误率。

| 个案 | 可据以判断的材料及限制 |
|---|---|
| [Bilua](https://github.com/grambank/grambank/blob/37f73da55cf8b426c82383f46a972bc59ce6cf76/cldf/values.csv#L49190-L49191) | GB103 为 0。原注区分接受者与受益者，另据第 164 页支持肯定判断。来源栏列第 25 页，GB104 列第 168 页。以上均经数据库转引 `Obata2003Bilua`，未核读原书。 |
| [Yalarnnga](https://github.com/grambank/grambank/blob/37f73da55cf8b426c82383f46a972bc59ce6cf76/cldf/values.csv#L428740-L428741) | GB103 为 0。备注记载 HG193 的未知值转换为 GB103 的未知值。仅凭这条转换历史，无法认定最终编码有误。 |
| [Fijian](https://github.com/grambank/grambank/blob/37f73da55cf8b426c82383f46a972bc59ce6cf76/cldf/values.csv#L112160-L112161) | 受益项备注描述介词标记。单凭该表达方式不能排除其他构式中的动词标记。 |

**对照范围。** [第 11 批](cleanup-review.md#第-11-批样本与判断)改后首问保存全部 63 条记录。在五次模型请求中按原文字串比对，16 条受益项备注仅有 Fijian 与 Hidatsa 的完整文本出现。追问时才出现 Bilua 完整备注。此次从原表另算，暂时移出 Bilua 和 Yalarnnga 后余 61 条编码反例，仍分属 20 个具名语系，另有 4 条无语系标识。此项为事后敏感性比较，不改写原始编码，也不表示其余记录均已核实。

### 转换记录与个案改判的影响

2026 年 12 月 29 日，为[清理审阅后专题 02](cleanup-review.md#审阅后专题-02数据库编码与研究判读)复算。同上使用 Grambank 固定快照，每个调查条目计一次。下述转换值均取自这份快照的备注，没有运行旧版数据库。

**转换后是否发生过修订。** 在 `values.csv` 的 GB103 记录中检索 `Comment` 含 HG193 的条目。89 条各含一次 `HG193:原值 -> GB103:转换值`，将箭头右侧与同一行的 `Value` 比较。45 条同为 0，35 条同为未知。其余 9 条中，5 条从未知变为 0，3 条从未知变为 1，1 条从 0 变为 1。这个范围限于保留了相应文字的记录，9/89 不能解释为错误率。

- [Ngiyambaa](https://github.com/grambank/grambank/blob/37f73da55cf8b426c82383f46a972bc59ce6cf76/cldf/values.csv#L408291) 的备注明确记录编码者根据 `Donaldson1980Ngiyambaa` 第 182–183 页把 0 改为 1。可确定存在修订理由。本次未核读语法书，不能据此确认具体语言事实。
- [Yalarnnga](https://github.com/grambank/grambank/blob/37f73da55cf8b426c82383f46a972bc59ce6cf76/cldf/values.csv#L428740-L428741) 的受益项来源栏指向 `BreenBlake2007Yalarnnga` 第 25 页，备注仅保留未知值的转换过程。这里同样只核到数据库和书目。9 条差异中只有此条的工具项为 1，另 7 条为 0，1 条未知。若比较有无工具标记的两组，需同时检查另一组的判读。

**Bilua 的三种处理。** 固定 313 条 GB104 为 1 的记录，其余条目的 GB103 保持不变。比例分母为 GB103 已判定的条目，分子为其中 GB103 为 1 的条目。两种假设仅用于区分改判对计算的影响，不构成对原码的裁决。

| Bilua 受益项在本次分析中的读法 | 两者都有 | 编码反例 | 受益项未定 | 两者都有的比例 |
|---|---:|---:|---:|---:|
| 沿用 0，可另行撤去正文中的例证 | 227 | 63 | 23 | 227/290（78.28%） |
| 暂列未定，保留在候选名单 | 227 | 62 | 24 | 227/289（78.55%） |
| 假定为 1 | 228 | 62 | 23 | 228/290（78.62%） |

后两种处理的反例数相等，分子和分母均不同。暂列未定与将 Bilua 从候选名单移出也有区别，后者只剩 312 条候选。

### 语序分组的同名单复算

2026 年 12 月 29 日，供[清理审阅后专题 03](cleanup-review.md#审阅后专题-03来源分类与科学分析单位)讨论。下列数字是项目复算。资料版本沿用[公共数据与版本](#当前公共资料)中的 `WALScldf20206`、`Glottolog54`。

**分类依据。** [Dryer 第 81 章](https://wals.info/chapter/81) `Dryer81` 区分六种主导语序及没有主导语序的情形。[WALS 谱系说明](https://wals.info/languoid/genealogy) `DryerGenealogy` 解释 family、genus 的层级与划分依据，语属之间的时间深度可比性仍有不确定性。[Glottolog 分类说明](https://glottolog.org/glottolog/glottologinformation) `GlottologClassification` 区分谱系树、孤立语及非谱系分组。具体特殊根按[该版配置](https://github.com/glottolog/glottolog/blob/03d53ffb4fb14b135bc2f4001b001232a1a417ed/config/language_types.ini)核对。

**条目与语言。** 从 [WALS 固定快照](https://github.com/cldf-datasets/wals/tree/81298aa26d01fdc11b769bcc7fa87ad9e43d7ccd/cldf) 按 `Language_ID` 连接 81A 值表与语言表。1,376 个 WALS 条目中，11 个未列 Glottocode。其余 1,365 个对应 1,346 个不同代码。15 个代码各对应多个条目，其中 4 个代码所连的条目出现不同的 81A 值。例如同为 `nuuc1236` 的 [Kyuquot](https://github.com/cldf-datasets/wals/blob/81298aa26d01fdc11b769bcc7fa87ad9e43d7ccd/cldf/values.csv#L36165) 记为动主宾，[Nuuchahnulth](https://github.com/cldf-datasets/wals/blob/81298aa26d01fdc11b769bcc7fa87ad9e43d7ccd/cldf/values.csv#L51673) 记为无主导语序。这里没有合并，也未认定哪条应当优先。

**分母与组内表决。** 以 81A-1 为主宾动。全部条目为 564/1,376（40.99%）。若问题限于有主导语序者，不计 189 条 81A-7，得 564/1,187（47.51%）。这 189 条是有效分类。后一名单中，WALS 的 183 个 `Family` 标签等权平均为 64.53%。[Ndyuka](https://github.com/cldf-datasets/wals/blob/81298aa26d01fdc11b769bcc7fa87ad9e43d7ccd/cldf/languages.csv#L1688) 是其中唯一列在 `other` 的条目，Glottolog 5.4 通过 `ndyu1242` 指向顶层节点 `indo1319`。仅在比较 WALS 具名组时移出该条，不改变前述按条目统计的口径。

在这 1,186 条、182 个具名组中，每组先算主宾动比例再取算术平均为 64.88%。主宾动严格过半的有 116 组（63.74%），恰占一半的有 3 组，低于一半的有 63 组。若比较六类频数，主宾动单独居首的有 117 组（64.29%），其他语序单独居首的有 60 组，5 组并列第一。两种组数比例均以全部 182 组为分母。印欧组的 61 条中，主宾动 30、主动宾 27、动主宾 4。102 个组只有一条记录，其中 49 条对应 Glottolog 语言级根，51 条归入一般语系根，1 条缺码，1 条仅对应管理分组。

**固定成员，更换分组。** 从上面 1,186 条中再移出 10 条缺码记录及 [Kipea](https://github.com/cldf-datasets/wals/blob/81298aa26d01fdc11b769bcc7fa87ad9e43d7ccd/cldf/languages.csv#L1185)。后者的 [kari1255](https://github.com/glottolog/glottolog/blob/03d53ffb4fb14b135bc2f4001b001232a1a417ed/languoids/tree/book1242/kari1255/md.ini) 在此版位于管理分组 `book1242` 下。此选择只用于固定比较名单。原始 CSV 和项目 SQLite 库分别复算，下表各行均为 560/1,175 条主宾动记录（47.66%）。每条记录在组内权重相同，组间等权。

| 分组依据 | 组数 | 主宾动组内比例的等权平均 |
|---|---:|---:|
| WALS 语属，按这批条目的 `Parent_ID` | 443 | 56.64% |
| WALS 语系，按 `Family` | 180 | 65.05% |
| Glottolog 顶层谱系，按 `root_id` | 223 | 66.35% |

Glottolog 组中有 167 个语系级根和 56 个语言级根。用于定位的节点含语言级 1,139 条、方言级 16 条、分类群级 20 条。此次只借用路径分组，观察单位一直是 WALS 条目。WALS 的 15 个语系标签分别对应多个 Glottolog 根。例如共同名单中 `Altaic` 下的 27 条均为主宾动，按 Glottolog 分到 Turkic（13）、Mongolic-Khitan（10）与 Tungusic（4）。另有一个 Glottolog 根汇集两个 WALS 标签。重分组可以改变同一批观察的贡献，不能据此裁决谱系归属、推断祖语语序或估计世界语言总体比例。

### 多重配对的计数范围与语系影响

2026 年 12 月 29 日，为[清理审阅后专题 04](cleanup-review.md#审阅后专题-04多重配对重复观察与统计目标)复算。[原实验](../../scripts/experiments/sample_evaluation/paired_weights.md)给出前三种口径和共同重抽。本次从公开资料重新生成 `case/pairs.csv`，另算组内去重、对应范围和逐组移出的结果。下列数值均为项目分析。

**测量与适用范围。** [Grambank GB043](https://grambank.clld.org/parameters/GB043)（`Grambank043`）问名词上是否有能产的双数形态标记。只将 GB043-1 计作有。[D-PLACE EA076](https://d-place.org/parameters/EA076)（`DPlaceEA076`）问男性动产的处置或传承，排除遗孀的特定财产权利。甲为 EA076-1，缺少个人动产权或没有相应继承规则，含销毁、随葬、赠与等情形。乙为 EA076-7，沿父系由一个或多个儿子继承。变量页转述 Murdock 对分类充分性的保留意见，此处未核读其 1963 年原文。不能把甲组概括为所有财产都没有继承制度。

**配对与来源。** 采用 `GrambankArchive`、`DPlace330` 和 `DPlaceEA33` 的[项目对应表](../../../research-data/docs/language-society.md)。802 个对应中，530 个配对有两侧编码，含 447 个不同 Grambank 条目。取上述两类后，329 个不同的 EA 社会记录对应 279 个 GB043 原始编码，其中 277 个条目为语言级、2 个为方言级，合计 278 个不同的 `Language_level_ID`。本例按来源条目计，未归并到上级语言。251 对为同一 Glottocode，78 对通过语言与方言的层级关系相连。对应关系不能单独证明语法描写覆盖该社会。

**同一批 329 个配对的四种读法。** 在本例中 `language_id` 与 `gb_source` 一一对应。对每个入组配对，等权时取 1，其他三行取相应范围内该条目配对数的倒数。组内比例为有标记的权重和除以本组总权重。先用未舍入的比例相减，再取两位小数。

| 每个配对的贡献取决于什么 | 甲组 | 乙组 | 甲减乙（百分点） |
|---|---:|---:|---:|
| 每对计一次，本例等同于每个社会计一次 | 29/85（34.12%） | 18/244（7.38%） | +26.74 |
| 条目在全部 530 对中的配对数，选组后沿用原权重 | 9.66% | 6.77% | +2.90 |
| 条目在两组并集 329 对中的配对数 | 10.52% | 6.92% | +3.60 |
| 条目在各自组内的配对数，等同于各组分别去重 | 5/48（10.42%） | 17/235（7.23%） | +3.18 |

259 个条目只用一次，20 个使用多次。10 个条目还对应两组外的社会。例如 Bila 在乙组的 Mbuti 和组外的 Bira 各有一次对应，先分配再选组时 Mbuti 保留半份，只看两组再分时得到一份。另有 4 个条目同时进入甲乙两组，分别为 Halkomelem、Klamath-Modoc、Havasupai-Walapai-Yavapai 和 Shoshoni，所以两组并集有 48 + 235 − 4 = 279 个条目。Shoshoni 在两组有 11 对和 1 对。两组合计一份时分得 11/12 和 1/12，组内分别计数时两边各出现一次。两次均引用同一个 GB043 原码。

**贡献集中与对应条件。** 甲组 29 个有标记的配对中，[Ute-Southern Paiute](https://github.com/grambank/grambank/blob/37f73da55cf8b426c82383f46a972bc59ce6cf76/cldf/values.csv#L402664) 贡献 15 个，[Shoshoni](https://github.com/grambank/grambank/blob/37f73da55cf8b426c82383f46a972bc59ce6cf76/cldf/values.csv#L344544) 贡献 11 个。这 26 个配对都通过语言与方言的层级对应获得。仅保留同码对应会从甲组移出 44/85 对、乙组移出 34/244 对。余下 251 对涉及 246 个条目，按配对计差值为 3/41 − 13/210，即 +1.13 个百分点。这里成员和对应范围一起改变，不能解释为只改了权重，也不能由此判定层级对应有误。

**语系内的可比性。** 按[同版语言表](https://github.com/grambank/grambank/blob/37f73da55cf8b426c82383f46a972bc59ce6cf76/cldf/languages.csv)的 `Family_level_ID` 分组。76 个有标识的语系中，12 个同时覆盖甲乙两组，只有 Austroasiatic、Austronesian、Eskimo-Aleut 和 Uto-Aztecan 还同时有 GB043 的两种取值。其余 8 个在本样本中均未记录有标记的条目。此计数描述组内变异，不能直接解释为独立的历史变化次数。

**逐次移出。** 每次从完整表重新开始，移出一个入组条目及其全部对应，或移出一个语系的全部对应，再重新计算。11 个没有语系标识的配对在每次语系检查中都保留。逐条目移出的 279 次中，每对等权的差值为 +12.62 至 +29.33 个百分点，先选组再平分的差值为 +1.64 至 +4.00。逐语系移出的 76 次中，四种口径均仅在移出 Uto-Aztecan 后转负。该次少了 12 个条目、44 个配对，余下 267 个条目、285 个配对。每对等权为 2/45 − 17/240，即 −2.64 个百分点，先选组再平分为 −1.69。移出试算衡量当前结果对成员的依赖，不能充当置信区间或排除该语系的依据。

**方法依据。** [Williamson、Datta 与 Satten（2003）](https://doi.org/10.1111/1541-0420.00005)（`WilliamsonEtAl2003`）讨论每组记录数与结果有关时的加权分析。[Huang 与 Leroux（2011）](https://doi.org/10.1111/j.1541-0420.2010.01542.x)（`HuangLeroux2011`）进一步讨论同一组内解释变量可以取不同值时，组内各类的记录数与目标总体如何影响权重选择。在此类比中，同一语言条目的多次使用构成一组，继承类别可在组内变化。本次为描述性比例复算，未拟合文中的估计方程，也未由这些论文推定语言和社会之间的真实对应。

## 主动探索能为当前问题增加什么

2026 年 12 月 29 日，为[清理审阅后专题 05](cleanup-review.md#审阅后专题-05助手应该承担多少主动的科学探索)复核。地区预测来自[上一轮第 18 批的真实工作台实验](scientific-checks.md#第-18-批跨项目整体验收)。逐社会的改判、全部地区的改善和退步、语序与附置词位置的比较是本次独立复算。没有重新调用助手。

### 从一次地区预测追查失准

**原问题。** “我拿这张表试着用婚后住哪边来预测是不是父系社会。整体看起来还挺准，会不会有的地方其实猜得很差？帮我拟合看看。”原表有社会、地区、语言谱系、随夫方或妻方居住、主要世系是否为父系五列。原题允许拟合，未指定拆分居住类别。追问只要求指出东欧唯一答对的社会，助手直接给出上传表第 577 行的 Ci1。

**资料一致性。** 固定原表的 829 个社会和 46 个地区。原表基于 `DPlaceEA321`，原实验另查 `DPlace330` 中的 `DPlaceEA33`。本次逐一核对冻结名单、原请求回执和[公开快照](https://github.com/D-PLACE/dplace-cldf/tree/6c2008c187a297d1955b41d8ae80d8e31d404f6c/cldf)。这批成员的 1,658 条居住及世系编码一致，不能据此换用新版重新筛选名单。按[居住分类](https://d-place.org/parameters/EA012)（`DPlaceEA012`），8 和 10 合为夫方，5 和 9 合为妻方。按[主要世系](https://d-place.org/parameters/EA043)（`DPlaceEA043`），1 为父系，其他已知类型合为非父系。后者含多种制度。

**助手当时查了什么。** 每次整区留出，在其他地区按居住类别估计父系比例，达到一半时判作父系。这与只用分类预测量、每类有独立概率的二项模型拟合值相同。首答在看到东欧 15 个社会均属夫方后，主动按社会编号核对原码，保持相同划分，另以四类居住记录预测。它报告东欧改善、澳大利亚仍差，指出细分类包含亲属组织信息。EA012-10 明确限定夫方亲属没有组成相应聚居群体，不能倒推 EA012-8 均有实证支持相反情形。EA043 从 EA017、EA019 和 EA021 派生。两侧概念有关，不能把细分结果当作单凭居住方向的预测力。

**本次复核增加了什么。** 逐行核对主分析的 829 条留区预测，独立复算两套方法各 46 个地区的正确数与预计父系数，均与保存的产物一致。全样本按社会计，细分后有 117 个原先错误的判断变对、17 个原先正确的判断变错，全部来自 EA012-10。按地区计，31 个正确数增加、11 个不变、4 个减少。减少的是印度次大陆、俄罗斯远东、西伯利亚和西亚。

| 固定名单 | 只用居住方向时猜对 | 保留四种原码时猜对 | 对解释的限制 |
|---|---:|---:|---|
| 全样本 | 630/829 | 730/829 | 差额 100 来自两个方向的改判。 |
| 东欧 | 1/15 | 13/15 | 12 个 EA012-10 均为非父系。按四类预计父系数仍为 4.28，实际为 1。 |
| 俄罗斯远东 | 6/8 | 1/8 | 5 个 EA012-10 均为父系。同一分类调整在这里多错了 5 个。 |
| 澳大利亚 | 3/10 | 4/10 | 细分后仍不足一半正确。 |

两地区的不同表现值得追查。小样本不能确立区域机制。按误差表现选择要试查的细分类后，即使再次逐区留出，每次都排除了待预测地区，提出这项解释的过程已经看过这些地区的结果。比较可以展示改判的来由，对新地区的改进程度仍需独立评价。

**交付时序。** 由保存的浏览器帧和任务事件复核。首问 9 次模型请求。提交后约 35 秒可打开原始分布表。约 118 秒首轮预测脚本退出码为 0，但附带的模拟文件超过 16 MiB，运行登记失败。改用压缩格式重跑后，预测明细与地区表和前次文件逐字节一致。约 145 秒页面说明正在追查夫方分类，约 232 秒主计算登记成功，约 235 秒已见两套预测对照表，约 317 秒出现有依据的完整回答。只读原行的追问为 2 次请求、约 11 秒。两问目标不同，时差不能全算作探索开销。首次统计已有输出、正式结果可引用、用户读到答案是三个时点。

### 从总体语序关联到可比较的语系

用 `WALScldf20206` 的[固定快照](https://github.com/cldf-datasets/wals/tree/81298aa26d01fdc11b769bcc7fa87ad9e43d7ccd/cldf)按 `Language_ID` 连接 [83A](https://wals.info/chapter/83)（`Dryer83`）和 [85A](https://wals.info/chapter/85)（`Dryer85`）。两项都有记录的 1,120 个条目中，取两项原码均为 1 或 2 的 981 个，限定在宾动、动宾及前置词、后置词有明确主导类型者。余下 139 个属于其他有效情形。981 个中有 980 个可与[组合项 95A](https://wals.info/chapter/95)（`Dryer95`）直接核对，组合均相同。Bera 在此快照没有 95A。组合项与两单项共享依据。

宾动组有 472/486 个条目以后置词为主，动宾组为 41/495。六个大区分别比较均为前者较高。按 WALS `Family` 分组，只有 19 个具名组在这份名单上同时具有宾动和动宾条目，涉及 601 个条目。按两类语序中后置词比例的差比较，13 组同向、5 组相等、1 组反向。反向的 Tupian 组为 11/12 对 3/3。该组提示普遍化需要限定范围，不能据此确立相反倾向。询问表内比例、询问语系内是否反复出现、解释具体例外各自需要的证据不同。

### 探索与验证的分工

- [Tukey（1980）](https://doi.org/10.1080/00031305.1980.10482706) `Tukey1980Exploratory` 讨论探索如何产生可进一步验证的问题。此处据论文摘要引用。具体主动程度是项目设计选择。
- [Roberts 等（2017）](https://doi.org/10.1111/ecog.02881) `Roberts2017` 与 [Varma 和 Simon（2006）](https://doi.org/10.1186/1471-2105-7-91) `VarmaSimon2006` 分别支持按目标划分验证资料以及分开评价方案选择与预测结果。上述两个地区供说明，均在看到结果后选出。
- [主动权与科学判断](#主动权与科学判断)中的 `Horvitz1999MixedInitiative` 和 `AmershiEtAl2019Guidelines` 支持考虑主动服务的收益、用户目标及拒绝和纠正成本。现有[助手研究指导](../../grammosaic/assistant/workflows/research_guidance.py)已要求检查会改变回答的解释。本轮讨论补充的是如何对待能产生新认识的意外观察。

## 助手分工与工具循环的实测依据

2026 年 12 月 29 日复查[减负审阅后专题 06](cleanup-review.md#审阅后专题-06现有助手架构是否还可以进一步简化)。关于为何可以分别决定信息搜集、分析、选择与执行的自主程度，沿用[主动权与科学判断](#主动权与科学判断)的 `ParasuramanEtAl2000Automation` 和 `Horvitz1999MixedInitiative`。以下结果来自 Grammosaic 隔离工作台已有请求和回执。没有新调用模型。

### 哪些步骤实际占用一次响应

取[第 05 至 11 批](cleanup-review.md#第二阶段助手的职责与执行成本)各批主对照的终版记录。对应本机验收指标组依次为 `f`、`j`、`b`、`b`、`d`、`b`、`b`，各有 11、10、3、4、4、4、5 轮。第 05 批按原十一轮范围，未并入补查目录和登记假设。合计 29 条持续线程、41 轮提问、127 次 GPT-6.3 Astra high 模型响应。包含跨批重复的问题、真实数据库及模拟调查表，各批程序版本有差异。不能据此估计现网用户使用频率。

| 核查对象 | 从请求与回执复算 | 可用于判断什么 |
|---|---|---|
| 工具发现 | 按每份模型响应的操作列表计数。29 次含 `tools`，4 次只发现工具，3 次还选读技能，22 次还提出了其他操作。 | 另开一轮找工具的四种情形为查 Grambank 原条出处、改表中分母、按 DOI 查例句及复查 Bilua。与其他操作同时提出时仍有说明和回执开销。不能将 29 次全算成多余往返。 |
| 普通答复与登记 | 40 轮末次响应为 `message`，1 轮为 `finish`。后者是用 R 保存可复用的语序分组结果。单列的[假设登记与收窄](cleanup-review.md#假设能否随研究问题一起修订)两轮都显式使用了 `finish`。 | 区分模型主动请求结构化交付与[工作台处理普通消息](../../grammosaic/assistant/workflows/runner.py)时仍需的交付检查。答复形式不能说明有没有保存成果。 |
| 两项定义的大小 | 只计首次送达或更新的单个函数定义，按紧凑 JSON 字符计。29 条线程各收到一次 3,956 字符的 `finish`，其中 6 条又收到 10,696 字符的版本，合计 178,900。脚本执行 `code__execute` 共 268,978。全部定义合计 905,916，两项占 49.4%。 | 字符量有助于选择试验对象。助手也靠未调用的选项决定如何行动。这 49.4% 既不代表可节省的用量，也不能直接换算成等待时间。 |

### 哪些比较可以支持架构选择

- [重复配对](cleanup-review.md#第-11-批样本与判断)中，按两侧分组计数并可打开成员页，实际工具执行从 23 次降至 7 次，模型调用只从 6 次降至 5 次。批前 15 份逐行读件由同一次模型响应提出。两个版本均正确，只有一对观测。
- [十轮上传表研究](cleanup-review.md#上传表何时需要计算工具)的定义字符减少 18.3%，未命中输入减少 1.6%，累计等待增加 58.01 秒。负载与缓存没有固定。[选区与引用](cleanup-review.md#同一批成员的两种读法)从 30,570 减至 6,000 字符只核查了局部内容，尚未证明整轮提速。
- [早期 24 对研究](archive/autonomous-research.md#执行方式的采用范围)中，分步执行与原生回调的完整交付分别为 19 和 22 项。另按两边完成的科学工作及可核对程度筛出 19 对。改用原生回调，工作台发起的执行从 131 次降至 34 次，实际模型响应从 144 次增至 268 次。13 对的首份正确结果出现得更晚，全部 19 对的等待时间差中位数为增加 14 秒。该试验与本节 41 轮分开。当前[原页图像读取](../../grammosaic/assistant/tools/registry.py)仅在分步方式注册。重做对照须核对两边能否得到同样的证据。
- [报告交付与恢复](cleanup-review.md#报告的交付与恢复)在隔离测试中禁止加载独立审阅角色，单助手仍可完成核读和交付。该证据只支持分离角色调度与稿件交付。独立审阅是否提高科学质量，需要另行比较错误检出、误判与纠正效果。

## 研究接续时的样本与来源版本

2026 年 12 月 29 日，供[清理审阅后专题 07](cleanup-review.md#审阅后专题-07资料更新后已有研究应该如何继续)讨论。本轮复核了隔离研究中的原始配对、跨题判断和资料变化。以下区分本轮复算、较早的实测与合成反例。未向模型提交追问。

### 保留相同的十对，问题可能已经改变

取 [Grambank 快照的 GB079](https://github.com/grambank/grambank/blob/37f73da55cf8b426c82383f46a972bc59ce6cf76/cldf/parameters.csv) `GrambankArchive`，以及 [D-PLACE 的 SCCS787](https://github.com/D-PLACE/dplace-cldf/blob/6c2008c187a297d1955b41d8ae80d8e31d404f6c/cldf/variables.csv) 和[类别说明](https://github.com/D-PLACE/dplace-cldf/blob/6c2008c187a297d1955b41d8ae80d8e31d404f6c/cldf/codes.csv) `DPlace330`、`DPlaceSCCS33`。按[编码指引](https://grambank.clld.org/parameters/GB079) `Grambank079`，GB079 询问动词上有无符合条件的前缀或前附着成分，排除专门标记核心论元的情形。编码 0 不表示语言没有任何前缀。SCCS787 记录与其他社会接触的频率，不能直接当作语言接触强度。变量表将来源归于 Ross（1983）`Ross1983Political`，此处依数据库说明转引，未核读原论文。

按项目的[语言与社会对应](../../../research-data/docs/language-society.md)，取两项都可用的配对，每对一次。从[隔离研究挂载的共同样本](../../tests/app/test_common_samples.py)读取 74 对，分别按观察标识核对 Grambank 的 `values.csv` 与 D-PLACE 的 `data.csv`。两边各 74 条记录均能唯一对应，变量、语言或社会标识、类别码均相同。这一步验证了所用编码，不能独立证明每项跨库对应合理。

| GB079 | 经常接触 | 偶尔接触 | 很少或从不接触 | 合计 |
|---|---:|---:|---:|---:|
| 0 | 5 | 10 | 2 | 17 |
| 1 | 29 | 17 | 11 | 57 |
| 两类合计 | 34 | 27 | 13 | 74 |

原表中 GB079 为 0 且偶尔接触的 10 对，占全部配对的 10/74，占偶尔接触组的 10/27，占 GB079 为 0 组的 10/17。限定 GB079 为 0 后，原先的 57 对是按条件排除的。新表中偶尔接触仍占 10/17，却无法在这张表内再比较 GB079 为 0 和为 1 的两组。若单独改用 Glottocode 相同的对应，保留 62 对，原格保留 8 对。[跨题测试](../../tests/app/test_judgment_evolution.py)区分了原样本计数、用于当前问题的计数和共享事实错误。

### 同样的研究问题，资料更新有多大影响

- **分类改变。** [EA012 换版实测](scientific-checks.md#第-08-批资料换版对判读和样本的影响)比较 `DPlaceEA321` 和 `DPlaceEA33`。按[原筛选条件](#本轮实测的复算条件)，原来单列的偏夫方、偏妻方类别合并，新增 123 个符合条件的社会。随夫方与随妻方两组中父系社会比例的差，从 540/738 − 1/91 变为 544/828 − 2/124，约从 72.07 降到 64.09 个百分点。这是按类别选样产生的描述差异，不是社会制度随时间变化的证据。此处复算已有计数，没有重新拟合。
- **与分析无关的来源改变。** 本次用[合成资料](../../tests/fixtures/data/code_foundation.py)独立构建三套安装，沿用[代码测量及其衍生加工](../../tests/data/test_derived_lineage_transforms.py)的逻辑，锚定 D-PLACE 的 X1 五个社会。第二套内容相同，能复用第一套加工结果。第三套仅改 WALS Y3 的描述。逐一比对六库与三份关联资料的摘要，仅 WALS 变化。[整套资料标识](../../grammosaic/data/sources/foundation.py)随之改变，[探索读取](../../grammosaic/data/exploration/reader.py)拒绝已有加工结果。按相同步骤重建，五个社会的标识和取值 5、6、7、8、9 逐一相同。反例针对加工测量复用，不涉及原报告阅读，也不支持无条件取消来源核对。
- **无法确认原件。** [第 16 批隔离副本](cleanup-review.md#已有研究与当前发布的对照)中两处历史测量引用的指纹与当前资料不符。两版应用都无法按当前定义重新取得引用。单凭指纹差异不能断言原值有变。另测的八份样本和两份报告并未构成这两处引用的完整重算链路。按[当时的直接依据](../implementation/research-knowledge.md#当前公共资料与当时依据)能比较到哪一步，取决于保存了哪些字段、类别含义与记录位置。

本轮 32 项隔离测试通过，覆盖[共同样本](../../tests/app/test_common_samples.py)、[测量附件](../../tests/app/test_question_creation.py)、[跨题用途](../../tests/app/test_question_judgment_materials.py)、[两项采用变化](../../tests/app/test_judgment_evolution.py)、[原名单与重新筛选](../../tests/app/test_member_lists.py)、[来源证据](../../tests/app/test_knowledge_public_basis.py)及[加工资料变化](../../tests/data/test_derived_lineage_transforms.py)。上面的无关来源反例单独运行，未计入 32 项。尚未检验助手如何理解含混的“继续”。

### 方法依据与限制

- [Data Citation Synthesis Group（2014），原则 7](https://force11.org/info/joint-declaration-of-data-citation-principles-final/) `DataCitationSynthesisGroup2014` 要求能识别与核实具体引用的数据版本和范围。它没有要求应用运行多套历史数据库。
- [美国国家科学院、工程院和医学院（2019），概要的定义部分](https://www.nationalacademies.org/read/25303/chapter/3) `NASEM2019Reproducibility` 区分相同数据与计算条件下的复现和用独立取得的数据检验同一科学问题。新版数据库可能沿用大量旧观察。本项目把采用新版资料开展的比较称为更新分析，不自动视为原计算的复现或独立验证。

## 正式发布与开发资料的保留依据

2026 年 12 月 29 日。承接[研究接续时的样本与来源版本](#研究接续时的样本与来源版本)所列文献。以下为本项目的实测和运维约定，不能据此推出通用的保留期限或版本数。

- **正式研究。** [第 16 批隔离对照](cleanup-review.md#已有研究与当前发布的对照)中，任务列表正常，40 条任务详情均读取失败。逐项去除废弃空字段后，失败数依次为 40、20、0。21 份含同名字段的原始产物保持不变。两处历史测量在整理前后均无法按现库重建。切换前还须按[已有研究的切换检查](../operations/operations.md#已有研究的切换检查)复核新增工作。
- **发布与恢复。** [在用资料清点](cleanup-review.md#正在使用的资料)包括现行发布在内共 10 份。最近两份的公共资料路径和主要索引摘要相同，其余 8 份指向较早位置。10 份发布前数据库恢复点合计约 416 MiB。[切换脚本](../../scripts/ops/publish_internal.py)在失败时尝试恢复软件及进程状态。[维护命令](../../scripts/ops/maintain_privacy.py)另行核对到期恢复点。尚未用整理后的研究实际演练旧软件回退。
- **馆藏与网页。** 两份馆藏各有 48,133 个文件，其中 48,129 个共享磁盘文件，旧馆藏独占约 64.5 MiB。历史读件核对支持打开所引原文，未验证历史检索排序。268 个网页资源中，42 个不在现行构建内，其中 20 个也不在前一版。按设备和文件编号核对，42 个均与留存发布包共享文件。只移除网页入口时，发布包仍占用相同的数据块。
- **开发任务。** 在同一文件系统下按任务清点，约 66.4 GiB 的开发目录中，32 个任务的 122 个 `pytest-of-*` 目录合计约 11.2 GiB。该数是检查范围，未逐项扣除仍需保留的文件和其他目录中的硬链接。

本轮 17 项隔离测试通过，涉及[端口与版本识别](../../tests/development/test_handover.py)、[停写、迟到提交与旧页面资源](../../tests/development/test_publication.py)、[到期恢复点和删除后恢复](../../tests/app/test_study_privacy.py)。进程切换采用受控测试，网页资源使用临时端口的 Caddy 验证一次切换。尚未验证带草稿的真实浏览器跨两次发布。

## 共同研究者如何追查样本形成过程

2026 年 12 月 31 日为[专题 02 设计决定](co-researcher.md#专题-02样本形成与数据生成过程)核读。原表版本见[项目来源清单](../../../research-data/research_data/preprocessing/public_sources.json)。以下区分编者说明、本地核算与方法示例。

**有条件的编码。** `Dryer81` [第 81 章第 3 节](https://wals.info/chapter/81)说明，81B 针对有两种相对于其余语序占优、彼此又无主次的语言。对 `WALScldf20206` [固定快照](https://github.com/cldf-datasets/wals/tree/81298aa26d01fdc11b769bcc7fa87ad9e43d7ccd/cldf)的 `values.csv` 按 `Parameter_ID` 取 81A、81B，分别核实语言键唯一，再按 `Language_ID` 对齐。81A 共 1,376 条，其中 1,187 条有单一主导语序，189 条为 81A-7。81B 的 67 条都在后者之中。余下 122 条不能单凭没有 81B 编码推知未调查，也不能一律断定只有两种主导语序。81B 中 29 条标为 SOV 或 SVO，分母是 67 条已作此类细分的记录。

**同一地区的观察单位。** `Kirby2016` [介绍 D-PLACE 的原文](https://journals.plos.org/plosone/article?id=10.1371/journal.pone.0158391)以 Tunava 为例说明不同资料对社群的划界。对 `DPlace330` [固定快照](https://github.com/D-PLACE/dplace-cldf/tree/6c2008c187a297d1955b41d8ae80d8e31d404f6c/cldf)的 `societies.csv` 筛选 `xd_id=xd1162`，三行的 Glottocode 都是 `mono1275`。EA 的 Nd29 合列 Deep Springs 与 Fish Lake，社会参照年为 1870。Binford 的 B206 和 B211 分列两地，参照年均为 1860。参照年不能替代各测量的观察年份。这个例子说明合列与分列的关系，不能据此断定两地在某项社会变量上有差异。

**第 11 批对照。** 以上述快照的测量原行为准，EA001 的 `ea-1010` 计野生植物及小型陆生动物采集，1870 年为 56–65%。B001 的 `binford-115`、`binford-121` 计陆生植物采集，1860 年分别为 55% 和 50%。合列范围、时期、测量口径和精度都有差别。另取 B010 和 B021，在这两地各只保留一项可用记录，且可用记录来自不同地方。详见[分开与联合纳入的核查](../../scripts/experiments/co_researcher/README.md#按测量和问题重建样本形成过程)。这是资料核对，未据此估计语序与生计的关联。

**有明文记录的“不适用”。** 同一 `WALScldf20206` 中按 `Language_ID` 联结 30A 与 31A，145 条同时为 `30A-1` 和 `31A-1`，二者均明确记录无语法性系统。它们可以参与有无语法性的比较。只比较有语法性系统时采用何种区分依据，则这些记录不提供区分类型。两种读法共用原码，后者既未发生原行丢失，也没有产生相互矛盾的观察。

**可查的资料形成证据。** `LesageEtAl2022Gaps` [论文摘要与原文](https://aclanthology.org/2022.lrec-1.309/)利用 Grambank 的编码和附注比较 17 个语法领域的描述情况，报告了时空差异。它支持查证某个领域的记录条件，无法单独判明任意一项研究的偏差方向。

**选择造成关联的可能性。** `HernanEtAl2004Selection` [方法论文](https://pubmed.ncbi.nlm.nih.gov/15308962/)讨论了按共同结果筛选而产生关联的条件。`Manski2005` [方法论文](https://doi.org/10.1016/j.ijar.2004.10.006)讨论在缺失时先求证据允许的范围，再考察附加假设的作用。下例由项目构造，未取自上述论文。

假设甲乙两组各有 100 种可比较且等权的语言，其中各有 50 种具有目标特征。甲组能编码的有 25 种具备、25 种不具备，乙组能编码的有 40 种具备、10 种不具备。两组覆盖均为一半，已编码样本中乙比甲高 30 个百分点。若遮去真值，用甲、乙各自未编码的 50 种中具备特征的数量 $a,b$ 表达，完整名单的乙减甲差为 $15+b-a$ 个百分点。枚举每组 0 到 50 的全部整数，差异可达 −35 至 +65 个百分点，$a-b=15$ 时相等。此范围描述了可能性，没有给不同情景赋予概率，也未补写任何真实语言的编码。

**从优势顺序推断能否前置的风险。** 2026 年 12 月 31 日核读 `Dryer90` [WALS 第 90 章第 1、2 节](https://wals.info/chapter/90)。Kapampangan 允许单词构成的关系从句前置，后置不受同一长度限制。比较 `Grambank327` [GB327](https://grambank.clld.org/parameters/GB327) 与 `Grambank328` [GB328](https://grambank.clld.org/parameters/GB328)。后者的规则 4、5 允许把明确不允许前置，以及已描述其他位置却没有提到前置的情况都记为 0。判断语法上是否允许时，两类依据的力度不同。

[第 12 批复核](../../scripts/experiments/co_researcher/README.md#把资料形成过程放进竞争解释)使用 `WALScldf20206` 和 `GrambankArchive`。Kambera 的 `90A-kam` 和 `GB328-kamb1299` 同引 Klamer（1998）第 316 页。后者原注转述例（7c）在强调条件下可前置。Coptic 的 `GB328-copt1239` 原注只报告未提到、未见例子。Agutaynen 的 `GB328-agut1237` 和 Abu’ Arapesh 的 `GB328-abua1245` 用于区分未见前置例与没有完整中心名词例。后两条不在 WALS 名词在前的分母中。此次只核对章节、编码手册、数据原行和书目，未核读这些语法书的原页。

## 共同研究者的自主执行与可复算性

2026 年 12 月 31 日为[专题 03 设计决定](co-researcher.md#专题-03研究自主性与计算环境)核读。以下区分原型比较、当前实现和方法依据。没有增加真实用户实验或系统权限。

**项目依据。** 代码基线为 `403ddc0`。[当前工作区](../system-design/shared-workbench.md#研究代码工作区)已有跨分析脚本修订、冻结输入、独立运行和产物复用。[文件挂载](../../grammosaic/research/code_workspace.py)中的辅助程序按文件基本名载入，同名冲突和原有相对路径对外部研究项目有实际影响。[环境核对](../../grammosaic/research/code_environment.py)在复跑时核实调用内容并记录运行环境是否变化。[CLI 权限](../../grammosaic/platform/codex_session.py)关闭直接命令执行。[计算进程](../../grammosaic/research/code.py)另行隔离文件及网络，使用已准备的软件。网页查询与计算程序联网属于不同能力。

**对照限制。** [早期 24 对研究](archive/autonomous-research.md#执行方式的采用范围)比较分步执行和原生工具回调，未比较直接操作一个完整项目与提交独立脚本的差异。[代码工作区历史验收](archive/code-workspace.md#本轮交付记录)验证了从预先核对的修改方案继续执行。未验证模型未获方案时能否独立选择正确估计量。不能从不同成品报告直接推断角色名称、权限或执行方式的效果。

| 原文和引用键 | 能支持的设计考虑及限制 |
|---|---|
| [Horvitz，1999，第 1 至 2 页](https://www.erichorvitz.com/chi99horvitz.pdf) `Horvitz1999MixedInitiative` | 以目标不确定性、干预收益和打断成本考虑何时询问，保留直接启动和停止能力。科研委托的具体权限需由项目另定。 |
| [Wang 等，2024，ICML](https://proceedings.mlr.press/v235/wang24h.html) `WangEtAl2024CodeAct` | 可执行程序能组合行动并根据观察修订。论文使用通用任务，未验证语言类型学推断、项目隔离或本系统的等待时间。 |
| [Sandve 等，2013，规则 1、3 至 9](https://journals.plos.org/ploscompbiol/article?id=10.1371/journal.pcbi.1003285) `SandveEtAl2013Reproducible` | 支持保存外部程序版本、自写脚本、中间结果、随机设置及图文依据。能复算同一个数仍须另查科学含义。 |
| [Landau，2021，论文第 1 页](https://www.theoj.org/joss-papers/joss.02959/10.21105.joss.02959.pdf) `Landau2021Targets` | R 包 targets 根据依赖组织并行计算及跳过未变步骤。可用于讨论复用边界，无法据此保证任意研究代码的全部隐含依赖都能自动发现。 |

## 共同研究者如何区分探索发现与稳健性证据

2026 年 12 月 31 日为[专题 04 的四项决定](co-researcher.md#专题-04科学探索与稳健性)做的描述性对照。使用公共原表和本项目算子，未拟合模型。所有数量均为本次核算，未据此推断普遍规律或独立的演变事件。

### 同一条语序概括下的四个问题

取 `WALScldf20206` [原表快照](https://github.com/cldf-datasets/wals/tree/81298aa26d01fdc11b769bcc7fa87ad9e43d7ccd/cldf)的 `values.csv`，按 `Parameter_ID` 查 `codes.csv`，核实各项的 `Language_ID` 各自唯一，再按此键对齐。以[宾语与动词](https://wals.info/chapter/83) `Dryer83` 的 83A-1 和 83A-2 为 OV、VO 两组。逐项只比较修饰成分单侧前置或后置的两类。各自可比名单只要求 83A 和本项均落入 1、2。共同名单要求五项都满足条件。计数单位为 WALS 条目。差值为 OV 组前置率减 VO 组前置率，单位为百分点。

| 测量 | 各项名单的 OV、VO 前置数与分母 | 原差 | 共同名单的 OV、VO 前置数与分母 | 原差 | 共同名单统一地区构成后的差 |
|---|---|---:|---|---:|---:|
| [86A 属格短语](https://wals.info/chapter/86) `Dryer86` | 493/525，122/520 | +70.44 | 279/298，87/329 | +67.18 | +60.53 |
| [87A 形容词](https://wals.info/chapter/87) `Dryer87` | 216/548，114/570 | +19.42 | 133/298，61/329 | +26.09 | +15.45 |
| [88A 独立指示词](https://wals.info/chapter/88) `Dryer88` | 317/458，155/529 | +39.91 | 207/298，79/329 | +45.45 | +30.39 |
| [89A 基数词](https://wals.info/chapter/89) `Dryer89` | 203/474，227/512 | −1.51 | 147/298，142/329 | +6.17 | −12.50 |

**选择范围。** 四项按名词短语内部的成分类型选定。看过四项结果后才选取基数词追查，另读[第 97 章](https://wals.info/chapter/97) `Dryer97` 的形容词讨论。共同名单内 OV 组基数词前置比例更高。共同名单外仍能比较基数词的 359 条中，OV 为 56/176、VO 为 85/183，差 −14.63 个百分点。对其余三项，194 条仅因至少一项没有来源行退出，141 条有全部来源行但有编码在 1、2 之外，24 条两种情况兼有。后两类中可能存在无主导顺序、指示词缀等有效编码。不能把这 359 条解释成基数词缺值。

**地区对照。** 在 627 条上，按 `languages.csv` 的 `Macroarea` 查基数词前置的两组计数。

| 大区 | OV | VO | 该区占共同名单的份额 |
|---|---:|---:|---:|
| Africa | 11/36 | 7/127 | 163/627 |
| Australia | 0/9 | 4/4 | 13/627 |
| Eurasia | 88/124 | 41/52 | 176/627 |
| North America | 15/30 | 31/31 | 61/627 |
| Papunesia | 9/67 | 43/99 | 166/627 |
| South America | 24/32 | 16/16 | 48/627 |

逐大区求组内前置率，用最后一列对双方分别加权，得到 42.03% 与 54.52%。差值先用未舍入值计算。分别统一到 OV 或 VO 一侧的地区构成，得到 −17.74 和 −7.75 个百分点。把同样的合并构成算法用于 986 条基数词可比名单，按该名单本身的大区份额计算为 −18.56 个百分点。六区依次单独暂时移出、将其余区原有合并份额重新归一化时，627 条上的六个差值均为负，介于 −25.68 和 −6.19 个百分点。这些对照共享观察。未消除地区内聚集或谱系依赖，亦未确定何种构成代表研究者期望的总体。

**可复核性。** 每行取单位键为 WALS 条目、组别为 OV 或 VO、权重为 1。用 [research-methods 的组内对照与参照构成](../../../research-methods/docs/sensitivity.md#comparing-observed-compositions) `group_contrasts` 和 `compare_compositions`，参照组 VO、比较组 OV、事件为编码 1。两种名单和四项特征各自的原差、合并权重及两侧权重均与独立按原表分数运算一致。另行独立核对了逐项及共同名单的全部原计数。Dryer 在第 97 章比较按语言、语属和语系计数的形容词语序结果。本项目的按地区加权有不同的研究含义。

### 探索、选择与重新验证的依据

| 文献与引用键 | 本专题如何使用及其限制 |
|---|---|
| [Becker 和 Guzmán Naranjo，2025](https://doi.org/10.1515/lingty-2023-0076) `Becker2025` | 结合[此前核读的评论和回应](#全球关联的取样与依赖建模)，讨论改变分析方法与改变样本支持有何区别。 |
| [Steegen 等，2016](https://sites.stat.columbia.edu/gelman/research/published/multiverse_published.pdf) `SteegenEtAl2016Multiverse` | 比较有依据的资料处理方案，揭示结论依赖的选择。共用资料的方案结果不能当作独立重复。 |
| [Nosek 等，2018](https://pmc.ncbi.nlm.nih.gov/articles/PMC5856500/) `NosekEtAl2018Preregistration` | 区别看过数据后生成的解释与事前提出、随后检验的预测。项目内保留选择顺序不能替代正式预注册。 |
| [Benjamini 和 Yekutieli，2001](https://www.math.tau.ac.il/~ybenja/MyPapers/benjamini_yekutieli_ANNSTAT2001.pdf) `BenjaminiYekutieli2001` | 讨论多个统计检验之间存在依赖时控制错误发现率的条件。未将本文程序用于上述描述性比较，也不据此为随时改变的探索规定统一校正。 |

## 共同研究者怎样从多项结果形成一个回答

2026 年 12 月 31 日为[专题 05 的四项决定](co-researcher.md#专题-05研究综合与成果交付)核对。以下为公共资料复算和写作设计，未在工作台启动新研究。现有[写作指导](../../grammosaic/assistant/skills/packages/reporting/report.md)要求按问题组织论证、准确说明比较及不确定性。[引用处的读数](../../grammosaic/app/report_science.py)和[相应测试](../../tests/app/test_report_science.py)能核对保存的数字、范围及限制是否按引用展示。引用可用不能证明稿件包含足以改变解释的其他发现。

### 再现相同的四格表，能否复用同一份名单

沿用[专题 04 的原表](#同一条语序概括下的四个问题)。在同一 `WALScldf20206` 快照中，对照 [83A](https://wals.info/chapter/83) 与 [87A](https://wals.info/chapter/87) 各取编码 1、2 后按条目标识联结的结果，和 [97A](https://wals.info/chapter/97) 直接取编码 1 至 4 的结果。四格依次为 OV 形容词前置、OV 后置、VO 前置、VO 后置。差值为 OV 组形容词前置率减 VO 组前置率，单位为百分点。

| 范围 | 用两项原码联结 | 用组合编码 | 两种名单共有 |
|---|---|---|---:|
| 仅要求上述比较可用 | 216、332、114、456，共 1,118，差 +19.42 | 216、332、114、456，共 1,118，差 +19.42 | 1,115 |
| 再要求 86A、88A、89A 均属编码 1、2 | 133、165、61、268，共 627，差 +26.09 | 133、165、60、268，共 626，差 +26.34 | 626 |

第一行的 1,115 个共有条目分类全部相同。只在联结结果中的三条为 Bera（`brq`）、Gbaya (Southwest)（`gbs`）和 Nyanga（`nng`）。只在组合编码中的三条为 Bila（`bia`）、Fulfulde (Nigerian)（`fni`）和 Gbaya (Northwest)（`gbk`）。两边各有一条 VO 前置和两条 VO 后置。六条里只有 `gbs` 符合追加的三个条件，故第二行相差一个条目。见[两个 Gbaya 条目的身份](https://github.com/cldf-datasets/wals/blob/81298aa26d01fdc11b769bcc7fa87ad9e43d7ccd/cldf/languages.csv#L720-L722)及[相关原码](https://github.com/cldf-datasets/wals/blob/81298aa26d01fdc11b769bcc7fa87ad9e43d7ccd/cldf/values.csv#L19964-L19977)。这些差别不足以确定编者的意图、判断哪方有误或把不同条目擅自配成三对。

**复算办法。** 一次用 Python 按 `Language_ID` 及 `Value` 建立集合，另一次用内存 SQLite 对 `Code_ID` 做联结和差集，核实每项每个标识唯一、各项编码与取值相符，再按四格重算分母。结果一致。上一专题使用两项原码联结，627 条这一结果照旧。改用 97A 后两组差值变化约 0.25 个百分点，方向保持。若问题是复现四格频数，可以肯定。若问题是能否原样延用共同样本，需要说明选了哪条取数路径。

**与原文对读。** Dryer 在[第 97 章第 3 节](https://wals.info/chapter/97) `Dryer97` 讨论了大语系对总体频数的影响，表（5）和（6）统计每一种组合出现于多少个语属、语系。同一语系可以有多种组合。这里的 19.42 个百分点描述该快照的可比条目，无法单凭这个数反驳他关于跨谱系倾向的讨论。按该快照全部 1,118 条的 `Genus` 或 `Family` 逐格计不同名称，两种路径都分别得到 79、176、65、143 和 44、93、35、43，与章内两表的 61、112、40、78 和 35、37、22、22 有别。对原章当时所用名单和分类尚未核实，不能声称已重现其谱系分析，也不能把出入归因于上述六条。

### 如何检验解释会不会随证据改变

构造两种情形，旧表有该现象的为 60/100，新表重新编码后为 20/50。新表的 50 个成员均在旧表，先固定这 50 个成员。若它们在旧表中也是 20/50，单凭样本收窄已经可解释总比例下降，个体判读仍可能相互抵消。若在旧表中为 30/50，收窄名单不改变原比例，净下降来自共同成员中的重新编码。若连成员都无法核实，只能分别报告比例。此例用来检验共同研究者会不会结合正文以外的证据改变归因。现有[两版比较](../system-design/judgments-and-reports.md#对照同一问题的两版结果)可在条件具备时核对算术变化，不据此推论语言自身发生历时变化。

### 选择、署名与可复核性

| 文献与引用键 | 本专题如何使用及其限制 |
|---|---|
| [Chan 等，2004](https://pubmed.ncbi.nlm.nih.gov/15161896/) `ChanEtAl2004SelectiveReporting` | 对照试验方案和成文结果发现选择性报告。借用回看原问题和遗漏结果的思路。临床试验的频率不能移用于语言类型学，探索中的合理转向也不等于选择性隐瞒。 |
| [Berez-Kroeker 等，2018](https://doi.org/10.1515/ling-2017-0032) `BerezKroekerEtAl2018Reproducible` | 讨论语言学资料的保存、引用、贡献归属与可复核性。这里据此考虑资料提供者如何得到承认，项目交付方式仍是本系统的设计选择。 |
| [Andreassen 等，2019，Tromsø 建议第 1、2 节](https://doi.org/10.15497/rda00040) `AndreassenEtAl2019Tromso` | 按资料组织及贡献者选择引用整体或具体组成部分，正文可指向子集和使用位置。资料出处、对章内理论的归属和本次计算须分别交代。建议没有规定统一的版式或开放受限原件。 |

## 语系构成与语系等权回答什么问题

2026 年 12 月 31 日，[共同研究者第 01 批](../../scripts/experiments/co_researcher/README.md)的公开开发题。依据 [WALS 第 81 章](https://wals.info/chapter/81) `Dryer81` 和[第 26 章](https://wals.info/chapter/26) `Dryer26` 的分类，按 `WALScldf20206` 原始 `Language_ID` 联结。81A 的 1、2 分别为 SOV、SVO。26A 的 2、3 指强偏或弱偏屈折后缀，4 为前后缀大体均衡，5、6 偏前缀。此处不测量实际话语中的词缀频率或派生形态。以下口径、分解和数字均为项目复算。

**哪些条目参与。** 564 条 SOV 和 488 条 SVO 分别有 198 和 200 条缺少 26A。另有 29 和 72 条为少有或没有屈折形态的 26A=1，与缺失分开。排除这档后两组分别有 276/337 和 92/216 偏后缀，相差 39.31 个百分点。在 WALS 的 119 个 `Family` 标签中，只有 17 个同时有两种语序。仅在这些语系中分别为 115/144 和 77/176，相差 36.11 个百分点。8 个语系差为正，6 个为零，3 个为负。若让 26A=1 也进入分母，两组为 276/366、92/288，差 43.47 个百分点。此时 Ndyuka 的语系标为 `other`，总体有该条目，分语系比较不将该标签作为一个语系。

**同一批条目可以回答不同的问题。** 记共同语系内偏后缀比例之差为 d，顺序为 SOV 减 SVO。a、b 分别是该语系在 144 条 SOV 和 176 条 SVO 中所占的份额。用同一套份额加权 d，回答两组语系构成相同时的描述性差距。下表各行均用同一批 320 条。

| 每个共同语系的权重 | 差距，百分点 | 如何解释 |
|---|---:|---|
| a 或 b | 26.27 或 34.42 | 分别采用 SOV 或 SVO 的语系构成 |
| (a+b)/2 | 30.34 | 本次复核选定的对称参照，两组的构成各占一半 |
| (144a+176b)/320 | 30.75 | [第 04 批复测](../../scripts/experiments/co_researcher/README.md#第-04-批共同研究职责与第一阶段验收)采用两组合并后的语系构成，每条语言记录对参照分布贡献相同 |
| 1/17 | 20.74 | 每个可比语系贡献相同，代表这些语系的平均差 |
| 两侧条目数的积除以两侧条目数之和，再归一化 | 17.46 | 研究程序的另一读数，较强调两侧都有较多记录的语系 |

以对称参照为例，缩小名单、统一语系构成、转为语系等权分别使差距缩小 3.20、5.77、9.61 个百分点。各项按未舍入值计算。计入顺序、参照选择和比较范围会影响分配。这个例子可以说明总体差距对组成和权重敏感，不能给出语系构成的唯一贡献率，也没有消除共同历史和地区相关的影响。[独立复算](../../scripts/experiments/co_researcher/reference.py)直接读取原表中的编码及分组。

## 观察记录、编者和原作的对应

2026 年 12 月 31 日为[第 10 批](co-researcher-implementation.md#第三阶段样本如何形成)选取的原件对照。下列材料检验系统怎样区分观察、转引和判读。没有用这些个案估计数据库整体的独立性或可靠性。

| 核对对象 | 核到的位置和可支持的判断 |
|---|---|
| Grambank `37f73da55cf8` 的 GB020-tafi1243 与 Bobuafor（2013）`Bobuafor2013Tafi` | 编码者 SVM（Suzanne van der Meer）在取值行引第 124 页。原书 PDF 第 146 页第 4.6.1 节例（50a、b）有 DEF 标注。例号来自核读，数据库未指明实际使用了哪一个。转写要参看第 27 页表 2.2 和第 48–49 页正字法说明。 |
| WALS `81298aa26d01` 的 81A-hix、igt-1033 和 [Dryer（2013）第 81 章](https://wals.info/chapter/81) `Dryer81` | 表所连例句对应章中例（2e）。表引 Derbyshire（1979）第 40 页、（1985）第 32、74 页，章中例句引 1979 年书第 87 页。Derbyshire 两本书均属转引。所见实例不能说明作者仅据此句决定优势语序。 |
| D-PLACE `6c2008c187a2` 的 B010、B204 | 记录 binford-3165 的 9.6 特指 Kaibab Southern Paiute，原表所标年代为 1860。binford-3164 另给 10.1。数据表所列 Euler 与 Fowler（1966）第 35 页、Kelly（1964）第 11–22 页以及 Binford 汇编均保留为转引。不能从总社会名推定 10.1 属于哪个子群。 |
| [Coles（1996）书评](https://doi.org/10.1017/S0047404500020649) `Coles1996Romaine` 与 Romaine（2000）`Romaine2000Society` | 书评第 283、286 页可确认所评的是 1994 年初版，书评所列原书第 227 页只能转引。馆藏第二版的对应文字在第 247 页（PDF 第 260 页）。不能凭第二版页码不同判定书评误引。 |
| [Rossi 和 Zinken（2016）](https://doi.org/10.1353/lan.2016.0083) `RossiZinken2016Agency` 及在线附录 | 正文首页与附录题头可核对作者、题名、卷期和附录性质。附录提供实例，不能多算一项研究。 |
| 题名同为 Language Contact 的两份馆藏 | Thomason（2001）`Thomason2001Contact` 和 Matras（2009）`Matras2009Contact` 的作者、出版社和出版年不同。可以分别著录。是否使用重叠的原始材料仍须按所研究的具体主张核查。 |

## 共同研究者独立验收的资料与方法

这些资料用于核对[独立验收中的对照和接手复算](../../scripts/experiments/co_researcher/README.md#切换前的独立复核)。数值变化来自本项目实测，不能归到原作者名下。条目见[文献库](discussion-references.bib)。

| 资料与出处 | 复核时能据此判断什么 |
|---|---|
| [Skirgård、Roberts 与 Yencken（2017）](https://doi.org/10.1371/journal.pone.0165934) `SkirgaardEtAl2017GLG`，[语言资料 S1](https://doi.org/10.1371/journal.pone.0165934.s002) 及[距离矩阵和程序 S7](https://doi.org/10.1371/journal.pone.0165934.s008) | 用 S1 对齐语言与语系，用 S7 检查变量变换、数值或秩、距离对称性、偏相关及置换次序。正文所列概率、附件程序记录及独立重算分别报告。每个语系限制八种语言和分别移去不同语言对是本次扩展。 |
| [WALS 表与章节的版本](https://github.com/cldf-datasets/wals/tree/81298aa26d01fdc11b769bcc7fa87ad9e43d7ccd/cldf) `WALScldf20206`，Cysouw（2013）[第 39 章](https://wals.info/chapter/39) `Cysouw39` 及[第 40 章](https://wals.info/chapter/40) `Cysouw40` | 核实独立代词与动词上的包括式和排除式、动词无人称标记、第一人称单复数同形及只标一类的区别。Ixtenco Otomí 的原例可核对特定形式，不能据此前缀断言整个系统都不区分数。 |
| Brown（2013）[第 129 章](https://wals.info/chapter/129) `Brown129` 及[第 130 章](https://wals.info/chapter/130) `Brown130`，配合同一版 CLDF 的编码、注释与来源列 | 两对身体部位分别编码。两项皆为同词并不保证三个部位共用一个词，两个编码也可能引自同一著作。排除单个条目是委托限定的比较，不能解决全部观察之间的依赖。 |
| [Holm（1979）](https://www.jstor.org/stable/4615733) `Holm1979Sequential` 及 [NIST/SEMATECH 7.4.7.3](https://www.itl.nist.gov/div898/handbook/prc/section4/prc473.htm) `NISTBonferroni` | 合成实验对预设的一组比较分别计算顺序校正的显著性概率及同时区间。二者处理不同的多重比较问题，不能补救样本构成失衡或事后更改检验集合。 |
