# 整体结构与维护顺序

四个顶层项目分别负责共享工作台、数据基础、文献基础和统计基础。它们随同一个 Git 版本交付。Python 包前面的第二层 grammosaic 是应用发行目录，里面的小写同名目录是 Python 导入包。单纯消除名称重复没有足够收益。

## 用一个研究动作看边界

以专家修正某条社会—语言配对为例。固定版本的来源记录和通用配对规则由 research-data 提供。专家对这项研究中指定记录的决定、产生的新材料及其关联保存在应用的 research 层。助手工具和前端负责发起与呈现这个操作。冻结输入以后，research-methods 使用提供的样本和数值设计计算。共享数据规则变动与一次研究中的修正应当能分别测试。同样，research-literature 管理共享文献源与读件，用户上传 PDF 的所有权、处理任务及它在当前研究中的引用属于工作台。

## 容易改错地方的维护任务

| 维护任务 | 目前的实际位置与问题 | 建议 |
|---|---|---|
| 改变助手如何交付研究结果 | 稳定指引在 research_guidance.py；tool_feedback.py 分派回执，文献、报告、模型结果和预测检查已有各自的读取或反馈模块 | 先按[助手调用链](assistant/README.md)定位修改位置。改变投影后比较已有回执、证据位置及按需明细 |
| 改变一次研究操作 | 用户和助手共用 ResearchService。方案采用由 research/plan_adoption.py 保存，准备的材料由 preparation_adoptions.py 冻结，方案准备、编译与启动由 plan_execution.py 接续。重复操作回执由 operation_receipts.py 读取 | 修改材料解释先查当前采用，修改实际分析先查冻结来源。见[工作台写入链](app/workspace.md#材料范围与执行) |
| 改变前端接续 | 工作台负责跨页跳转，研究历程的窗口、路径读取、图和阅读组件集中在 frontend/src/features/research-history | 改变完成提示查 useHistoryWindow，修改图上交互查 ActivityCanvas，追踪跳转查 Workspace。见[历程实现](app/research-history.md) |
| 调整 Area 赋值 | [research-data 地理关联](../../../research-data/docs/geographic-areas.md)生成正式资产。应用的 coordinates.py 供样本和模型读取有效地点，area_catalog.py 核对旧冻结目录 | 正式规则在数据基础维护；澳大利亚边界、手绘轮廓、旧最近点方法和目录重建见[历史实验](../../scripts/experiments/geographic_areas/README.md) |
| 调整变量或文献检索 | [变量配置](../../grammosaic/assistant/variables/retrieval_profile.py)随变量索引发布，[文献配置](../../../research-literature/research_literature/search/profile.py)随文献索引发布。两者各自选择固定版本的 Qwen 技术参数 | 修改指令、权重或索引时从对应领域入手。两侧编码配置相同时工作台共享 GPU 实例，指令按查询传入；编码版本分开时各自延迟加载 |
| 找到当前设计 | 设计书、实现参考、技术手册、体检与实验记录并存。内部状态和部分交接材料含部署与用户使用记录 | 设计书回答为何这样设计，实现参考指出当前入口，操作手册说明如何运行。实验结论进入设计书时保留出处；安装现场和个人使用记录单独保存 |
| 从公开数据重建环境 | 过去的安装命令以已经准备好的数据为起点，源准备函数分散在各数据库模块 | 固定来源与统一准备入口归 research-data；应用只检查科学基础并构建自己的关键词索引。共享文献库可单独初始化为空 |

此表根据源码、依赖路径、实际资料和安装实验整理。科学结论与统计模型本身仍应由相应方法的专门验收核查。优先整理会影响下一次改动归属的部分，保持可独立使用的三个科学基础包。

## 项目命名

名称先指出对象，再指出职责。Python 模块使用小写词组与下划线，例如 `research_guidance.py` 和 `tool_feedback.py`。直接运行的维护脚本使用动作和对象，例如 `initialize_workspace.py`。React 组件使用大写开头的词组，hook 使用 `use` 开头的动词或对象名。单词已经能唯一说明职责时可以保留，例如 `posterior.py`。同名模块优先检查它们是否共同承担某项职责，仅在单看目录和导入语句仍难以定位时改名。

本次已将研究删除的事务步骤集中到 research/deletion.py，工作台服务保留所有权和事务控制；助手面板大小偏好由前端助手功能目录维护；三类跨库关联读件统一由 research_data.linking 导出。旧资产迁移后，标准目录使用选定的数据根定位 EDGE，单独导出的关联文件仍使用其记录的来源。

R 脚本沿用本项目的小写下划线加大写扩展名，例如 `predictive_draws.R`。可导入函数沿用 `psis_loo()` 等小写下划线形式。前端组件用 PascalCase，普通 TypeScript 函数使用 camelCase；文件按其主要导出命名。评审优先看名称能否说明科学对象、输入输出或操作。跨语言实现同一个概念时使用一致的领域词。
