"""Render a standalone, vertically read audit with denominators and uncertainty."""

import sys
from csv import DictReader
from html import escape
from pathlib import Path


def read(root, name):
    with (root / f"{name}.csv").open() as f:
        return list(DictReader(f))


def fmt(value):
    return f"{100 * float(value):.2f}" if value else "—"


def bar(value, nominal=False):
    if not value:
        return "无区间"
    ref = "<i></i>" if nominal else ""
    return (
        f'<div class="plot"><div class="track"><b style="width:{float(value) * 100:.3f}%"></b>'
        f"{ref}</div><span>{fmt(value)}%</span></div>"
    )


def check(row):
    return (
        '<td class="warn">' + fmt(row["se_coverage"]) + "</td>"
        if float(row["se_coverage"] or 0) > 0.005
        else "<td>" + fmt(row["se_coverage"]) + "</td>"
    )


def render(root):
    estimates = read(root, "estimates")
    checks = read(root, "acquisition")
    preds = read(root, "prediction")
    labels = dict(
        complete="无缺失",
        random="完全随机缺失",
        observed="依赖已知分层",
        unseen="依赖未见结果",
        absent="整层无记录",
        weak="代理与测量受干扰",
        dependent="群体集中、相关且效应不同",
        null="辅助信息无效",
        network="实际对应网络，社会结果模拟",
    )
    arms = dict(
        full="完全可见参照",
        observed="仅已有记录",
        weighted="分层加权",
        fixed="固定供体",
        ranked="训练内筛选",
    )
    methods = dict(single="单项保证收益", joint="两步联合选择", sparse="稀疏组", random="随机")
    template = Path(__file__).with_name("report.html").read_text(encoding="utf-8")
    blocks = dict(
        zip(
            ("header", "forecasts", "checks", "links"),
            template.split("<!-- table -->"),
            strict=True,
        )
    )
    page = [blocks["header"]]
    for case, label in labels.items():
        rows = [r for r in estimates if r["scenario"] == case]
        page.append(
            f"<details open><summary>{label}　{int(rows[0]['n']):,} 次</summary><table><thead><tr>"
            "<th>方案</th><th>可估</th><th>可报区间</th><th>覆盖率</th><th>模拟标准误</th><th>偏差</th><th>均方根误差</th><th>平均宽度</th></tr></thead>"
        )
        for r in rows:
            page.append(
                f"<tr><td>{arms[r['arm']]}</td><td>{r['point']}</td><td>{r['intervals']}</td>"
                f"<td>{bar(r['coverage'], True)}</td>{check(r)}<td>{fmt(r['bias'])}</td>"
                f"<td>{fmt(r['rmse'])}</td><td>{fmt(r['width'])}</td></tr>"
            )
        page.append("</table></details>")
    page.append(blocks["forecasts"])
    axes = dict(language="语言", family="语系", area="地区")
    for r in preds:
        if r["arm"] != "ranked":
            continue
        f = next(
            x
            for x in preds
            if x["scenario"] == r["scenario"] and x["axis"] == r["axis"] and x["arm"] == "fixed"
        )
        scores = [
            f"{float(v):.5f}" if v else "—"
            for v in (f["brier"], r["brier"], r["change"], r["se_change"])
        ]
        page.append(
            f"<tr><td>{labels[r['scenario']]}</td><td>{axes[r['axis']]}</td><td>{r['pairs']}/{r['n']}</td>"
            + "".join(f"<td>{v}</td>" for v in scores)
            + f"<td>{fmt(r['support'])}%</td></tr>"
        )
    page.append(blocks["checks"])
    for cond, title in [("additive", "各记录的影响可相加"), ("joint", "记录共同决定对照结果")]:
        page.append(
            f"<h3>{title}</h3><table><thead><tr><th>规则</th><th>第 1 次后</th>"
            "<th>第 2 次后</th><th>第 3 次后</th>"
            "<th>能判方向</th><th>错误定向数</th></tr></thead>"
        )
        for arm, method in methods.items():
            seq = [r for r in checks if r["scenario"] == cond and r["strategy"] == arm]
            page.append(
                f"<tr><td>{escape(method)}</td>"
                + "".join(f"<td>{bar(r['shrink'])}</td>" for r in seq)
                + f"<td>{fmt(seq[-1]['resolved'])}%</td><td>{seq[-1]['wrong']}</td></tr>"
            )
        page.append("</table>")
    page.append(blocks["links"])
    (root / "report.html").write_text("".join(page), encoding="utf-8")


if __name__ == "__main__":
    render(Path(sys.argv[1]))
