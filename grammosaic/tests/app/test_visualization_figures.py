# ruff: noqa: F811
"""Report figures read saved scientific objects without recomputation or resampling."""

import base64
import hashlib
import json
from xml.etree import ElementTree as ET

import pytest

from grammosaic.app.code_reports import collect_artifacts, render_saved_artifact
from grammosaic.app.report_narrative import ReportDraft
from grammosaic.errors import InvalidInputError
from grammosaic.research.visual_style import AVAILABILITY, category_color, sequential_color
from grammosaic.research.visualization_figures import render_visualization_svg
from tests.fixtures.data.exploration import exploration as exploration  # noqa: F401
from tests.fixtures.data.preparation import sources as sources  # noqa: F401
from tests.fixtures.visualization_figures import value  # noqa: F401

SVG = "{http://www.w3.org/2000/svg}"




def parsed(value, reading, keys=None):
    svg = render_visualization_svg(value, reading, keys)
    return ET.fromstring(svg), svg


def labels(root):
    return [element.text or "" for element in root.iter(SVG + "text")]


@pytest.mark.parametrize("reading", ["map", "phylogeny", "linked", "sample", "missing"])
def test_all_readings_are_valid_svg_and_leave_saved_population_intact(value, reading):
    original = value.model_dump_json()
    key = value.data.observations[0].object_key
    whole, _ = parsed(value, reading)
    selected, _ = parsed(value, reading, [key])
    assert whole.tag == selected.tag == SVG + "svg"
    assert "Original coverage <&>" in labels(whole)
    assert value.model_dump_json() == original
    if reading in {"sample", "missing"}:
        # Selection is a locator: bars keep their saved denominators and totals.
        assert labels(selected)[:-1] == labels(whole)
        assert [
            tuple(e.get(k) for k in ("x", "y", "width", "height"))
            for e in whole.iter(SVG + "rect")
            if e.get("data-role") != "plot-background"
        ] == [
            tuple(e.get(k) for k in ("x", "y", "width", "height"))
            for e in selected.iter(SVG + "rect")
            if e.get("data-role") != "plot-background"
        ]


def test_unknown_selected_objects_are_rejected(value):
    with pytest.raises(InvalidInputError, match="不属于"):
        render_visualization_svg(value, "map", ["invented-language"])


def test_map_uses_society_positions_and_does_not_fill_missing_locations(value):
    root, _ = parsed(value, "map")
    sites = value.data.descriptive.sample_sites
    located = [s for s in sites if s.longitude is not None and s.latitude is not None]
    groups = [g for g in root.iter(SVG + "g") if g.find(SVG + "title") is not None]
    assert len(groups) == len(located)
    assert len(located) < len(sites)
    for site, group in zip(located, groups, strict=True):
        circle = group.find(SVG + "circle")
        assert float(circle.attrib["cx"]) == pytest.approx(48 + (site.longitude + 180) / 360 * 824)
        assert float(circle.attrib["cy"]) == pytest.approx(
            91 + (90 - site.latitude) / 180 * 390, abs=0.001
        )
        assert str(site.weight) in group.find(SVG + "title").text
    # Society one has its own (21,11), distinct from its language's (20,10).
    society = next(site for site in located if site.name == "Society one")
    assert (society.longitude, society.latitude) == (21, 11)
    assert any("未画在地图上" in text for text in labels(root))
    chosen = society.object_keys[0]
    selected, _ = parsed(value, "map", [chosen])
    assert len(list(selected.iter(SVG + "g"))) == len(groups)
    assert [g.get("opacity") for g in map_points(selected)] == [
        g.get("opacity") for g in map_points(root)
    ]


def test_phylogeny_keeps_independent_saved_roots_and_no_numerical_branch_lengths(value):
    topology = value.data.topology
    root, _ = parsed(value, "phylogeny")
    text = labels(root)
    names = {node.id: node.name or node.glottocode for node in topology.nodes}
    assert len(topology.display_root_ids) >= 2
    for identity in topology.display_root_ids:
        assert any(label.startswith(names[identity] + " · ") for label in text)
    # Every mini-tree is contained in its own independent root card, without a
    # synthetic global root or a connector between cards.
    cards = [g for g in root.iter(SVG + "g") if g.get("data-forest-root")]
    assert {g.get("data-forest-root") for g in cards} == set(topology.display_root_ids)
    assert not root.findall(SVG + "path")
    assert "Outside population" not in " ".join(text)
    expanded, _ = parsed(value, "phylogeny", list({r.object_key for r in value.data.observations}))
    assert list(expanded.iter(SVG + "path"))
    assert any("不是数值 BM 树" in label for label in labels(expanded))


