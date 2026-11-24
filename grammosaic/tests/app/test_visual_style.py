from grammosaic.research.visual_style import EFFECT, category_color, effect_color, sequential_color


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
