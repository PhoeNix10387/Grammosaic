# 研究记忆与纠正

[共同研究记录读者](../../../grammosaic/research/records.py) 整理重要发现、专业指导、推进理由、最终解释及纠正关系。记忆、研究图、图表解释和报告共用它。发现与理由复用 `MemoryRow`，专业指导保留在共同状态的 `requirements`；任务事件和原工具产物继续保存历史，不全部变成当前记忆。

## 内容与状态

`MemoryEntry` 的 `title/summary` 供目录阅读，`content` 保存全文，`basis/qualification/limitations` 保留判断类型、限定与限制。`bindings` 分别保留每份原分析、修订、输入和结果身份；多结果判断逐份核对，不能因无法合并成一个绑定就判为失效。缺失身份不从当前方案补填。

- `status` 表达记录本身是当前判断、已被替代还是需要重新检查。`needs_review` 只用于真实的原依据缺失、无效引用或显式依赖变化，具体原因放在 `review_reasons`；不是科学正确性评分。
- `applicability` 独立表达与本次明确讨论对象的关系：未指定目标、匹配、其他范围或原范围无法判断。切换对象不会使原结果解释失效。
- `note/correct/retire` 表达新增、纠正和不再采用。纠正链保留 `supersedes/superseded_by`；撤回本身是当前有效的撤回事实，不能因过滤旧版本而丢掉理由，也不能把被撤回的意见继续当指导。

专业指导的人工纠正或撤回直接更新原 requirement 及其修订，不另写一条与它竞争的 MemoryRow。原文字、作者、对象范围和历史保留；撤回理由独立保存。试验范围也保留原 trial 身份。依赖被修正、撤回、缺失或待核实记录的判断沿显式 `related_record_ids` 标为待核实，原计算与解释正文不自动改写。

专业指导的适用范围由显式 `targets` 决定，空列表表示整个研究。原消息附带的图表、选中对象保存在 `references`，说明意见提出的背景，不自动把全研究指导缩为只适用于那张图。切换讨论对象后，全研究指导仍然可读；局部指导按原范围选择。

## 目录与按需读取

助手的 `research.memory` 可按实际对象、委托和记录类型读取，默认不列被替代版本；需要旧判断时指定 `include_superseded`。目录保留摘要、限定、来源关系及 `research.record.read` 入口。原全文和科学明细不预装；候选、普通工具调用、旧失败与旧任务缺口留在 `research.history` 和原证据中。

主循环每次模型调用前从同一读者刷新有关记录：根据发出消息时的明确对象、原任务／委托和显式关联选取；没有具体对象时提供研究概览。同轮后续请求标明新增或变化的记录及离开当前范围的记录。没有另存模型摘要、推测浏览器焦点或新增向量记忆库。

`research.record.read` 返回当前记录与修正关系；`evidence.result` 读取当时实际保存的快照。历史消息保留原文，并按原任务关联现行记录，不把后来的纠正改写成助手当时已经知道。前端记录窗口和研究图使用相同内容；报告保留相关限定、待核实原因及不再采用的理由，已保存报告不自动改写。

## 人工修改与来源边界

| 请求 | 含义 |
|---|---|
| `GET /api/researches/{id}/records/{record_id}` | 原记录的当前说明、状态与纠正关系 |
| `POST /api/researches/{id}/records` | 保存重要发现、理由或其修正；助手使用同一服务 |
| `GET /api/researches/{id}/memory` | 研究记录快照，不指定数值讨论对象 |
| `POST /api/researches/{id}/memory/snapshot` | 附明确 discussion_target 的快照 |
| `POST /api/researches/{id}/memory` | 人工备注、纠正或撤回，带原版本与 snapshot_token |

[HostMemoryService](../../../grammosaic/app/research/memory.py) 的 token 防止人工修改覆盖新的判断；它不授予权限。token 比较研究版本、当前记录投影和相关来源任务的代次／停止事实，不扫描全历史 artifact 或把普通进度当记忆冲突。需要写入时仍核对所选原来源、真实规格和输入／结果；单纯修改记录不要求先打开某个数值结果。

人工写入在短事务中核对归属、原回执和版本；来源已停止或发生实际冲突时保留编辑并要求重读，不改挂别的对象。原来源必须属于本研究及任务，canonical 位置和冻结身份相符。导航与纠正沿 [frozen_reviews.py](../../../grammosaic/app/evidence/frozen_reviews.py) 和 [data_reviews.py](../../../grammosaic/app/evidence/data_reviews.py) 读取实际对象，不重算科学结果。

`research.record.save` 在写事务前读取依据，事务内复查研究／记录修订与任务代次；正常提交即对工作台可见，后来任务失败不抹掉已保存判断。成功幂等重试返回原回执；已被替代的记录不能再作为新的纠正分支。`motivates` 只能关联实际工作，不把方案容器后来新增的运行追认为旧理由推动。