def test_unmatched_sources_do_not_invent_a_common_sample(value):
    summary = value.data.descriptive
    root, _ = parsed(value, "sample")
    assert (summary.language_count, summary.society_count, summary.contribution_count) == (0, 0, 0)
    assert "共同样本：0 种语言 · 0 个社会 · 0 条贡献" in labels(root)


def test_sample_uses_language_weights_instead_of_society_counts(value, exploration, monkeypatch):
    from grammosaic.data.exploration.descriptive import describe

    original = value.data.observations
    language = next(row.object_key for row in original if row.object_id == "l1")
    societies = {row.object_key for row in original if row.object_id in {"s1", "s2"}}
    assets, _ = exploration
    population, matching = assets.matching_profile("grambank", "sample")
    monkeypatch.setattr(
        assets,
        "matching_profile",
        lambda *_: (
            population,
            matching.model_copy(
                update={
                    "id": "synthetic-two-society-display",
                    "societies": tuple(
                        m.model_copy(update={"language_object_key": language, "state": "matched"})
                        if m.society_object_key in societies
                        else m
                        for m in matching.societies
                    ),
                }
            ),
        ),
    )
    observations = [
        row.model_copy(update={"unit_usable": True, "status": "usable", "value": 30.0})
        if row.variable_id == "dplace:X1" and row.object_id == "s2"
        else row
        for row in original
    ]
    summary = describe(value.data.variables, observations, value.data.query, assets)
    weighted = value.model_copy(
        update={
            "data": value.data.model_copy(
                update={"observations": observations, "descriptive": summary}
            )
        }
    )
    assert (summary.language_count, summary.society_count, summary.contribution_count) == (1, 2, 2)
    assert summary.total_weight == 1
    assert [site.weight for site in summary.sample_sites if site.common_usable] == [0.5, 0.5]
    root, _ = parsed(weighted, "sample")
    assert "共同样本：1 种语言 · 2 个社会 · 2 条贡献" in labels(root)
    assert summary.family_composition[0].units == summary.family_composition[0].weight == 1
    assert any("语言等权总贡献：1；" in label for label in labels(root))
    assert "Family · 按语言计数" in labels(root)
    assert "Area · 按社会计数" in labels(root)
    map_root, _ = parsed(weighted, "map")
    titles = [title.text for title in map_root.iter(SVG + "title")]
    assert any("权重=0.5" in title for title in titles)


def test_report_freezes_domain_svg_and_original_object_without_later_reads(value, monkeypatch):
    import grammosaic.research.visualizations as views

    calls = []

    def read(service, owner, research_id, identity):
        calls.append(identity)
        assert (owner, research_id, identity) == ("owner", value.research_id, value.id)
        return value

    monkeypatch.setattr(views, "read", read)
    claim = dict(text="Saved observation", basis="program_fact", evidence_refs=[], qualification="")
    draft = ReportDraft.model_validate(
        dict(
            title="Report",
            answer=claim,
            findings=[
                dict(
                    title="Coverage",
                    claim=claim,
                    visualizations=[
                        dict(
                            visualization_id=value.id,
                            reading="map",
                            object_keys=[value.data.observations[0].object_key],
                            caption="Original saved coverage",
                        )
                    ],
                )
            ],
        )
    )
    saved = collect_artifacts(object(), "owner", value.research_id, draft)
    assert calls == [value.id]
    metadata = saved[0]["visualization"]
    assert metadata["id"] == value.id
    assert metadata["material_ids"] == value.material_ids
    assert metadata["read_assets_id"] == value.data.read_assets_id
    assert "data" not in metadata
    assert "materials" not in metadata
    assert saved[0]["visualization_reference"] == dict(
        kind="visualization",
        visualization_id=value.id,
        reading="map",
        object_keys=[value.data.observations[0].object_key],
        url=f"/api/researches/{value.research_id}/visualizations/{value.id}",
    )
    assert (
        saved[0]["sha256"]
        == hashlib.sha256(base64.b64decode(saved[0]["content_base64"])).hexdigest()
    )
    assert ET.fromstring(base64.b64decode(saved[0]["content_base64"])).tag == SVG + "svg"

    def unavailable(*args, **kwargs):
        raise AssertionError("Export must not reread mutable research")

    monkeypatch.setattr(views, "read", unavailable)
    html = render_saved_artifact(saved[0], "Original saved coverage")
    assert "data:image/svg+xml;base64," in html
    assert "iframe" not in html


