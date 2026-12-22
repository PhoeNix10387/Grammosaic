"""Optional workbench views of repeated designs and their original members."""

import csv
import json
import math
import re
from collections.abc import Sequence
from pathlib import Path
from statistics import fmean

from research_methods.results import save_results
from research_methods.sampling import frame_records


def _out(directory, prefix):
    if not re.fullmatch(r"[\w-]+", prefix):
        raise ValueError("Use a plain prefix")
    out = Path(directory)
    out.mkdir(parents=True, exist_ok=True)
    return out


def _csv(path, records):
    with path.open("x", encoding="utf-8", newline="") as stream:
        names = (
            dict.fromkeys(k for row in records for k in row)
            if isinstance(records, Sequence)
            else None
        )
        records = iter(records)
        first = next(records)
        writer = csv.DictWriter(stream, fieldnames=names or first.keys())
        writer.writeheader()
        writer.writerow(first)
        writer.writerows(records)


def _json(path, value):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def write_draws(
    frame,
    series,
    *,
    quantity,
    targets,
    baseline=None,
    neutral=None,
    references=(),
    prefix="sampling",
    directory="outputs",
):
    """Link SamplingSeries by display name to the same frame and separate study targets.

    Baseline and neutral are optional common reference values. No differences or
    confidence intervals are inferred from the distribution across samples.
    """
    frame = frame_records(frame)
    if not series or not frame or set(series) != set(targets):
        raise ValueError("Name a target for each design on the supplied frame")
    out = _out(directory, prefix)
    table = f"{prefix}.draws.csv"
    members = f"{prefix}.members.csv"
    metadata = f"{prefix}.sampling.json"
    designs, items = [], []
    for name, study in series.items():
        design = study.design
        by_unit = {u["unit"]: u for u in study.units}
        if len(frame) != study.summary["frame_rows"] or any(
            frame[pos][design["unit"]] != key
            or tuple(frame[pos][f] for f in design["strata"]) != u["stratum"]
            for key, u in by_unit.items()
            for pos in u["rows"]
        ):
            raise ValueError(f"Draw positions for {name} do not address this frame")
        index = len(designs)
        values = [d.estimate for d in study.draws if d.estimate is not None]
        summary = dict(
            **study.summary,
            mean_among_estimated=fmean(values) if values else None,
            minimum=min(values, default=None),
            maximum=max(values, default=None),
        )
        designs.append(
            dict(
                scheme=name, target=targets[name], design=design, summary=summary, units=study.units
            )
        )
        issue = []
        if summary["estimated"] < design["repeats"]:
            issue.append(
                dict(
                    affects="calculation",
                    message=(
                        f"计划 {design['repeats']} 轮，{summary['without_sample']} 轮未取得样本，"
                        f"{summary['not_estimable']} 轮已抽到样本但未取得估计。"
                    ),
                    source=dict(file=table),
                )
            )
        items.append(
            dict(
                key=name,
                label=name,
                kind="resampling",
                target=targets[name],
                method=quantity,
                scope="每轮成功得到的估计。范围反映给定设计下的变化。",
                source=dict(file=metadata, pointer=f"/designs/{index}/summary"),
                fields={field: field for field in summary},
                point_status=None if values else "not_estimable",
                relations=[
                    dict(
                        role="design",
                        source=dict(file=metadata, pointer=f"/designs/{index}/design"),
                    ),
                    dict(
                        role="inclusion",
                        source=dict(file=metadata, pointer=f"/designs/{index}/units"),
                    ),
                    dict(role="draws", source=dict(file=table), note=name),
                    dict(role="members", source=dict(file=members)),
                ],
                diagnostics=issue,
                references=[*design["references"], *references],
            )
        )
    _csv(out / members, frame)
    _csv(
        out / table,
        (
            dict(
                scheme=name,
                draw=f"{d.repeat}-{d.attempt}",
                quantity=quantity,
                estimate=d.estimate,
                reason=d.reason,
                member_rows=json.dumps(d.rows, separators=(",", ":")),
                baseline=baseline,
                neutral=neutral,
                repeat=d.repeat,
                attempt=d.attempt,
                state=d.state,
            )
            for name, study in series.items()
            for d in study.draws
        ),
    )
    _json(out / metadata, dict(designs=designs))
    return save_results(out / f"{prefix}.science.json", title=quantity, items=items)


