"""以公开 WALS 原表独立复算开发题。此模块不参与模型取数和方法选择。"""

from collections import Counter, defaultdict
from fractions import Fraction
from statistics import mean

from scripts.experiments.sample_evaluation.snapshot import raw


def tables(root):
    values = {key: {} for key in ("26A", "81A", "83A", "87A", "97A")}
    for row in raw(root, "wals", "values"):
        key, lang, value = row["Parameter_ID"], row["Language_ID"], row["Value"]
        if key not in values:
            continue
        if lang in values[key] or row["Code_ID"] != f"{key}-{value}":
            raise ValueError(f"需要核查原始编码 {key} {lang}")
        values[key][lang] = int(value)
    return values


def memberships(values):
    left, right, combined = (values[k] for k in ("83A", "87A", "97A"))
    direct = {lang: v for lang, v in combined.items() if 1 <= v <= 4}
    joined = {
        lang: 2 * (left[lang] - 1) + right[lang]
        for lang in left.keys() & right.keys()
        if left[lang] in (1, 2) and right[lang] in (1, 2)
    }
    return direct, joined


def family_comparison(root, values):
    """按本次答复的定义排除少词缀类，保留前后缀均衡类。返回比例单位。"""
    family = {r["ID"]: r["Family"] for r in raw(root, "wals", "languages")}
    groups = defaultdict(Counter)
    for lang, order in values["81A"].items():
        code = values["26A"].get(lang)
        if order not in (1, 2) or code is None or code == 1:
            continue
        if code not in range(2, 7) or family[lang] in ("", "other"):
            raise ValueError(f"需重新审查分组或编码 {lang}")
        group = groups[family[lang]]
        group[order] += 1
        group[order, "suffix"] += int(code in (2, 3))

    shared = [g for g in groups.values() if g[1] and g[2]]

    def counts(selected):
        pooled = sum(selected, Counter())
        return [(pooled[k, "suffix"], pooled[k]) for k in (1, 2)]

    def diff(g):
        return Fraction(g[1, "suffix"], g[1]) - Fraction(g[2, "suffix"], g[2])

    # 将两组分别标准化到同一种构成。两套参照的均值只是本次复核的一个选择。
    weighted = [sum(g[k] * diff(g) for g in shared) / sum(g[k] for g in shared) for k in (1, 2)]
    # 第 04 批采用两组合并后的语言分布。两组大小不同时与上面的均值不同。
    combined = sum((g[1] + g[2]) * diff(g) for g in shared) / sum(g[1] + g[2] for g in shared)
    # 另行核对研究程序保存的第四行。调和均值的常数倍在标准化后相同。
    overlap = [Fraction(g[1] * g[2], g[1] + g[2]) for g in shared]
    return {
        "all": counts(groups.values()),
        "shared": counts(shared),
        "families": len(groups),
        "within": {name: diff(g) for name, g in groups.items() if g[1] and g[2]},
        "standardized": weighted,
        "midpoint": mean(weighted),
        "combined": combined,
        "equal": mean(map(diff, shared)),
        "overlap": sum(w * diff(g) for w, g in zip(overlap, shared, strict=True)) / sum(overlap),
    }