def test_report_domain_readings_reuse_one_source_without_repeating_population(value, monkeypatch):
    import grammosaic.research.visualization_figures as figures
    import grammosaic.research.visualizations as views

    reads, renderings = [], []

    def read(service, owner, research_id, identity):
        reads.append(identity)
        assert identity == value.id
        return value

    def render(original, reading, keys):
        assert original is value
        renderings.append((reading, keys))
        return f'<svg xmlns="http://www.w3.org/2000/svg"><title>{reading}</title></svg>'

    monkeypatch.setattr(views, "read", read)
    monkeypatch.setattr(figures, "render_visualization_svg", render)
    claim = dict(
        text="Saved observations", basis="program_fact", evidence_refs=[], qualification=""
    )
    selection = [value.data.observations[0].object_key]
    draft = ReportDraft.model_validate(
        dict(
            title="Several readings",
            answer=claim,
            findings=[
                dict(
                    title="First",
                    claim=claim,
                    visualizations=[
                        dict(visualization_id=value.id, reading=reading, object_keys=selection)
                        for reading in ("map", "sample", "missing")
                    ],
                ),
                dict(
                    title="Repeat map",
                    claim=claim,
                    visualizations=[
                        dict(
                            visualization_id=value.id,
                            reading="map",
                            object_keys=selection,
                            caption="New caption",
                        )
                    ],
                ),
            ],
        )
    )
    value = value.model_copy(update={"initial_object_keys": [value.data.observations[-1].object_key]})
    original = value.model_dump_json()
    saved = collect_artifacts(object(), "owner", value.research_id, draft)
    assert reads == [value.id]
    assert renderings == [(reading, selection) for reading in ("map", "sample", "missing")]
    assert len(saved) == 3
    for item in saved:
        assert set(item["visualization"]) == {
            "id",
            "research_id",
            "created_at",
            "title",
            "material_ids",
            "view",
            "color_variable_id",
            "replaces",
            "read_assets_id",
        }
        # This remains small regardless of the original population or topology.
        assert (
            len(json.dumps({key: val for key, val in item.items() if key != "content_base64"}))
            < 2000
        )
    assert value.model_dump_json() == original
    collect_artifacts(object(), "owner", value.research_id, draft)
    assert reads == [value.id, value.id]  # A new report gets a fresh owned read.


def test_report_domain_cache_keeps_distinct_view_identities_and_actual_default_reading(
    value, monkeypatch
):
    import grammosaic.research.visualization_figures as figures
    import grammosaic.research.visualizations as views

    other = value.model_copy(
        update={"id": "another-view", "title": "Another view", "view": "missing"}
    )
    originals = {value.id: value, other.id: other}
    calls = []

    def read(service, owner, research_id, identity):
        calls.append(identity)
        return originals[identity]

    monkeypatch.setattr(views, "read", read)
    monkeypatch.setattr(
        figures,
        "render_visualization_svg",
        lambda *args: '<svg xmlns="http://www.w3.org/2000/svg"/>',
    )
    claim = dict(text="Original views", basis="program_fact", evidence_refs=[], qualification="")
    draft = ReportDraft.model_validate(
        dict(
            title="Two views",
            answer=claim,
            findings=[
                dict(
                    title="Originals",
                    claim=claim,
                    visualizations=[dict(visualization_id=identity) for identity in originals],
                )
            ],
        )
    )
    saved = collect_artifacts(object(), "owner", value.research_id, draft)
    assert calls == [value.id, other.id]
    assert [item["visualization"]["id"] for item in saved] == list(originals)
    assert [item["visualization_reference"]["reading"] for item in saved] == ["linked", "missing"]


