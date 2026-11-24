# 文献知识基础：独立职责与接合

2026-11-17。独立项目为[research-literature](../../../research-literature/README.md)。文献领域代码、正式资产及专属生产／评测记录由子项目维护，共用权重位于相邻`model-assets`。Grammosaic保留研究采用与应用接合，9019已于2026-11-17随版本`20261117T020639`恢复发布。

## 1. 职责

独立项目提供书目、物理文件、分类、结构化全文、章节／标题入口、定向阅读、引文和检索，并维护显式生产命令。Grammosaic提供研究收藏、阅读工作状态、专家指导、解释、工作台与报告。基础项目不依赖账户、助手任务或工作流。

既有文献分类与质量／阅读优先级保留，具体研究相关性与科学支持由实际阅读判断。共享权重不等于共享查询语义，应用文献查询明确使用文献指令。

## 2. 目录和接口

```text
projects/
  research-literature/
    research_literature/
      catalog/ reading/ search/ preparation/ commands/
    library/ docs/ tests/
    runtime/production/ runtime/evaluations/ runtime/maintenance/
    .venvs/mineru/
  model-assets/              共用编码、重排与解析权重
  grammosaic/
    grammosaic/assistant/   工具、研究接续与来源HTTP
    frontend/              材料收藏、目录及来源阅读
```

`LiteratureKnowledgeBase`提供`catalogue`、`lexical`、`hybrid`、`rerank`、`contents`、`read`、`reading_context`及`quote`。查询向量从调用方注入，普通读取不加载模型。维护命令在独立项目中执行，原`grammosaic.literature`和`scripts.literature`已退出。

`ResourceConfig.literature_root`是独立配置，默认相邻项目`library`。应用发布保存独立包的软件快照，资料共享外部目录。

## 3. 当前资产

当前选择`2026-11-13-wals-book-v1`，有1,458项书目、1,496份文件记录、1,450项active文件选择和1,437份可读文档。包含1,436份PDF及整部WALS Online的152个贡献单元，13份未处理文件保持原状。

WALS以一本参考书入库，无额外变量关联或专用检索通道。原生HTML直接提取结构，其后沿用`prose-only-v4`与同一文献向量profile。总计725,124个源单元、98,948个检索块、152,182个上下文块。基础独立化没有重做这些产物。

## 4. 已落实的三批工作

1. 查询使用文献指令，当前可用性按所选实际资产返回，目录／全文／词汇／向量能力按需打开。
2. 原单元在SQLite中定向分页，相邻阅读最多三项。同文献命中复用读者，成功校验按文件版本复用。Agent与前端通过章节／标题目录直达原文。Oxford的5项阅读从解码13,618项减为5项，原顺序与引文保持一致。
3. 核心、生产命令、领域测试与维护文档迁入独立项目。Grammosaic消费者与安装配置切换。通用库不再依赖应用配置或客户端；后处理模型由显式独立配置提供。历史固定日期路径和发布数量退出命令，所选manifest及实际审计定义资料身份。

资产通过同一文件系统的目录交换移动，目录及catalog inode与当前选择指针保持不变，没有复制大文件。旧路径保持可访问，9019未重启，前后请求均正常。证据保存在`runtime/development/literature-independent-20261113/`。

## 5. 保留的边界与下一步

源文件完整性、原位置和引文核对继续保留。首次访问需验证所用文件，首次标题概览需扫描结构字段。PDF标题不保证完整目录，首页作者／版权杂项仍可能参与检索；这些是后续定向内容质量工作，不触发全库重解析。

维护整理不重分类、不调用模型、不生成向量、不处理13份待处理材料、不改变科学研究产物。独立后处理客户端只用替身验证请求契约，尚未实测供应商。通用文献检索与研究策略已分开，剩余消费者、安装入口与旧路径收尾已完成，计划见[科研基础进度](../foundations.md)。

2026-11-17将17个文献专属生产和评价目录归入子项目，目录及文件身份保持不变。正式`library`、当前选择及研究账户未变，资产边界见[子项目资产说明](../../../research-literature/docs/assets.md)。应用HTTP／Agent接合验收仍留在Grammosaic。

## 6. 通用接口与研究策略

2026-11-17完成第三批。文献库的词汇／混合检索按`categories`、`work_ids`和`priority`显式筛选，默认全等级相关性；目录按作品身份稳定排列。`rerank`接收命中及评分函数，保留原块、书目、位置和召回排名，仅补充相关性评分及排序。章节、全文、邻近阅读和引文接口保持原语义。

Grammosaic在`assistant/literature.py`集中实现P1优先、余位补充及去重，工具和工作台共用目录排序。查询表达、分类路线、反例或全库补搜、是否继续阅读与采用仍属于研究策略。库不读取任务、账户和研究记忆。

`QwenEncoder`统一位于`research_literature/search/qwen.py`，应用与三个变量检索／编码命令改用它，旧应用实现和独立的重复查询编码器退出。应用管理延迟加载与预热。变量配置由应用的 assistant/variables/retrieval_profile.py 维护，文献配置在文献包的 search/profile.py。两者分别选用固定版本的技术参数。当前两侧编码配置相同，文献查询在共享实例上传入自己的指令；一侧另选权重时各自加载。没有新增模型实例服务。文献CLI可显式`--rerank`，助手现有混合工具继续RRF，不默认增加计算。

独立项目218项、应用及变量检索接合80项回归通过。真实资料核对覆盖全库／分类／空范围、应用P1优先与全等级补查、命中原文回读和WALS引文。重排使用可控评分，模型批处理和指令隔离使用替身验证，不代表本轮重新评测了实际排序质量。核验记录在`research-literature/runtime/maintenance/retrieval-boundary-20261117/`。现有文献资产与当前指针不变，没有加载模型、生成向量或发布服务。

## 7. 安装与旧链收尾

第四批核对应用工具、HTTP、变量检索／编码命令、文献维护入口和发布快照。未再发现当前消费者使用旧解析目录或重复编码器。移除无消费者的旧BGE运行实现，并将新增解析监督依赖同步到`uv.lock`。历史执行记录保留；普通消费者从明确的当前资源配置读取。

独立wheel离线构建、安装至隔离目标，并在禁止导入Grammosaic、Torch和Transformers的进程中完成真实目录、关键词和原文读取。wheel包含新Qwen实现与解析策略，不包含旧`query_encoder`。开发安装会安装三个基础项目，额外GPU和MinerU软件依赖分别配置。非可编辑安装需显式指定资产根目录。

发布回归使用隔离文件与替身进程，核对三个基础包的源码与资源冻结、外部路径及回滚；未启动真实服务。文献原有MinerU资源缺口继续记录在[共用资源](../../../model-assets/README.md)，后续需要新增PDF解析时再按所选模式补齐。核验记录位于`runtime/development/resource-separation-closeout-20261117/`。

最终文献全量220项、应用接合／开发／发布58项通过，结构与文档核对通过。账户、文献目录及WAL、当前文献与变量指针的摘要与整理前相同。本轮四批整理完成，后续按实际研究或文献维护需求更新。