def write_trials(
    frame,
    trials,
    *,
    title,
    quantity,
    member_unit,
    member_role,
    scope,
    prefix="checks",
    directory="outputs",
    references=(),
):
    """Show one mark per estimable trial and trace the units actually changed.

    Each trial supplies a label, group, zero-based rows, estimate or reason,
    and optional scalar details. Quantity, scale and target must be common.
    """
    frame = frame_records(frame)
    out = _out(directory, prefix)
    members = f"{prefix}.members.csv"
    table = f"{prefix}.csv"
    plotted = f"{prefix}-points.csv"
    chart = f"{prefix}.view.json"
    summary = f"{prefix}-summary.csv"
    rows, points, selections = [], [], []
    groups = {}
    for i, trial in enumerate(trials):
        group = trial["group"]
        estimate = trial["estimate"]
        reason = trial.get("reason")
        selected = list(trial["rows"])
        if (
            not group
            or not trial["label"]
            or any(type(index) is not int or not 0 <= index < len(frame) for index in selected)
            or len(selected) != len(set(selected))
        ):
            raise ValueError("Give a group, label and distinct original positions for each trial")
        if estimate is None:
            if not reason:
                raise ValueError("Write the reason the trial could not be estimated")
        elif not math.isfinite(estimate):
            raise ValueError("Use finite values or explicit failures")
        row = dict(
            trial=i + 1,
            group=group,
            label=trial["label"],
            estimate=estimate,
            reason=reason,
            member_role=member_role,
            member_rows=json.dumps(selected, separators=(",", ":")),
        )
        details = trial.get("details", {})
        if set(row).intersection(details):
            raise ValueError("Give additional columns distinct names")
        rows.append({**row, **details})
        indices, values = groups.setdefault(group, ([], []))
        indices.append(i)
        if estimate is None:
            continue
        values.append(estimate)
        mark = str(i + 1)
        points.append(dict(trial=mark, group=group, label=trial["label"], estimate=estimate))
        sources = [
            dict(artifact_name=plotted, row_indices=[len(points) - 1]),
            dict(artifact_name=table, row_indices=[i]),
        ]
        if selected:
            sources.append(
                dict(
                    artifact_name=members,
                    row_indices=selected,
                    sample_members=True,
                    member_unit=member_unit,
                    member_group=member_role,
                )
            )
        selections.append(dict(id=mark, label=trial["label"], unit=quantity, sources=sources))
    if not rows or not frame:
        raise ValueError("Supply original members and all trials")
    _csv(out / members, frame)
    _csv(out / table, rows)
    if points:
        _csv(out / plotted, points)
        _json(
            out / chart,
            dict(
                title=title,
                primary=True,
                description=(
                    f"{scope}。每个点是一次试算，选中后可查{member_role}。"
                    f"共 {len(rows)} 次，{len(points)} 次得到估计。"
                ),
                chart=dict(
                    kind="scatter",
                    source=dict(artifact_name=plotted),
                    x="group",
                    y="estimate",
                    x_scale="category",
                    point_key="trial",
                    x_jitter=0.22,
                    x_label="比较条件",
                    row_unit="一次试算",
                    y_label=quantity,
                    category_order=[k for k, (_, v) in groups.items() if v],
                ),
                selections=selections,
            ),
        )
    summaries, items = [], []
    for group, (indices, values) in groups.items():
        record = dict(
            group=group,
            attempts=len(indices),
            estimated=len(values),
            minimum=min(values, default=None),
            maximum=max(values, default=None),
        )
        items.append(
            dict(
                key=group,
                label=group,
                kind="sensitivity",
                unit=quantity,
                scope=scope,
                source=dict(file=summary, rows=[len(summaries)]),
                fields={field: field for field in record if field != "group"},
                point_status=None if values else "not_estimable",
                relations=[
                    dict(role="trials", source=dict(file=table, rows=indices)),
                    dict(role="members", source=dict(file=members), note=member_role),
                    *([dict(role="figure", source=dict(file=chart))] if values else []),
                ],
                diagnostics=[]
                if len(indices) == len(values)
                else [
                    dict(
                        affects="calculation",
                        message=f"共有 {len(indices) - len(values)} 次未能估计，原因见试算表。",
                        source=dict(
                            file=table, rows=[i for i in indices if rows[i]["estimate"] is None]
                        ),
                    )
                ],
                references=references,
            )
        )
        summaries.append(record)
    _csv(out / summary, summaries)
    return save_results(out / f"{prefix}.science.json", title=title, items=items)