def map_points(root):
    return [g for g in root.iter(SVG + "g") if g.get("data-map-point")]


def test_map_reuses_local_cartography_and_clips_antimeridian(value):
    from grammosaic.research.visualization_figures import _basemap

    root, _ = parsed(value, "map")
    layers = [p for p in root.iter(SVG + "path") if p.get("data-basemap")]
    assert {p.get("data-basemap") for p in layers} == {"land", "lakes"}
    assert all(len(p.get("d")) > 1000 for p in layers)
    assert all(
        -180 <= lon <= 180 for rings in _basemap().values() for ring in rings for lon, _ in ring
    )
    assert not list(root.iter(SVG + "image"))  # Standalone, without remote tiles.


def test_measurement_map_uses_original_society_positions_and_continuous_scale(value):
    material = next(m for m in value.materials if m.measurement.id == "dplace:X1")
    colored = value.model_copy(update={"color_variable_id": material.id})
    root, _ = parsed(colored, "map")
    rows = [r for r in value.data.observations if r.variable_id == "dplace:X1"]
    located = [r for r in rows if r.longitude is not None and r.latitude is not None]
    assert len(map_points(root)) == len(located)
    for row, point in zip(located, map_points(root), strict=True):
        circle = point.find(SVG + "circle")
        assert float(circle.get("cx")) == pytest.approx(48 + (row.longitude + 180) / 360 * 824)
        assert f"原值={row.value}" in point.find(SVG + "title").text
        if row.unit_usable:
            assert circle.get("stroke") == sequential_color(row.value, 12.5, 12.5)
        assert not list(point.iter(SVG + "path"))  # Raw points have no contribution sectors.
    assert any("原值 12.5 — 12.5" in label for label in labels(root))
    assert not any("绿：共同可用" in label for label in labels(root))


def test_measurement_map_keeps_category_labels_and_unavailable_points(value):
    material = next(m for m in value.materials if m.measurement.id == "grambank:Y1")
    original = next(r for r in value.data.observations if r.variable_id == "grambank:Y1")
    observations = [
        *value.data.observations,
        original.model_copy(
            update={
                "object_key": "unusable-with-position",
                "unit_usable": False,
                "status": "no_observation",
                "value": None,
            }
        ),
        original.model_copy(
            update={
                "object_key": "unresolved-with-position",
                "unit_usable": None,
                "value": None,
            }
        ),
    ]
    colored = value.model_copy(
        update={
            "color_variable_id": material.id,
            "data": value.data.model_copy(update={"observations": observations}),
        }
    )
    root, _ = parsed(colored, "map")
    assert any("Absent [" in label for label in labels(root))
    strokes = [p.find(SVG + "circle").get("stroke") for p in map_points(root)]
    assert {
        category_color("Y1-0", material.measurement.id),
        AVAILABILITY["unavailableInk"],
        AVAILABILITY["unresolved"],
    } <= set(strokes)
    assert any(
        circle.get("fill") == AVAILABILITY["unavailable"]
        for point in map_points(root) for circle in point.findall(SVG + "circle")
    )
    land = root.find(f".//{SVG}path[@data-basemap='land']")
    assert land.get("fill") == "#ededed"
    assert root.find(SVG + "rect").get("fill") == "#ffffff"
    assert any("原值=Y1-0" in p.find(SVG + "title").text for p in map_points(root))


