# 保存任务的离线审阅

[assistant_review.py](../../../scripts/check/assistant_review.py) 将已有任务、工具产物和事件导出供人工检查。它不访问账户数据库、当前资源、检索服务或模型，也不补齐缺失证据。

输入 JSON 包含 `task`、按原引用映射的 `artifacts`，以及可选 `events`。task 是保存的 TaskOut 类对象；artifacts 值是完整原 ToolResult，不能用空对象代替真实阅读。输入与输出都必须位于 `ResourceConfig().runtime_root` 内，包括解析符号链接后的路径；输出目录必须尚不存在。

```bash
source scripts/dev/env.sh
python -m scripts.check.assistant_review \
  --input runtime/review-input/task.json \
  --output runtime/reviews/task-next
```

输出 `review.json` 保存完整原输入、抽取条目与缺口；`review.md` 展示定义、保存正文、主张、引用和版本；`annotations.json` 提供相关性、正文支持、内容正确性和体验的空白人工字段。比较不同任务或版本时分别导出，再并排阅读，人工注明比较对象；程序不对齐版本或生成科学评分。材料可能含私人研究内容，留在所属研究的 runtime。

只有成功 `literature.read` 的非空原 `source_text/text`，或成功 `literature.quote` 的保存 text，才标记为 `saved_body`。检索渲染、紧凑 span/chunk 与仅保留身份的内容仍是未读。源引用、精度、hash 和限制保持原记录，不用当前资源替换；离线导出不验证实时引用准确性或语义支持。

引用解析只检查提供的产物身份、状态与 JSON pointer。解释的父子主张、原 plan/input/result 绑定和 `fact_refs`／`analysis_fact_refs` 保持原位置；缺失产物、无效 pointer、未知引用及资源版本不一致明确列为缺口。找到保存值只证明它可用。导出成功不代表来源支持、科学适用或用户验收。

### 2026-11-20 · 跨研究的指令与实际请求复查

按不同研究选择保存请求，清点角色、系统指令和原生工具契约，再针对具体回合对照原问题、工具调用和交付。下表是归档请求数，代表不同日期的系统版本；本次没有重新执行这些研究。

| 归档 | 请求数 | 核查重点 |
|---|---:|---|
| [WALS 30A 实验](../../../runtime/development/wals30-sol62/requests) | 93 | 主助手 70 包、后台 23 包。后台也收到用户交付指令及允许 report=null 的说明。8 次后台 finish 均实际带 worker_output，未观察到遗漏这个字段造成的失败。 |
| [WALS 18A × EA042](../../../runtime/development/shared-state-acceptance-20261114) | 28 | 专家要求保留混合生计的原含义。另一个覆盖查询曾将空语系键误作全样本；当前工具说明、参数及材料技能均已区分未知组和总体。此批 10 个审阅请求也带有主助手的交付说明。 |
| [报告科学审阅](../../../runtime/development/reviewer-behavior-20261115) | 17 | 两阶段审阅共 7 包带同样的主助手说明。知情审阅读报告正文是核实作者实际论述所需，两阶段具有独立上下文。 |
| [GB059 × EA066](../../../runtime/development/scientific-closure-real-20261103) | 39 | 专家要求复用已有计算且首轮暂不生成报告。核查原冻结输入、结果和诊断能区分分母及估计量；旧轨迹中确有把局部回答当整体交付的错误。当前主助手契约已区分 answer 与 deliver。 |
| [已有拟合结果的追问](../../../runtime/development/result-delivery-sol62) | 另抽查 A01、A02 | 首包主动读结果概览并加载研究技能，次包直接据原估计和区间回答。已有原始数值时可直接引用，估计量、范围或选区不同仍需按需核查。 |

**本次调整。** 给内部任务单独装配符合角色的常驻指令和 finish 契约。沿用同一个循环、既定权限、审阅阶段上下文与结果结构。主助手按研究推进决策的需要读取研究技能；报告技能允许直接引用上下文中已经供给的原始结果。证据出处、阅读范围、独立审阅及交付核查要求保持有效。历史请求证明指令冲突曾经存在，未用于估算改动后的行为收益或费用。
