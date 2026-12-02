"""Project existing offline complete-catalog language Areas; never assign or sample."""

from grammosaic.data.samples.coordinates import valid_area_point


def language_area_options(catalog):
    catalog.check()
    return sorted(
        {
            (o.get("geography") or {}).get("area")
            for o in catalog._objects.values()
            if o.get("source") in {"wals", "grambank"} and (o.get("geography") or {}).get("area")
        }
    )


def read_language_areas(catalog, language_keys):
    """Read the Area saved for the language object in this analysis context."""
    catalog.check()
    objects = catalog.select(language_keys)
    projected = {}
    for key, obj in objects.items():
        if obj.get("source") not in {"grambank", "wals"}:
            raise ValueError("Language Area requires a native language object")
        geo = obj.get("geography") or {}
        coordinates, _ = valid_area_point(geo.get("latitude"), geo.get("longitude"))
        projected[key] = dict(
            area=geo.get("area"),
            state=(
                "assigned"
                if geo.get("area")
                else "no_reference_points"
                if geo.get("assignment_method") == "no_reference_points"
                else "point_unknown"
            ),
            latitude=coordinates[0] if coordinates else None,
            longitude=coordinates[1] if coordinates else None,
        )
    catalog.check()
    return projected
