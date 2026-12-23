"""Scientific visual encodings shared with the workbench, independent of UI theme."""

import json
from pathlib import Path

STYLE = json.loads(Path(__file__).with_suffix(".json").read_text())
PLOT = STYLE["plot"]
AVAILABILITY = STYLE["availability"]
EFFECT = STYLE["effect"]
PREDICTIVE = STYLE["predictive"]

# Optional styling for custom Python figures; statistical roles still choose their
# explicit colors and marks. No library import or automatic category cycling.
MATPLOTLIB_STYLE = {
    "figure.facecolor": PLOT["surface"],
    "axes.facecolor": PLOT["surface"],
    "savefig.facecolor": PLOT["surface"],
    "text.color": PLOT["text"],
    "axes.labelcolor": PLOT["text"],
    "axes.edgecolor": PLOT["axis"],
    "xtick.color": PLOT["muted"],
    "ytick.color": PLOT["muted"],
    "grid.color": PLOT["grid"],
    "axes.spines.top": False,
    "axes.spines.right": False,
    "font.family": "sans-serif",
    "font.size": 11,
}


def category_color(key: str | int | float, namespace: str = "") -> str:
    """Use original identity; ordering, filtering and label edits do not affect color."""
    # JSON numbers arrive as JS numbers in the browser; 1.0 there has the key "1".
    # A literal source code "1.0" remains distinct from "1".
    if isinstance(key, float) and key.is_integer():
        key = int(key)
    identity = json.dumps([namespace, str(key)], ensure_ascii=False, separators=(",", ":"))
    hashed = 0
    for character in identity:
        hashed = (hashed * 31 + ord(character)) & 0xFFFFFFFF
    return STYLE["categorical"][hashed % len(STYLE["categorical"])]


def category_scale(groups, namespace="", keys=None):
    """Reserve stable colors first, resolving collisions within one full figure."""
    keys = keys or {}
    identities = {group: keys.get(group, group) for group in groups}
    assigned = {}
    collisions = []
    # Match JavaScript's UTF-16 ordering, including non-BMP labels.
    for key in sorted(set(identities.values()), key=lambda s: s.encode("utf-16-be")):
        base = category_color(key, namespace)
        if base in assigned.values():
            collisions.append(key)
        else:
            assigned[key] = base
    free = [c for c in STYLE["categorical"] if c not in assigned.values()]

    def separation(color):
        return min(
            sum((int(color[i:i+2], 16) - int(other[i:i+2], 16)) ** 2 for i in (1, 3, 5))
            for other in assigned.values()
        )

    for key in collisions:
        if free:
            assigned[key] = max(free, key=separation)
            free.remove(assigned[key])
        else:
            assigned[key] = category_color(key, namespace)
    return {group: assigned[key] for group, key in identities.items()}


def effect_color(estimate: float, null_value: float = 0) -> str:
    """Direction only; interval exclusion is displayed separately."""
    return (
        EFFECT["negative"]
        if estimate < null_value
        else EFFECT["positive"]
        if estimate > null_value
        else EFFECT["zero"]
    )


def sequential_color(value: float, low: float, high: float) -> str:
    fraction = 0.5 if high == low else max(0, min(1, (value - low) / (high - low)))
    scale = STYLE["sequential"]
    lightness = scale["lightnessLow"] + fraction * (scale["lightnessHigh"] - scale["lightnessLow"])
    return (
        f"hsl({scale['hue']} {scale['saturation']}% {lightness:.6f}".rstrip("0").rstrip(".") + "%)"
    )
