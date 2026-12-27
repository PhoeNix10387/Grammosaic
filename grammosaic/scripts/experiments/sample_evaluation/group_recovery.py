"""Recover a society share after withholding entire language families in public EA data."""

import argparse
import hashlib
import json
from collections import defaultdict
from pathlib import Path
from statistics import mean

from research_methods.completion import Population
from research_methods.completion_analysis import analyze, attainable
from research_methods.completion_groups import event_frontier, group_scenarios, validate_groups
from research_methods.method_references import method_references
from research_methods.results import save_results

from grammosaic.research.completion_views import write_completions

from .snapshot import frame, prepared, raw
from .social_background import _bibliography

REFERENCES = [
    dict(
        citation="Murdock et al. (2025). D-PLACE Ethnographic Atlas v3.2.1.",
        url="https://doi.org/10.5281/zenodo.17602181",
        supports="EA011-1 包括妻迁入夫方群体或丈夫的舅父家。2、3、9 为其他实质编码。",
    ),
    dict(
        citation="Skirgård et al. (2023). Grambank v1.0.3.",
        url="https://doi.org/10.5281/zenodo.7844558",
        supports="配对语言的语系标识和大区。",
    ),
    *method_references("blocked-validation"),
]
EVENT = "EA011-1"
OPTIONS = dict(event=1, seed=1414, imputations=200)


def _save(path, data):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, ensure_ascii=False, allow_nan=False)


def _records(root):
    records = {}
    for row in raw(root, "dplace", "data"):
        if row["Var_ID"] == "EA011":
            assert row["Soc_ID"] not in records
            records[row["Soc_ID"]] = row
    return records


def _sources(root):
    paths = [root / "associations/language-society/prepared/data.sqlite"]
    for db, names in [
        ("grambank", ["languages"]),
        ("dplace", ["societies", "data", "variables", "codes", "contributions"]),
    ]:
        (source,) = (root / "databases" / db / "original").glob("snapshot-*/upstream/cldf")
        paths.extend(source / f"{name}.csv" for name in names)
    result = {}
    for path in paths:
        with path.open("rb") as stream:
            result[str(path.relative_to(root))] = hashlib.file_digest(stream, "sha256").hexdigest()
    return result