def test_map_legend_and_original_points_keep_category_identity_after_filtering(value):
    material = next(m for m in value.materials if m.measurement.id == "grambank:Y1")
    variable_id = material.measurement.id
    summary = value.data.descriptive
    distribution = next(d for d in summary.variables if d.variable_id == variable_id)
    category = next(c for c in distribution.categories if c.code == "Y1-0")

    def read_map(categories):
        changed = distribution.model_copy(update={"categories": categories})
        data = value.data.model_copy(
            update={
                "descriptive": summary.model_copy(
                    update={
                        "variables": [
                            changed if d.variable_id == variable_id else d
                            for d in summary.variables
                        ]
                    }
                ),
            }
        )
        colored = value.model_copy(update={"color_variable_id": material.id, "data": data})
        root, _ = parsed(colored, "map")
        point = next(
            p for p in map_points(root) if f"原值={category.code}" in p.find(SVG + "title").text
        )
        legend = list(root)
        entry = next(c for c in categories if c.code == category.code)
        item = next(
            i for i, item in enumerate(legend) if item.text == f"{entry.label} [{entry.code}]"
        )
        return point.find(SVG + "circle").get("stroke"), legend[item - 1].get("fill")

    expected = category_color(category.code, variable_id)
    assert read_map(distribution.categories) == (expected, expected)
    assert read_map(list(reversed(distribution.categories))) == (expected, expected)
    assert read_map([category.model_copy(update={"label": "Renamed"})]) == (expected, expected)


def test_map_never_substitutes_positions_and_preserves_true_small_weights(value):
    sites = [
        site.model_copy(update={"latitude": None, "longitude": None})
        for site in value.data.descriptive.sample_sites
    ]
    sites[0] = sites[0].model_copy(
        update={"latitude": 11.0, "longitude": 21.0, "weight": 0.1, "common_usable": True}
    )
    modified = value.model_copy(
        update={
            "data": value.data.model_copy(
                update={
                    "descriptive": value.data.descriptive.model_copy(
                        update={"sample_sites": sites}
                    ),
                }
            )
        }
    )
    before = modified.model_dump_json()
    root, _ = parsed(modified, "map", sites[0].object_keys)
    assert len(map_points(root)) == 1
    assert "权重=0.1" in map_points(root)[0].find(SVG + "title").text
    assert any("1/5" in label for label in labels(root))
    assert modified.model_dump_json() == before
    assert f"有位置的候选项 1 / {len(sites)}" in " ".join(labels(root))


def test_unknown_map_material_is_not_silently_rendered_as_joint_availability(value):
    with pytest.raises(InvalidInputError, match="着色材料"):
        render_visualization_svg(value.model_copy(update={"color_variable_id": "unknown"}), "map")


def test_group_coverage_keeps_language_society_denominators_and_unresolved_states(value):
    from grammosaic.data.exploration.types import CoverageDimension

    def dimension(kind, unit, counts):
        usable, unavailable, unresolved = counts
        return CoverageDimension.model_validate(
            dict(
                dimension=kind,
                unit=unit,
                rows=[
                    dict(
                        key="example",
                        label="A sample group",
                        candidate_count=sum(counts),
                        common_count=usable,
                        candidate_site_indices=[0],
                        cells=[
                            dict(
                                variable_id=variable,
                                usable_count=usable,
                                unavailable_count=unavailable,
                                unresolved_count=unresolved,
                                usable_site_indices=[0],
                                unavailable_site_indices=[],
                                unresolved_site_indices=[],
                            )
                            for variable in [*value.data.descriptive.sample_variables, None]
                        ],
                    )
                ],
            )
        )

    summary = value.data.descriptive.model_copy(
        update={
            "grouped_coverage": [
                dimension("family", "language", (1, 1, 1)),
                dimension("area", "society", (2, 2, 1)),
            ]
        }
    )
    modified = value.model_copy(
        update={"data": value.data.model_copy(update={"descriptive": summary})}
    )
    root, _ = parsed(modified, "missing")
    assert "Family · 按语言计数" in labels(root)
    assert "Area · 按社会计数" in labels(root)
    cells = [g for g in root.iter(SVG + "g") if g.get("data-coverage-cell")]
    assert len(cells) == 2 * (len(summary.sample_variables) + 1)
    assert any(
        "可用 1；未可用 1；未确定 1；候选 3 语言" in g.find(SVG + "title").text for g in cells
    )
    assert any(
        "可用 2；未可用 2；未确定 1；候选 5 社会" in g.find(SVG + "title").text for g in cells
    )
    assert all(len(g.findall(SVG + "rect")) == 3 for g in cells)
    family_rects = cells[0].findall(SVG + "rect")
    assert len({r.get("width") for r in family_rects}) == 1
    sample, _ = parsed(modified, "sample")
    assert "1 / 3 · 33.3%" in labels(sample)
    assert "2 / 5 · 40.0%" in labels(sample)


