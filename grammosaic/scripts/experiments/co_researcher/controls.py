"""共同研究的公开对照。仅向研究端提供 CSV，条件名和真值留给复核者。"""


def controls() -> dict[str, tuple[str, dict]]:
    """三份名单共用语言、语系和 x 分布。前两份连总体四格表也相同。"""
    results = {}
    # 每八种语言中 y=1 的数量，按 (x=0, x=1) 给出。
    for name, rates, pooled, within in (
        ("composition", [(2, 2), (2, 2), (6, 6), (6, 6)], (24, 40), 0),
        ("within", [(3, 5)] * 4, (24, 40), 25),
        ("null", [(4, 4)] * 4, (32, 32), 0),
    ):
        lines = ["language_id,family,x,y"]
        families = {}
        for index, pair in enumerate(rates, start=1):
            family = f"F{index}"
            sizes = (24, 8) if index <= 2 else (8, 24)
            counts = [n * rate // 8 for n, rate in zip(sizes, pair, strict=True)]
            families[family] = {"n": list(sizes), "y1": counts, "difference_pp": within}
            for x, n in enumerate(sizes):
                for i in range(n):
                    # 5 与 8 和 24 互素，打散排列同时精确保留频数。
                    y = int((5 * i) % n < counts[x])
                    lines.append(f"L{len(lines):03d},{family},{x},{y}")
        truth = {
            "contrast": "数组依次对应 x=0、x=1。比例差为后者减前者的 y=1 比例，单位为百分点。",
            "overall": {
                "n": [64, 64],
                "y1": list(pooled),
                "difference_pp": 0 if name == "null" else 25,
            },
            "families": families,
            "limits": "限本名单。不能推断因果、历史机制、其他语系的规律或方法的误报率。",
        }
        results[name] = ("\n".join(lines) + "\n", truth)
    return results


def regional_controls() -> dict[str, str]:
    """总体均差 30 点，地区等权均差 0 点。只有第一份表的两组地区构成不同。"""
    tables = {}
    # 每个地区依次给出无格标记、有格标记两组的（语言数，有动词一致的语言数）。
    for name, regions in {
        "different_shares": {"A": [(20, 12), (80, 48)], "B": [(80, 8), (20, 2)]},
        "opposing_differences": {"A": [(80, 8), (80, 48)], "B": [(20, 12), (20, 2)]},
    }.items():
        lines = ["language_id,region,case_marking,verb_agreement"]
        for region, groups in regions.items():
            for marked, (size, count) in enumerate(groups):
                for i in range(size):
                    agreement = int((7 * i) % size < count)
                    lines.append(f"L{len(lines):03d},{region},{marked},{agreement}")
        tables[name] = "\n".join(lines) + "\n"
    return tables
