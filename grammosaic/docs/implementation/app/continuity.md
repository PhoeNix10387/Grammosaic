# 原引用与阅读接续

`ResearchContinuity` 只保存 `reading` 和 `return_to`。未完成设计属于明确的 `WorkspacePlan`，不再另存全研究唯一草稿。
保存阅读位置、查看原结果或返回来源不采用分析范围，也不启动计算。

主要实现为 [continuity.py](../../../grammosaic/app/research/continuity.py)、[类型](../../../grammosaic/app/research/contracts/continuity.py) 与 [navigation.py](../../../grammosaic/app/evidence/navigation.py)。浏览器使用 [Study.saveContinuity](../../../frontend/src/shared/study.ts)。

| 阅读 kind | 保存内容 |
|---|---|
| relationship | 原焦点，plan／input／result／contributions／measurement／location，分页、scope、contrast_index 和滚动 |
| diagnostic | 原 PredictiveDiscussion、输入／结果焦点和滚动 |
| data | 原 WideDiscussion 或 InclusionDiscussion 和滚动 |
| reference | 原 task、canonical reference 和滚动 |
| interpretation | 原 task、解释 JSON pointer 和滚动 |
| source | 原 task／reference／文献身份、阅读模式、页码、缩放和滚动 |

## 读写

`GET /api/researches/{research_id}/continuity` 返回保存值和 `view_version`；PUT 接收操作身份、`expected_view_version` 和完整 continuity。
这项版本只避免覆盖阅读位置，不是科学选择版本。原目标必须可读且属于本研究，不以最新结果补齐不完整身份。
外部领域读取在写事务外完成，提交时核对必要身份和停止代次。相同操作重试使用原回执。

普通 SaveView 省略 continuity 时保留原值；显式改变它须走专用入口。前端保存失败保留当前位置，未知提交沿原操作重试；后来手势不被较早响应覆盖。
切换方案使用方案保存接口，不能借阅读保存来更改设计。

## 原引用导航

`POST /api/researches/{research_id}/evidence/resolve` 接收原 task_id、reference 和可选 return_to，返回原研究／任务／引用身份、状态、类型化目标及原定位值。
拥有权检查先于来源读取。原任务、工具产物与请求身份须相符；JSON pointer 保留原转义与数组索引，结果事实 pointer 仍相对原结果。

原输入、结果、贡献、定义和解释使用同一个科学读者。错身份明确冲突，不跳到最新对象；未知 E 别名不猜导航位置。
`source:` 引用对应原任务保存的 literature.read 产物、文献身份和合法页码。导航不会解析、索引或上传文献。

诊断读取和返回共用 [frozen_reviews.py](../../../grammosaic/app/evidence/frozen_reviews.py) 与 [data_reviews.py](../../../grammosaic/app/evidence/data_reviews.py)。

## 委托中的可复用材料

启动持久研究委托时，助手将专家明确要求保存并沿用的测量按原话登记为交付项，
并注明应采用源测量还是本研究的派生测量。后续意见保留真实用户消息身份；
修订该项会清除原选择。分析中间列及未要求留存的敏感性版本无需逐项登记。
代码测量可在保存时同时按交付项从普通材料架回读，也可用精确材料及测量身份重新选择已存材料。
回读保留测量、采用解释、对象范围和类别选择。正式交付在同一事务中检查当前材料架；
移除、排除或改变已经确认的采用口径会使相应项目待补齐，改显示名不改变测量的身份。