def test_missing_group_coverage_is_unknown_instead_of_zero(value):
    summary = value.data.descriptive.model_copy(
        update={"grouped_coverage": [], "basis": "society_equal"}
    )
    modified = value.model_copy(
        update={"data": value.data.model_copy(update={"descriptive": summary})}
    )
    root, _ = parsed(modified, "sample")
    assert "原保存资料未提供组别覆盖；未以零值代替。" in labels(root)
    assert any(label.startswith("社会等权总贡献：") for label in labels(root))


def test_group_rollup_retains_counts_for_all_variables(value):
    from grammosaic.research.visualization_figures import _coverage_rows

    dimension = value.data.descriptive.grouped_coverage[0]
    template = dimension.rows[0]
    rows = []
    for index in range(17):
        cells = [
            cell.model_copy(
                update={
                    "usable_count": index,
                    "unavailable_count": 17 - index,
                    "unresolved_count": 0,
                }
            )
            for cell in template.cells
        ]
        rows.append(
            template.model_copy(
                update={
                    "key": str(index),
                    "label": f"Group {index:02}",
                    "candidate_count": 17,
                    "common_count": index,
                    "cells": cells,
                }
            )
        )
    display = _coverage_rows(dimension.model_copy(update={"rows": rows}))
    assert display[-1]["label"] == "其余 5 组（汇总）"
    assert sum(row["candidate_count"] for row in display) == 17 * 17
    assert sum(row["common_count"] for row in display) == sum(range(17))
    for variable in [*value.data.descriptive.sample_variables, None]:
        cells = [
            next(cell for cell in row["cells"] if cell["variable_id"] == variable)
            for row in display
        ]
        assert sum(cell["usable_count"] for cell in cells) == sum(range(17))
        assert sum(cell["unavailable_count"] for cell in cells) == sum(17 - i for i in range(17))


def test_zero_denominator_is_undefined_and_all_unlocated_objects_remain_in_sample(value):
    summary = value.data.descriptive
    dimension = summary.grouped_coverage[0]
    row = dimension.rows[0]
    cells = [
        cell.model_copy(update={"usable_count": 0, "unavailable_count": 0, "unresolved_count": 0})
        for cell in row.cells
    ]
    row = row.model_copy(
        update={
            "candidate_count": 0,
            "common_count": 0,
            "candidate_site_indices": [],
            "cells": cells,
        }
    )
    summary = summary.model_copy(
        update={
            "grouped_coverage": [dimension.model_copy(update={"rows": [row]})],
            "sample_sites": [
                site.model_copy(update={"latitude": None, "longitude": None})
                for site in summary.sample_sites
            ],
        }
    )
    modified = value.model_copy(
        update={"data": value.data.model_copy(update={"descriptive": summary})}
    )
    root, _ = parsed(modified, "missing")
    assert "0/0（不可计算）" in labels(root)
    map_root, _ = parsed(modified, "map")
    assert not map_points(map_root)
    assert any(
        label.startswith(f"有位置的候选项 0 / {len(summary.sample_sites)}")
        for label in labels(map_root)
    )
    assert summary.candidate_units == value.data.descriptive.candidate_units


def test_continuous_map_uses_saved_range_without_refitting_or_rescaling_by_selection(value):
    material = next(m for m in value.materials if m.measurement.id == "dplace:X1")
    distributions = value.data.descriptive.variables
    original = next(
        r for r in value.data.observations if r.variable_id == "dplace:X1" and r.unit_usable
    )
    second = original.model_copy(
        update={"object_key": "second-society", "longitude": 120.0, "latitude": 30.0, "value": 30.0}
    )
    distributions = [
        d.model_copy(update={"numeric": d.numeric.model_copy(update={"maximum": 30.0})})
        if d.variable_id == "dplace:X1"
        else d
        for d in distributions
    ]
    modified = value.model_copy(
        update={
            "color_variable_id": material.id,
            "data": value.data.model_copy(
                update={
                    "observations": [*value.data.observations, second],
                    "descriptive": value.data.descriptive.model_copy(
                        update={"variables": distributions}
                    ),
                }
            ),
        }
    )
    whole, _ = parsed(modified, "map")
    selected, _ = parsed(modified, "map", [second.object_key])

    def colors(root):
        return sorted(g.find(SVG + "circle").get("stroke") for g in map_points(root))

    assert colors(whole) == colors(selected)
    assert sequential_color(original.value, original.value, second.value) in colors(whole)
    assert sequential_color(second.value, original.value, second.value) in colors(whole)


