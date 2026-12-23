from grammosaic.research.visual_style import (
    EFFECT,
    category_color,
    category_scale,
    effect_color,
    sequential_color,
)


def test_identity_colors_match_workbench_even_for_unicode():
    assert category_color("1", "EA066") == "#c15d24"
    assert category_color(1.0, "EA066") == category_color("1", "EA066")
    assert category_color("2", "EA066") == "#7660a8"
    assert category_color("1", "EA042") == "#217d73"
    assert category_color("汉字🧪") == "#7660a8"
    original = {code: category_color(code, "EA066") for code in ("1", "2", "3")}
    assert {code: category_color(code, "EA066") for code in ("3", "1")} == {
        code: original[code] for code in ("3", "1")
    }


def test_quantitative_extent_matches_workbench():
    assert sequential_color(10, 0, 20) == "hsl(170 38% 58.5%)"
    assert sequential_color(-5, 0, 20) == "hsl(170 38% 85%)"
    assert sequential_color(30, 0, 20) == "hsl(170 38% 32%)"
    assert sequential_color(10, 10, 10) == "hsl(170 38% 58.5%)"


def test_direction_uses_the_estimand_null_not_a_universal_zero():
    assert effect_color(0.7, 1) == EFFECT["negative"]
    assert effect_color(0.7) == EFFECT["positive"]
    assert effect_color(1, 1) == effect_color(0) == EFFECT["zero"]


def test_figure_resolves_color_collisions_without_changing_raw_key_aliases():
    groups = ["原有记录", "只用政治层级", "政治层级加三项资料"]
    expected = dict(zip(groups, ["#263b79", "#a25f90", "#c3a019"], strict=True))
    assert category_scale(groups) == category_scale(reversed(groups)) == expected
    aliases = {"观察": groups[0], "层级": groups[1], "同一方法": groups[1]}
    colors = category_scale([*aliases, groups[-1]], keys=aliases)
    assert colors["观察"] == expected[groups[0]]
    assert colors["层级"] == colors["同一方法"] == expected[groups[1]]
    assert len(set(category_scale([str(i) for i in range(12)]).values())) == 12
    assert category_scale(["1", "2"], "EA066") == {"1": "#c15d24", "2": "#7660a8"}
