# 社会侧缺失推断与主动补证的独立复算

这里是隔离实验，不注册为助手工具，也不写研究数据库。先读[评价约定](registry.md)。运行目录应在开发产物目录内，包含原始行号、模拟真值和完整轨迹。以下命令从应用根目录运行，依赖已准备的公开资料，使用 Linux 环境。

```bash
set -e
source scripts/dev/env.sh
umask 077
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
out="$(mktemp -d "$PWD/runtime/development/society-evaluation-XXXXXXXX")"
src=scripts/experiments/sample_evaluation
module=scripts.experiments.sample_evaluation
python "$src/snapshot.py" ../research-data "$out"
Rscript --vanilla "$src/check_snapshot.R" ../research-data "$out"
python -m "$module.simulation" "$out" pilot
python "$src/scoring.py" "$out" plan
sha256sum "$src"/*.{R,py,md,html} "$out"/{design.json,frame.csv,pilot.csv} ../research-methods/src/research_methods/*.py > "$out/lock.sha256"
for phase in estimate prediction active; do
    python -m "$module.simulation" "$out" "$phase"
    python "$src/scoring.py" "$out" "$phase"
done
sha256sum --quiet -c "$out/lock.sha256"
python -m "$module.replay" "$out"
Rscript --vanilla "$src/check_intervals.R" "$out"
python "$src/report.py" "$out"
echo "$out/report.html"
```

每项任务按阶段、条件、独立总体编号及用途派生种子。先导只用于确定次数，估计和外层预测各用独立总体。请勿在已有输出目录重新启动模拟。中途错误会保留未完成分片，评分程序检查完整编号与重复记录。可单独重跑评分和作图。另行验证新的研究假设时，应换用未见任务和新随机序列。本次结果已用于判断方法局限。

| 模块 | 输入及边界 |
| --- | --- |
| snapshot.py 与 check_snapshot.R | 比对 CLDF 与正式读取入口。共用既定对应，独立检验成员、编码与每语言总权重。不能据此确认配对的语言学有效性 |
| populations.py | 社会单位、真实测量、可见部分及适用状态。仅半合成条件读取真实谱系、地区及语言到社会的对应。模拟依赖是共享扰动，不拟合真实过程 |
| estimators.py 与 simulation.py | 被测统计组件只接收可见资料。完整数据参照在其他估计之后计算。按外层留出独立做训练内选择。分片保存每个总体的原始与可见值、随机输入、筛选和失败原因 |
| acquisition.py | 按当前可能集合做决定，揭示对应结果后更新。稀疏组标记独立分配，未给它设定预测价值。对照适用于有相同机会和固定单位成本的小问题 |
| scoring.py | 标准库独立评分。区间缺失不计入条件覆盖率，另给出全部尝试中既交付又覆盖的比例。逐项对照获得的答案和隐藏真值。较大的实际问题不能从小规模枚举直接推断 |
| replay.py 与 check_intervals.R | 每种条件前十个独立总体从种子复算，逐项比对，再导出各次补全供 R 由原始计数和群体残差重算 |

方法依据与范围见[补全与推断](../../../../research-methods/docs/completion.md)及[主动查证](../../../../research-methods/docs/verification.md)。本地验收索引见[第二阶段第 17 批](../../../docs/plans/research-system-redesign.md#第-17-批统计方法的独立评价)。

## 依赖结构的复核

[固定设计](dependence.md)单列区间适用条件。先完成上面的名录核对和公开生成实验。开发环境中从应用根目录运行下式，`out` 指向包含 `estimate/dependent` 和 `frame.csv` 的实验目录。新输出目录与旧实验目录分开。

```bash
python -m scripts.experiments.sample_evaluation.dependence ../research-data "$out" "$new_output"
```

输出的 `members.json` 给出逐条纳入关系和排除原因，`estimates.csv` 与 `metrics.json` 保留所有场景的分母、不可估计数、宽度、精度和配对差。每场景的 NPZ 分开保留均值和各个区间的半宽，空区间为 NaN。重新执行时按原树和原坐标构造生成协方差，用[统计包的独立投影与得分计算](../../../../research-methods/docs/dependence.md)核对。已知生成分量只用于模型校准参照，不能将其作为实际研究的可用估计量。

## 社会侧的遮盖、估计和资料核查

[固定的三部分设计](society.md)规定候选、关系划分、生成机制、主指标和失败分母。在同一环境下，`out` 为上文已有的名录及逐次模拟目录，`rep` 为新的隔离输出目录。在应用根目录执行。原名录和早期试验原始轨迹分别用于冻结校验和历史复算，历史复算保留当时的选择规则。

```bash
python -m scripts.experiments.sample_evaluation.social_background ../research-data "$out" "$rep"
python -m scripts.experiments.sample_evaluation.social_prediction "$rep"
python -m scripts.experiments.sample_evaluation.social_estimation historical "$out" "$rep"
python -m scripts.experiments.sample_evaluation.social_estimation "$rep" 5
python -m scripts.experiments.sample_evaluation.source_value "$rep"
```

`catalogue.json` 和 `background.json` 保留测量含义、提名和排除理由、原记录及书目标识。`masked/` 含每折独立训练、剔除、留出成员和预测，重复划分时可以核对同一社会。`earlier.csv` 与 `estimates.csv` 分别使用旧轨迹与本次重新生成的总体。末尾参数为进程数。二者都须连同交付数、模拟标准误和区间覆盖率阅读。`source-trials.jsonl.gz` 逐题保留各策略共用的隐藏真值与潜在回答，`source-results.json` 同时给出成本、误差以及把答复误当确证时的错误。

[覆盖范围对照](conditional_prediction.md)在主分析后另行提出。使用 `python -m scripts.experiments.sample_evaluation.conditional_prediction "$rep"` 在相同划分上比较按支持情况使用扩展分组或原基准的策略。`conditional/` 中的改善只说明这些遮盖任务下的预测表现。它不构成对未知记录、实际插补后估计或新的独立研究的保证。