def test_large_forest_is_bounded_without_losing_independent_root_totals(value):
    topology = value.data.topology
    node, language = topology.nodes[0], topology.languages[0]
    nodes = [
        node.model_copy(update={"id": f"root-{i:02}", "parent_id": None, "name": f"Family {i}"})
        for i in range(30)
    ]
    languages = [
        language.model_copy(update={"node_id": n.id, "object_key": f"language-{i}"})
        for i, n in enumerate(nodes)
    ]
    languages[-1] = languages[-1].model_copy(
        update={"object_key": value.data.observations[0].object_key}
    )
    modified = value.model_copy(
        update={
            "data": value.data.model_copy(
                update={
                    "topology": topology.model_copy(
                        update={
                            "nodes": nodes,
                            "edges": [],
                            "languages": languages,
                            "display_root_ids": [n.id for n in nodes],
                        }
                    ),
                }
            )
        }
    )
    root, _ = parsed(modified, "phylogeny", [value.data.observations[0].object_key])
    assert len([g for g in root.iter(SVG + "g") if g.get("data-forest-root")]) == 12
    assert "另 18 个独立根：18 种语言，含所选 1 种。" in labels(root)
    assert any("共 30 个独立根" in label for label in labels(root))
    assert float(root.get("viewBox").split()[-1]) < 900


def test_joint_map_uses_saved_language_denominators_and_availability_opacity(value):
    template = value.data.descriptive.sample_sites[0]
    sites = [
        template.model_copy(
            update=dict(
                name=name,
                language_key="language",
                society_key=name,
                object_keys=["language", name],
                latitude=10.0,
                longitude=20.0 + index,
                common_usable=usable,
                complete_societies=n,
                weight=weight,
            )
        )
        for index, (name, usable, n, weight) in enumerate(
            [
                ("complete", True, 2, 0.1),
                ("missing", False, 2, 0.0),
                ("unknown", None, None, None),
                ("capped", True, 10, 0.1),
            ]
        )
    ]
    modified = value.model_copy(
        update={
            "data": value.data.model_copy(
                update={
                    "descriptive": value.data.descriptive.model_copy(
                        update={
                            "sample_sites": sites,
                            "basis": "language_equal_paired",
                        }
                    ),
                }
            )
        }
    )
    modified = modified.model_copy(
        update={
            "data": modified.data.model_copy(
                update={
                    "observations": [
                        value.data.observations[0].model_copy(update={"object_key": key})
                        for key in ["language", "missing"]
                    ],
                }
            )
        }
    )
    root, _ = parsed(modified, "map", ["language", "missing"])
    points = {p.find(SVG + "title").text.split("；")[0]: p for p in map_points(root)}
    assert {name: p.get("opacity") for name, p in points.items()} == {
        "complete": "1",
        "missing": "0.22",
        "unknown": "0.65",
        "capped": "1",
    }
    assert not points["missing"].findall(SVG + "path")
    assert not points["unknown"].findall(SVG + "path")
    assert "?" in [e.text for e in points["unknown"].findall(SVG + "text")]
    assert "A4.5,4.5 0 0 1" in points["complete"].find(SVG + "path").get("d")
    assert points["complete"].find(SVG + "path").get("d") != points["capped"].find(
        SVG + "path"
    ).get("d")
    assert "权重=0.1；有效社会 n=2" in points["complete"].find(SVG + "title").text
    assert len(points["missing"].findall(SVG + "circle")) == 2  # sole selection halo
    assert all(
        len(points[name].findall(SVG + "circle")) == 1 for name in ["complete", "unknown", "capped"]
    )


