# 科研基础独立化：进度与接合索引

2026-11-17 · 数据、文献与统计方法的基础独立化已完成。文献和方法源码已随`20261117T020639`发布，实际部署见[项目状态](status.md)。

## 总体边界与进度

将离开工作台仍有独立用途的科研基础分别维护：数据项目提供准备好的资料与固定关联，文献项目提供可检索和阅读的文献，统计方法项目提供科学方法及计算。Grammosaic负责研究目标、专家指导、实际采用、共同状态、工作台、Agent推进和报告组织。

独立化按用途划界，不沿用过去M／A／U的开发分工。基础项目提供能力，某次研究怎样采用它们由研究过程决定。

| 部分 | 当前进度 | 已有成果与下一步 |
|---|---|---|
| 数据库与固定关联 | **独立项目已接通，进入维护** | [research-data](../../research-data/README.md)的六源、语言—社会、Area与谱系参照已供应用读取；规则由该项目维护 |
| 变量发现资料 | **基础资料与应用检索分工已落实** | research-data提供定义、编码和完整资料；Grammosaic维护基础定义向量、召回与重排。见[检索设计](design/variable-retrieval.md) |
| 文献知识基础 | **进入维护，已随应用发布** | [research-literature](../../research-literature/README.md)承接目录、全文、检索与显式生产；Grammosaic保留研究消费，WALS按整书入库。见[文献盘点与方案](design/literature-foundation.md) |
| 统计方法基础 | **独立化已发布；来源与入口放开已完成开发验收，尚未发布** | [research-methods](../../research-methods/README.md)提供描述、加工、降维、模型设计、BM、R执行、后验与检查；本轮接通语言／社会X与上传新测量，见[设计与验证](design/statistical-methods-foundation.md) |
| 科学信息模型与共同工作台 | **留在Grammosaic，核心实施与收尾完成** | 专家意见、实际采用、派生含义、发现修订和共同读取已接通；验证边界及后续项见[科学信息模型第18节](design/scientific-information-model.md#18-当前接通范围与剩余缺口) |

共同研究信息模型已完成材料身份与实际采用、意见到操作、派生含义、判断修订，以及原来源／材料读取、并行读法和类别纳入的接合。全新Sol使用实际装配上下文完成有限专家纠正与阶段接续，随后复用保存研究核对记忆、研究图、对象说明和报告材料。旧准备与报告保持原采用。数值结果修订使用合成回归验证，真实重新拟合及完整浏览器流程尚未覆盖。当前范围统一见[设计书第18节](design/scientific-information-model.md#18-当前接通范围与剩余缺口)，审阅及处置记录见[实证梳理](health-check/shared-research-state-review.md)。

[接合收尾审阅](health-check/foundation-integration-closeout.md)确认的发布依赖、资源盘点、旧配置、测试互导与过时说明已处理。独立ESS的文件核对及两项目文档小修已完成。本轮保持内部开发与测试，服务未发布或重启。

文献项目`research-literature`与统计方法项目`research-methods`已创建。方法包当前为0.1.0，Python导入名`research_methods`；没有搬迁研究资产或改变模型算法。研究采用与材料登记留在Grammosaic，数值估计和参数应用进入方法项目，固定来源与关联留在research-data。模型权重、GPU运行管理和应用缓存属于安装／运行资源，不单独包装成科研基础项目。

## 已接通的数据基础：目录与职责

[research-data](../../research-data/README.md)提供六源原件、规范准备库和三类固定关联。Grammosaic 只读消费它，保存研究解释、材料范围、加工、共同样本、数值输入与结果。

| 内容 | 位置与使用方式 |
|---|---|
| 原发布资料 | `../research-data/databases/<source>/original/`；应用 `data/public/`直接链接原件 |
| 当前六源准备库 | `../research-data/databases/<source>/prepared/` |
| 当前固定关联 | `../research-data/associations/`，包括语言—社会、Area、语言参照与补充树 |
| 应用检索 | `runtime/data/foundation-search/`；关键词按来源定义绑定，语义向量需单独准备 |
| 当前研究 | 应用账户库及 `runtime/preparations/`、`runtime/relationships/`等原目录 |
| 旧研究数据依赖 | `runtime/data/retained-foundation/`；只保留源库、原配对和 Area 文件 |

旧数据项目的包、脚本、开发说明和上级路径别名均已移除。保留资产直接从`runtime/data/retained-foundation/`读取；历史记录中的旧绝对路径不再提供别名。原 29 个资产文件迁移前后 SHA-256 一致。应用旧 prepared 链接直接指向保留资产，公共原件链接直接指向新项目。

账户和真实研究仍在Grammosaic。共用模型权重位于[model-assets](../../model-assets/README.md)，作为资源目录维护，不增加模型服务。文献代码、资料及维护说明已迁入research-literature；描述、加工、降维、模型设计、R执行及Python后验与检查计算已进入research-methods。研究采用、来源解释、任务和结果视图适配留在应用。完整数据规则由独立项目的[设计](../../research-data/docs/design.md)、[配对](../../research-data/docs/language-society.md)、[Area](../../research-data/docs/geographic-areas.md)及[谱系参照](../../research-data/docs/language-references.md)维护。

## 运行与生产入口

科研资源整理按四批实施：①资源迁移与消费者路径统一，已完成；②归齐文献专属生产资产与维护入口，已完成，17个工作目录迁入子项目并补齐批量执行依赖；③通用检索／重排／读取及Qwen实现已统一到文献子项目，P1优先、查询组织、深入阅读与采用留在Grammosaic，已完成；④消费者、独立安装、发布快照及旧路径核对已完成。模型资源目录不提供服务或研究策略。四批均未重建现有解析、向量或索引。旧BGE运行实现及重复Qwen编码器已退出；历史执行记录不改写。

默认 `research_data_root` 为相邻 `research-data`。依赖是 `research-data>=0.2,<0.3`，开发安装与锁文件已切换，当前环境安装 0.2.0。应用使用 `FoundationCatalog`、`FoundationData` 和 `FoundationConnections`，没有旧 live 来源回退。

`bash scripts/dev/setup.sh` 安装新包与应用。`python -m scripts.ops.install_data_assets`检查六源及三类关联，只准备应用关键词索引，不下载原件、整理数据库、重配对、赋 Area 或重建树。基础定义向量位于`runtime/data/foundation-search/releases/basic-definition-20261113/`，由检索根目录的`current.json`选择；全文保留独立关键词补查。公共数据维护从 research-data 项目执行。

旧源生产、cards 刷新、read-assets 构建、catalog-context 构建的应用命令已删除。原匹配和补充目录生成算法退出生产模块，必要的小型旧格式构造仅留在测试 fixture。`SourceDatabase`、`ReadAssets`及旧目录读取器只服务冻结文件回查，不作为新研究入口。

## 研究冻结与存量读取

用户已明确旧结果只作开发经验与材料，当前不要求其作为可用科学产物兼容读取。下述原格式检查记录现状，不是后续适配目标。新研究沿当前数据链建立自己的材料与输入。

新准备固定材料定义、解释、范围、原观察、固定配对与完整 `foundation-analysis-context-v1`。上下文保存两端地点／Area、Glottolog 祖先和 EDGE 补充树根路径。模型输入保存实际成员与矩阵；读取不会重新选参照、读取当前公共树或改写研究采用。BM 保留全局根、原枝长、平均补枝及单位方差归一化。

存量核查发现 8 份旧宽表缺少当前测量与采用字段，另有 2 份旧 union 格式资料。全部 10 个目录可按原内容身份校验并读取原字段、分页和 CSV。它们通过显式 retained 入口读取，不伪造缺失的解释或用于新的模型准备。

6 组保存的模型输入／结果也存在此前的格式缺口：5 份缺少 `execution_input`，1 份采用旧平面参数。当前类型化结果视图不能直接打开这些格式。显式 retained 下载提供原 JSON 与 manifest，保持原数值及输入绑定；继续研究需按当前材料重新准备，不自动重算。3 份保存报告的完整 HTML 仍可读取。接口见[准备读取](implementation/app/preparations.md)。

存量核查只读主库，当时核对了4个账户、5项研究及原研究产物，没有拟合或模型调用。后续软件发布保留当前账户库与研究文件，服务状态统一记录在[项目状态](status.md)。

## 已接通的文献基础

独立代码与测试在`../research-literature`，Python依赖`research-literature>=0.1,<0.2`。资产在其`library/`；应用通过`literature_root`／`GRAMMOSAIC_LITERATURE_ROOT`选择，独立于`data_root`。书目、分类、原文件、解析、分块和搜索生产归基础项目，研究收藏、阅读记录、解释与报告归应用。

维护从`python -m research_literature.commands.<command>`执行。应用源码不再保留文献核心或生产脚本。安装入口同时安装三个科研基础包与Grammosaic；后续发布冻结三个包的代码，资料与文献资产由明确路径只读提供。本轮没有发布或重启9019。
