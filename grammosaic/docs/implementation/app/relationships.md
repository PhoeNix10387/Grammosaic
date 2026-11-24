# 关系分析应用

实现位于 [relationships/](../../../grammosaic/app/relationships/)。应用消费当前 v3 规格、输入和结果类型，维护研究归属、保存绑定、队列与停止；科学定义由 [additive_contracts.py](../../../grammosaic/modeling/methods/additive_contracts.py) 维护。

## 保存身份与执行

| 身份 | 用途 |
|---|---|
| preparation job／generation | 应用准备任务与代次 |
| source_preparation_id／preparation_id | 原宽表内容绑定 |
| workspace plan id／version | 可编辑研究方案；见[工作台对象](workspace.md) |
| numerical plan id／revision | 由实际准备绑定的计算规格及修订 |
| input job／input_id | 应用输入任务与数值内容 |
| run id／generation | 实际运行与执行代次 |
| result handle／value.result_id | 应用结果句柄与数值结果内容 |

内部 `SaveSpecification`、`OwnedInput`、`OwnedResult` 直接使用领域规格与视图。原输入和结果必须对应原规格与准备；修订方案不换挂结果，源码变化本身不把结果改称新计算。HTTP 不接受任意产物路径。

入口为 `/api/researches/{research_id}/relationships`。

| 操作 | 行为 |
|---|---|
| `POST /plans/{plan}/start` | 只按已保存规格 ID／修订号准备输入并排队运行；请求不携带另一份设置 |
| `GET /` | 列举实际执行规格 |
| `GET /plans/{plan}` | 读取实际规格及原修订 |
| `POST /plans/{plan}/inputs` | 单独准备输入 |
| `POST /plans/{plan}/runs` | 基于原 ready 输入请求运行 |
| `GET /plans/{plan}/jobs`、`GET /jobs/{job}` | 读取实际进度 |
| `POST /jobs/{job}/stop` | 停止本代工作，拒绝迟到提交 |
| `POST /jobs/{run}/predictive/{kind}/retry` | 在原成功拟合上按需启动先验预测，或重试失败、停止的单项检查 |

可编辑采用值只经工作台方案保存；绑定入口 `plans/{id}/compile` 生成执行规格。执行内部使用同一绑定逻辑。按钮与自然语言开始使用同一准备／运行逻辑。一次明确开始足够；实际用户消息由宿主保存，模型建议不产生执行意图。跨资料准备的接续见[研究动作](research-actions.md)。活动计算不能被新的测量、范围或参数暗中替换。

不同方案可以进入同一数值队列；重复的同输入同类任务才被拒绝，不再用全研究活动任务阻止编辑。原运行按提交时的条件完成；输入准备后若实际规格已变，不自动按新规格运行。

队列登记并终止实际进程，恢复时处理未完成任务，不自动重放计算。停止保留已形成的有效成果；提交核对实际输入、状态和代次。

## 结果与检查

局部 ESS 在成功拟合的原 run 上按需计算；入口为 POST `/relationships/jobs/{job_id}/ess`，只支持现行已定义的无语系层级模型。默认后处理不计算 ESS。`ess_status` 区分 not_computed／running／available／failed／stopped，失败提供 `ess_error`。ESS 失败不把成功拟合标成失败，读取或恢复也不自动追加 ESS。

拟合发布后，结果读者根据运行代次、原输入与结果身份验证归属。运行在后处理期间为 `running`，之后可为 `succeeded`、`failed`、`stopped` 或 `interrupted`；只要原结果已经发布且绑定有效，即可读取。后处理依次处理 LOO、概率汇总与预测检查。概率汇总与LOO、后验PPC直接复用拟合保存的全部2,000次联合后验，概率生产不单独指定draws或seed，也不启动另一个抽样进程。概率来源包含共同材料身份、原输入／结果身份、抽样数与原抽样种子。

拟合后自动运行后验预测，使用上述共同材料。先验预测按需启动，启动时默认抽样 300 次；seed=20261013用于预测模拟。先验只绑定原input，后验绑定原input/run。产物保存在input/predictive/prior和run/predictive/posterior。两类检查分别记录状态和errors，一类失败不阻断另一类，也不遮蔽原拟合。抽样数量不等同于尾部精度保证。

单项入口要求运行状态为 `succeeded`。研究者可首次启动未计算的先验检查，也可重试失败或停止的检查；已发布拟合的读取资格和单项重试资格分别校验。`RetryPredictiveCheck` 携带 operation_id 与原 expected_generation，复用原输入、结果、draws、seed 和数值池；不会拟合或重算另一项已成功检查。运行记录保持 succeeded，只有相应 predictive 状态更新；原结果始终可读。原 stop 入口可停止这次检查，恢复时也只中止未完成的检查，不更改已保存结果的代次。

服务恢复在结束原计算进程后，同步原预测检查目录的未完成状态；完整检查文件保留。只写入请求、尚未写入执行状态时发生中断，也能经同一明确重试入口继续。数据库停止状态与磁盘状态一致后，读者不会把已经失去进程的检查长期显示为运行中。

`ResultView.diagnostics` 组合原输入／结果所绑定的当前 prior/posterior predictive 状态：not_performed、running、complete、failed、stopped。读取仅核对保存的请求与状态，不抽样、不递归读取完整预测摘要，也不改拟合文件。实际预测量从独立预测入口读取；先验敏感性是另一项工作，不能由预测检查完成推断已经做过。

独立预测读取沿原输入／拟合结果核对文件完整性与冻结事实，不再为检查配对生成整份`ResultView`及概率、ESS等附属视图。`read_saved_predictive`一次读取保存请求和执行状态，已完成时直接解析`review.json`为类型化检查；助手沿同一类型输出，省去中间字典再次校验。原检查、抽样、完整证据回执与引用不变。文件尚未提交而随后作业快照首次报告`available`时，再核对一次新提交；已声明完整却缺文件、损坏或身份不符仍报错，不通用重试或重新计算。

预测读取的参数组合在应用入口解释：prior 不带结果身份，posterior 需要完整的原结果身份。错误组合返回 `invalid_input`／HTTP 400，助手收到原因后可修正；真正的输入／结果错绑仍拒绝，不将参数形状错误混同为版本变化。

## 共同读取

| 操作 | 内容 |
|---|---|
| `GET /inputs/{job}?input_id=…` | 原规格、输入事实、与该数值规格当前修订的匹配情况 |
| `GET /results/{handle}?input_id=…&content_result_id=…` | 绑定原输入的结果 |
| `POST /inputs/{job}/contributions` | 原 scope 与 offset／limit 的贡献分页 |
| `GET /inputs/{job}/measurement?input_id=…&variable_id=…` | 原测量定义、实际解释及采用范围 |
| `POST /inputs/{job}/location?result_handle=…` | 原事实或结果定位 |

模型输入保存完整测量定义、`measurement_readings`、准备时的 `execution_input`、实际 `model_scope` 与 `sample_members`，与数值矩阵和贡献同属原输入。measurement 读者返回 `MeasurementDefinition`、确切解释、内容引用、numeric、adoption 和 preparation_binding；不补读当前材料或公共代码本。

前端和助手读取同一 `OwnedResult.value`。贡献分页不重算权重；解释引用保留原 `facts.pointer`，只在外层组合引用路径。准备绑定、选项和支持读取见[资料准备](preparations.md)。

当前读者只支持明确语言级 observation_model 的现行格式。实际保存内容缺少必需定义或绑定时明确失败，不通过转换、补绑定或重新拟合维持退役格式。当前可用范围见[状态](../../status.md)。
