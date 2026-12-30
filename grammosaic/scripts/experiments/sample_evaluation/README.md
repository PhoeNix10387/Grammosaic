# 样本、依赖与缺失推断的独立复算

这里是隔离实验，不注册为助手工具，也不写研究数据库。下列四项实验均可从固定的公开资料直接复算。运行前应[选定资料安装](../../../../research-data/docs/geographic-areas.md#独立重建地理关联)，命令优先读取 `RESEARCH_DATA_ROOT`，未设置时使用工作台的 `GRAMMOSAIC_RESEARCH_DATA_ROOT`。两者均应使用公开资料的绝对路径。

| 问题 | 复算与证据 |
| --- | --- |
| 一种语言对应多个社会时，平分权重与筛选比较组的先后顺序有何影响？ | [名词双数与动产继承](paired_weights.md)核对 530 个配对、两组实际分母和 499 轮共同重抽。 |
| 改变网格精度与改变空间相关假设，分别怎样影响比较？ | [WALS 并列结构](spatial_reading.md)固定 81 种语言，回查树叶、实际位置、指定距离内的位置对与各次估计。 |
| 已知农业依赖后，增加辅助测量能否改善预测？ | [社会与语言候选](conditional_prediction.md)比较训练范围、书目隔离与逐条回退，[运行命令](#按社会记录遮盖的预测检验)生成逐折原件。 |
| 一整个语系的社会记录缺席时，婚后迁居方式的比例还能确定到什么程度？ | [整系遮盖](group_recovery.md)分别检查实测范围、补全情景、留出真值和各次供体。 |

命令将可再生结果放在各自任务的 `scratch/`。需要引用实验时，把输入依据、设计和版本校验文件、实际结果与失败记录等留在任务的 `experiments/<实验名>/`，按[开发任务的留存](../../../runtime/README.md#开发任务的留存)核实复算条件。

## 社会侧估计、预测与主动补证的模拟

先读[评价约定](registry.md)。运行目录应在开发产物目录内，包含原始行号、模拟真值和完整轨迹。以下命令从四项目仓库根目录运行，依赖已准备的公开资料，使用 Linux 环境。

```bash
set -e
export GRAMMOSAIC_SECRETS_FILE=/dev/null
source grammosaic/scripts/dev/env.sh
cd grammosaic
umask 077
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
out_task="$(bash scripts/dev/new_experiment.sh society-evaluation)"
out="$out_task/scratch"
src=scripts/experiments/sample_evaluation
module=scripts.experiments.sample_evaluation
data="${RESEARCH_DATA_ROOT:-${GRAMMOSAIC_RESEARCH_DATA_ROOT:?请先指定公开资料根目录}}"
python "$src/snapshot.py" "$data" "$out"
Rscript --vanilla "$src/check_snapshot.R" "$data" "$out"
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

方法依据与范围见[补全与推断](../../../../research-methods/docs/completion.md)及[主动查证](../../../../research-methods/docs/verification.md)。本地验收索引见[第二阶段第 17 批](../../../docs/plans/archive/research-system-redesign.md#第-17-批统计方法的独立评价)。

## 依赖结构的复核

[固定设计](dependence.md)单列区间适用条件。先完成上面的名录核对和公开生成实验。开发环境中从应用根目录运行下式，`out` 指向包含 `estimate/dependent` 和 `frame.csv` 的实验目录。新输出目录与旧实验目录分开。

```bash
dep_task="$(bash scripts/dev/new_experiment.sh dependence)" || exit 1
new_output="$dep_task/scratch/case"
python -m scripts.experiments.sample_evaluation.dependence "$data" "$out" "$new_output"
```

输出的 `members.json` 给出逐条纳入关系和排除原因，`estimates.csv` 与 `metrics.json` 保留所有场景的分母、不可估计数、宽度、精度和配对差。每场景的 NPZ 分开保留均值和各个区间的半宽，空区间为 NaN。重新执行时按原树和原坐标构造生成协方差，用[统计包的独立投影与得分计算](../../../../research-methods/docs/dependence.md)核对。已知生成分量只用于模型校准参照，不能将其作为实际研究的可用估计量。

## 按社会记录遮盖的预测检验

给定已知的农业依赖档位，其他社会资料和语言背景能否改善对未见社会的预测？[原设计](society.md)区分同一语系、未见语系和未见地区。[覆盖范围对照](conditional_prediction.md)同时检验只在部分社会具备辅助资料时逐条回退的策略。

下面的命令可独立运行。从仓库根目录加载开发环境，指定含 CLDF 原件、语言与社会对应表及地区库的资料根目录。使用新输出目录。若需要核对已有配对名录，可在命令末尾加 `--reference "$out/frame.csv"`。

```bash
set -e
export GRAMMOSAIC_SECRETS_FILE=/dev/null
source grammosaic/scripts/dev/env.sh
umask 077
data="${RESEARCH_DATA_ROOT:-${GRAMMOSAIC_RESEARCH_DATA_ROOT:?请先指定公开资料根目录}}"
cd grammosaic
rep_task="$(bash scripts/dev/new_experiment.sh social-prediction)"
rep="$rep_task/scratch/case"
python -m scripts.experiments.sample_evaluation.social_prediction "$data" "$rep"
```

| 文件 | 可复核内容 |
| --- | --- |
| `catalogue.json` 与 `background.json` | 快照、测量定义、候选、排除反例。每个社会保留原始行号、编码、逐项书目和关联语言。 |
| `masked/目标-划分-书目范围-候选集.json` | 外层训练、留出和剔除的社会标识，训练内选择依据、每条基准与扩展预测、回退或无支持原因。 |
| `masked/summary.json` 与 `masked/methods.json` | 完整分母、不同社会数、每个种子和合并的评分、概率校准、书目交叉次数及方法文献。 |

三种事件、三种划分及两档来源隔离共 18 组。在每组的相同划分上分别允许社会候选（`social`）和再加入 GB030、GB051（`combined`）。[统计包](../../../../research-methods/docs/auxiliary-prediction.md)负责筛选、预测和评分。[独立核算](conditional_prediction.py)用原始档位逐格重算事件频率，核对每条预测、候选组间的共同分母和实际隔离，并保留每折训练总体比例作为额外对照。

## 社会侧估计和资料核查

接续上面的 `rep`，在应用根目录执行。`out` 指向[固定设计](society.md)所需的原模拟轨迹。只有历史复算需要该轨迹。

```bash
python -m scripts.experiments.sample_evaluation.social_estimation historical "$out" "$rep"
python -m scripts.experiments.sample_evaluation.social_estimation "$rep" 5
python -m scripts.experiments.sample_evaluation.source_value "$rep"
```

`earlier.csv` 与 `estimates.csv` 分别使用旧轨迹与本次重新生成的总体。末尾参数为进程数。二者都须连同交付数、模拟标准误和区间覆盖率阅读。`source-trials.jsonl.gz` 逐题保留各策略共用的隐藏真值与潜在回答，`source-results.json` 同时给出成本、误差以及把答复误当确证时的错误。
