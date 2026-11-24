"""Read-only interpretation aids; never alters source cards, coding or indexes."""


def measurement_semantics(card):
    parameter = card.get("parameter", {})
    return {
        "source_scale": parameter.get("type") or parameter.get("ColumnSpec"),
        "codes": card.get("codes", []),
        "display_order_is_statistical_scale": False,
    }