def test_unpaired_joint_map_has_no_contribution_sectors(value):
    site = value.data.descriptive.sample_sites[0].model_copy(
        update={
            "latitude": 10.0,
            "longitude": 20.0,
            "common_usable": True,
            "complete_societies": 2,
            "weight": 0.5,
        }
    )
    modified = value.model_copy(
        update={
            "data": value.data.model_copy(
                update={
                    "descriptive": value.data.descriptive.model_copy(
                        update={
                            "sample_sites": [site],
                            "basis": "language_equal",
                        }
                    ),
                }
            )
        }
    )
    root, _ = parsed(modified, "map")
    assert not map_points(root)[0].findall(SVG + "path")
    assert any("不使用贡献扇形" in label for label in labels(root))


def test_map_preserves_two_material_columns_of_one_measurement(value):
    material = next(m for m in value.materials if m.measurement.id == "dplace:X1")
    first = material.model_copy(update={"id": "material:first", "name": "First reading"})
    second = material.model_copy(update={"id": "material:second", "name": "Second reading"})
    data = value.data.model_copy(deep=True)
    metadata = next(v for v in data.variables if v.variable_id == material.measurement.id)
    data.variables = [metadata.model_copy(update={"column_id": m.id}) for m in (first, second)]
    original = next(r for r in data.observations if r.variable_id == material.measurement.id)
    data.observations = [
        original.model_copy(update={"column_id": first.id, "value": 12.5}),
        original.model_copy(update={"column_id": second.id, "value": 99.0}),
    ]
    distribution = next(
        d for d in data.descriptive.variables if d.variable_id == material.measurement.id
    )
    data.descriptive.variables = [
        distribution.model_copy(update={"column_id": m.id}) for m in (first, second)
    ]
    snapshot = value.model_copy(
        update={
            "materials": [first, second],
            "material_ids": [first.id, second.id],
            "data": data,
        }
    )
    for selected, expected in ((first, 12.5), (second, 99.0)):
        root, _ = parsed(snapshot.model_copy(update={"color_variable_id": selected.id}), "map")
        points = map_points(root)
        assert len(points) == 1
        assert f"原值={expected}" in points[0].find(SVG + "title").text
        assert selected.name in labels(root)


def test_missing_coverage_keeps_material_columns_with_shared_measurement(value):
    from grammosaic.data.exploration.types import CoverageDimension

    material = next(m for m in value.materials if m.measurement.id == "dplace:X1")
    materials = [
        material.model_copy(update={"id": f"material:{i}", "name": f"Reading {i}"}) for i in (1, 2)
    ]
    snapshot = value.model_copy(deep=True)
    snapshot.materials = materials
    metadata = next(v for v in snapshot.data.variables if v.variable_id == material.measurement.id)
    snapshot.data.variables = [metadata.model_copy(update={"column_id": m.id}) for m in materials]
    summary = snapshot.data.descriptive
    summary.sample_variables = [material.measurement.id, material.measurement.id]
    summary.sample_column_ids = [m.id for m in materials]
    summary.grouped_coverage = [
        CoverageDimension.model_validate(
            dict(
                dimension="family",
                unit="language",
                rows=[
                    dict(
                        key="root",
                        label="Shared source",
                        candidate_count=1,
                        common_count=0,
                        candidate_site_indices=[0],
                        cells=[
                            dict(
                                column_id=column,
                                variable_id=material.measurement.id if column else None,
                                usable_count=usable,
                                unavailable_count=1 - usable,
                                unresolved_count=0,
                                usable_site_indices=[0] if usable else [],
                                unavailable_site_indices=[] if usable else [0],
                                unresolved_site_indices=[],
                            )
                            for column, usable in [
                                (materials[0].id, 1),
                                (materials[1].id, 0),
                                (None, 0),
                            ]
                        ],
                    )
                ],
            )
        )
    ]
    root, _ = parsed(snapshot, "missing")
    assert "Reading 1" in labels(root) and "Reading 2" in labels(root)
    cells = {
        g.get("data-coverage-cell"): g.find(SVG + "title").text
        for g in root.iter(SVG + "g")
        if g.get("data-coverage-cell")
    }
    assert "可用 1" in cells[materials[0].id]
    assert "可用 0" in cells[materials[1].id]
