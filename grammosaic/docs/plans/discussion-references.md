# 专题讨论文献与证据索引

本页按研究问题记录可供论文引用的依据。用反引号中的引用键在 [BibTeX 书目](discussion-references.bib)中查找完整条目。专题 01–03 见[样本与科学推断](sample-analysis.md)，专题 04 见[研究知识的积累](archive/research-knowledge.md)，专题 05–06 见[自主科研助手](archive/autonomous-research.md)。本页的专题号沿用本轮审阅议程，与早期系统重构的编号独立。

## 记录方式

每次讨论同步记录发布日期或版本、可定位的出处、它支持的命题和限制。沿用已有书目时复用引用键。引用数据时另记实际版本、变量、单位、编码和排除条件。仅见于数据库的引文标为转引，未核对原文前不据此引述原作者。证据有冲突时保留差异及采用理由。

引用时区分三类材料。外部研究支撑方法或已有发现。项目复算的数字须注明数据版本、分析设计和可复核记录。研究者采纳的设计及暂缓的方向见各专题决定。项目复算和设计选择均不得直接归给所引作者。此后其他主题也依此追加。

## 公共数据与版本

2026 年 12 月 22 日核对。快照链接指向计算所依据的提交，归档号供引用，不能仅凭版本名推定快照与归档逐字节相同。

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
