# 文献基础的应用接合

通用实现已迁入[research-literature](../../../../research-literature/README.md)，Python包为`research_literature`。本仓库保留研究消费，不再保留文献生产包及维护命令。

## 接合关系

- `ResourceConfig.literature_root`默认相邻项目的`library`，可用`GRAMMOSAIC_LITERATURE_ROOT`选择。它独立于`data_root`。
- 助手目录、关键词、语义、章节、正文和引文工具调用`LiteratureKnowledgeBase`。通用库按明确的类别、作品及等级范围检索；应用工具实现P1优先、余位补充和去重，并在目录中优先展示P1。`prefer_p1=false`恢复全等级相关性搜索。
- 研究收藏、已读内容、具体判断、引用导航保存在应用研究状态。Grammosaic不自动修改公共文献书目、分类或原文。
- 来源HTTP检查研究归属，移除本地文件路径，提供选中文本及PDF／HTML原件。前端可按需打开章节或标题目录，并返回原阅读位置。
- 工具`literature.contents`默认`view="overview"`；正文以`view="units"`和目录entry的源单元offset读取。Python及HTTP默认units。PDF标题是观测标题，WALS按原生章节定位。
- 应用发布同时冻结已安装的`research_literature`代码，文献资产保持外部选择。当前文献代码已随`20261117T020639`冻结发布，9019运行。
- 联网来源由应用保存在研究内，与本地文献共用材料架、原证据回读、研究判断和报告引用。原网页不自动导入公共库；来源内容和阅读范围见[联网接合](../assistant/native-web.md)。

普通读取不重解析或重建索引。显式维护从独立项目执行：[读取](../../../../research-literature/docs/reading.md)、[生产](../../../../research-literature/docs/production.md)、[命令](../../../../research-literature/docs/commands.md)。整体边界见[科研基础索引](../../foundations.md)。

## 模型与检索策略

编码和评分统一使用`research_literature.search.qwen.QwenEncoder`。工作台按两侧实际编码配置决定是否共用已加载实例。文献查询逐次传入文献指令，变量编码和重排使用变量配置。变量向量、配置及来源指纹由 Grammosaic 维护，文献配置、索引和发布清单由文献基础维护。

子项目`rerank(query, hits, scorer, instruction=...)`供消费者显式重排并保留来源定位。当前助手的`literature.hybrid`继续使用RRF融合，本批没有自动添加重排步骤或改变检索数量。变量发现继续使用其原有可选重排流程。查询表达、多次查询、分类路线、是否扩展搜索和深入阅读由应用skill与Agent判断；原文、章节和引文核对由文献库执行。

研究保存的来源回读、紧凑反馈、收藏和引用导航保持应用职责，库不接收研究账户、任务或证据回执。技术读取说明的权威来源为[子项目读取接口](../../../../research-literature/docs/reading.md)。