def _split(rows, known):
    """Select on structure and availability alone. Never replace a sampled gap."""
    families, areas = defaultdict(list), defaultdict(list)
    for k, r in rows.items():
        if not r["language"]:
            r["reason"] = "未配对"
        elif not r["family"]:
            r["reason"] = "无语系标识"
        else:
            families[r["family"]].append(k)

    def assign(keys, reason):
        for k in keys:
            rows[k]["reason"] = reason

    for family, keys in families.items():
        labels = {rows[k]["area"] for k in keys}
        if len(keys) < 2:
            assign(keys, "语系仅一项")
        elif len(labels) != 1 or not all(labels):
            assign(keys, "大区不唯一或未知")
        else:
            areas[labels.pop()].append(family)

    def ordered(keys, salt):
        return sorted(keys, key=lambda k: hashlib.sha256((salt + k).encode()).digest())

    selected, test = {}, set()
    for group in areas.values():
        eligible = []
        for family in group:
            if len(group) < 8:
                assign(families[family], "大区语系少于八个")
                continue
            keys = ordered(families[family], "14/")
            assign(keys[2:], "同系固定抽两项以外")
            pair = keys[:2]
            if not known.issuperset(pair):
                assign(pair, "入选对含真实缺口")
            elif not all(rows[k]["works"] for k in pair):
                assign(pair, "入选对含无文献键记录")
            else:
                eligible.append(family)
                selected[family] = pair
        test.update(ordered(eligible, "hold/")[: max(1, len(eligible) // 3)])
    works = {w for f in test for k in selected[f] for w in rows[k]["works"]}
    for family, pair in selected.items():
        if family in test:
            assign(pair, "整系遮盖")
        elif any(works.intersection(rows[k]["works"]) for k in pair):
            assign(pair, "与遮盖系共享文献")
        else:
            assign(pair, "训练")


def freeze(root):
    """Pass the estimator only the roster, linkage fields and visible binary outcomes."""
    links = {r["s"]: r["l"] for r in frame(root)}
    languages = {r["ID"]: r for r in raw(root, "grambank", "languages")}
    records = _records(root)
    codes = prepared(root, "dplace", "EA011", "society_id")
    assert codes == {
        k: (r["ID"], None if r["Code_ID"] == "EA011-NA" else r["Code_ID"])
        for k, r in records.items()
    }
    assert {v for _, v in codes.values()} == {EVENT, "EA011-2", "EA011-3", "EA011-9", None}
    rows = {}
    for r in raw(root, "dplace", "societies"):
        if r["Contribution_ID"] != "dplace-dataset-ea":
            continue
        k = r["ID"]
        language = languages.get(links.get(k), {})
        source = records.get(k, {})
        rows[k] = dict(
            unit_id=k,
            label=r["Name"],
            record=source.get("ID"),
            language=language.get("ID"),
            family=language.get("Family_level_ID"),
            family_name=language.get("Family_name"),
            area=language.get("Macroarea"),
            works=sorted(_bibliography(source.get("Source", ""))),
        )
    assert len(rows) == 1291 and len(links) == 802 and links.keys() <= rows.keys()
    _split(rows, {k for k, (_, v) in codes.items() if v is not None})
    for k, r in rows.items():
        status = {"训练": "observed", "整系遮盖": "missing"}.get(r["reason"], "excluded")
        r.update(status=status, target=int(codes[k][1] == EVENT) if status == "observed" else None)
    return list(rows.values())


def estimate(visible, out):
    p = Population.from_rows(visible, kind="binary", levels=[0, 1])
    print("固定名单的界限与过半条件", event_frontier(p, event=1))
    base = analyze(
        p.complete_case(),
        estimand="固定配对名单中 EA011-1 的社会比例（整系遮盖练习）",
        event=1,
        cluster="family",
    )
    bounds = attainable(base, assumptions="遮盖项可取任一实质类别，名单固定。")
    opts = dict(
        group="family",
        strata=["area"],
        correlation=0.5,
        rationale="假定同大区的语系可交换，同系两项可交换。系间可能有接触。",
        **OPTIONS,
    )
    model, joint, up = group_scenarios(p, sensitivity_log_odds=1, **opts)
    down = group_scenarios(p, sensitivity_log_odds=-1, **opts)[2]
    (individual,) = p.donors({"area": "categorical"}, donor_group="area", **OPTIONS)
    arms = {
        "按大区加权": p.weighted(by=["area"]),
        "逐社会供体": individual,
        "同规模整系供体": joint,
        "多层模型": model,
        "上调一单位": up,
        "按语系加权": p.weighted(by=["family"]),
        "下调一单位": down,
    }
    fits = {"可见记录": base}
    for label, s in arms.items():
        fits[label] = analyze(s, estimand=base.estimand, event=1, cluster="family")
    for label, fit in fits.items():
        print(label, fit.summary["estimate"], fit.summary["interval"] or fit.summary["status"])
    checks = validate_groups(p, purge_links=["works"], sensitivity_log_odds=1, **opts)
    detail = "每系两项。缺口均为人工遮盖。抽样区间假定各系独立，固定名单的可能范围另列。"
    entries = {}
    lower = {"下调一单位": fits.pop("下调一单位")}
    for prefix, title, analyses, evidence in [
        (
            "ea",
            "婚后居住的整系遮盖与逐系检验",
            fits,
            dict(group_validation=checks, bounds={"不假定缺组分布": bounds}),
        ),
        ("lower", "缺组事件对数优势减一", lower, {}),
    ]:
        report = write_completions(
            analyses,
            prefix=prefix,
            title=title,
            unit="比例",
            threshold=0.5,
            directory=out,
            notes=dict.fromkeys(analyses, detail),
            references=REFERENCES,
            **evidence,
        )
        entries.update({item.key: item for item in report.items})
    return p, {k: (s, entries[k]) for k, s in arms.items() if s.method != "weighted"}


def score(root, p, predictions, out):
    """Reopen the original EA codes only after all estimates have been written."""
    records = _records(root)
    audit = []
    for r in p.rows:
        original = records.get(r["unit_id"], {})
        assert original.get("ID") == r["record"]
        code = original.get("Code_ID")
        truth = None if code in (None, "EA011-NA") else int(code == EVENT)
        audit.append(dict(r, code=code, truth=truth))
    _save(out / "audit.json", dict(rows=audit))
    y = {r["unit_id"]: r["truth"] for r in audit if r["unit_id"] in p.values}
    assert None not in y.values() and all(y[k] == p.values[k] for k in p.observed)
    groups = defaultdict(list)
    for k in p.missing:
        groups[p.row(k)["family"]].append(k)
    assert len(groups) == 12 and all(len(keys) == 2 for keys in groups.values())
    print(
        "揭开后",
        sum(y.values()),
        "/",
        len(y),
        "其中遮盖",
        sum(y[k] for k in p.missing),
        "/",
        len(p.missing),
    )
    scores, items = [], []
    labels = dict(
        groups="遮盖语系数",
        n="遮盖社会数",
        events="遮盖中事件数",
        truth="遮盖组实测比例",
        predicted="遮盖组平均预测比例",
        mae="按系平均的比例绝对误差",
        brier="按社会平均的 Brier 分数",
        all_events="揭开后名单事件数",
        all_n="名单社会数",
        full="揭开后名单实测比例",
    )
    for key, (arm, item) in predictions.items():
        assert not arm.unsupported and len(arm.repetitions) == OPTIONS["imputations"]
        probs = {k: mean(d.values[k] for d in arm.repetitions) for k in p.missing}
        errors = [abs(mean(probs[k] - y[k] for k in pair)) for pair in groups.values()]
        path = dict(file="scores.json", pointer=f"/{len(scores)}")
        scores.append(
            dict(
                method=key,
                groups=len(groups),
                n=len(probs),
                events=sum(y[k] for k in probs),
                truth=mean(y[k] for k in probs),
                predicted=mean(probs.values()),
                mae=mean(errors),
                brier=mean((prob - y[k]) ** 2 for k, prob in probs.items()),
                all_events=sum(y.values()),
                all_n=len(y),
                full=mean(y.values()),
                probabilities=probs,
            )
        )
        items.append(
            dict(
                key=key,
                label=key,
                kind="holdout",
                method=key,
                source=path,
                fields={k: k for k in labels},
                labels=labels,
                target="EA011-1 整系遮盖的恢复误差",
                scope="只对人工遮盖的社会评分。该题参与过开发，真实缺值没有用于评分。",
                references=[*item.references, *method_references("probability-score")],
                relations=[
                    dict(role="frame", note="揭开后的原码和来源", source=dict(file="audit.json")),
                    *(r for r in item.relations if r.role == "imputations"),
                ],
            )
        )
        print(key, "MAE", scores[-1]["mae"], "Brier", scores[-1]["brier"])
    _save(out / "scores.json", scores)
    save_results(out / "external.science.json", title="婚后居住的外层遮盖核查", items=items)


def run(root, output):
    out = output / "outputs"
    out.mkdir(parents=True, exist_ok=False)
    visible = output / "visible.json"
    sources = _sources(root)
    _save(output / "sources.json", sources)
    _save(visible, freeze(root))
    p, predictions = estimate(json.loads(visible.read_text(encoding="utf-8")), out)
    if sources != _sources(root):
        raise ValueError("Public inputs changed before scoring")
    score(root, p, predictions, out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="Prepared research-data root and CLDF snapshots")
    parser.add_argument("output", type=Path, help="Fresh isolated experiment directory")
    args = parser.parse_args()
    run(args.root, args.output)
