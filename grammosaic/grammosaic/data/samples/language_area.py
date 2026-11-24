"""Project existing offline complete-catalog language Areas; never assign or sample."""

from grammosaic.data.samples.coordinates import valid_area_point


def language_area_options(catalog):
    if catalog.header.get("version") == "foundation-analysis-context-v1":
        catalog.check()
        return sorted(
            {
                o.get("area", {}).get("area")
                for o in catalog._objects.values()
                if o.get("source") != "dplace" and o.get("area", {}).get("area")
            }
        )
    return sorted(
        {r["area"] for r in catalog.header["references"]["area_representatives"] if r.get("area")}
    )


def read_language_areas(catalog, language_keys):
    """Read the Area saved for the language object in this analysis context."""
    catalog.check()
    objects = catalog.select(language_keys)
    if catalog.header.get("version") == "foundation-analysis-context-v1":
        projected = {}
        for key, obj in objects.items():
            if obj.get("source") not in {"grambank", "wals"}:
                raise ValueError("Language Area requires a native language object")
            geo = obj.get("geography") or {}
            coordinates, _ = valid_area_point(geo.get("latitude"), geo.get("longitude"))
            projected[key] = dict(
                area=geo.get("area"),
                state="assigned" if geo.get("area") else "point_unknown",
                latitude=coordinates[0] if coordinates else None,
                longitude=coordinates[1] if coordinates else None,
            )
        catalog.check()
        return projected
    options = set(language_area_options(catalog))
    projected = {}
    for key, obj in objects.items():
        if obj["object_role"] != "language":
            raise ValueError("Language Area requires an original language directory object")
        point, area = obj["analysis_point"], obj["area"]
        if area["method"] != "paper_nearest":
            raise ValueError("Unsupported adopted language Area method")
        coordinates, _ = valid_area_point(point.get("latitude"), point.get("longitude"))
        if area["state"] == "assigned":
            if (
                point["state"] != "valid"
                or coordinates is None
                or area["analysis_point_id"] != point["point_id"]
                or area["area"] not in options
            ):
                raise ValueError("Frozen language Area differs from its adopted point or labels")
        elif (
            area["state"] not in {"point_unknown", "no_reference_points"}
            or area["area"] is not None
        ):
            raise ValueError("Unknown language Area cannot be replaced by a known label")
        projected[key] = dict(
            area=area["area"],
            state=area["state"],
            latitude=coordinates[0] if coordinates else None,
            longitude=coordinates[1] if coordinates else None,
        )
    catalog.check()
    return projected
