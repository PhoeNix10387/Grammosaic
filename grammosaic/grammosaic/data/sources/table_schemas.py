"""Read explicit local CSVW/CLDF declarations without resolving JSON-LD or joining records."""

from urllib.parse import unquote, urlsplit


def _names(raw):
    values = [raw] if isinstance(raw, str) else raw
    if isinstance(values, list) and values and all(isinstance(v, str) and v for v in values):
        return values
    return None


def _url(raw):
    if isinstance(raw, dict):
        raw = raw.get("@id")
    return raw if isinstance(raw, str) else None


def _links(schema):
    links = schema.get("foreignKeys")
    if not isinstance(links, list):
        return
    for link in links:
        if not isinstance(link, dict) or not isinstance(link.get("reference"), dict):
            continue
        reference = link["reference"]
        fields = _names(link.get("columnReference"))
        target = _names(reference.get("columnReference"))
        resource = _url(reference.get("resource"))
        if fields and target and resource is not None:
            yield {"columns": fields, "resource": resource, "target_columns": target}


def declared_tables(value):
    """Project only declared structural facts. An ordinary JSON table has no manifest."""
    if not isinstance(value, dict):
        return []
    tables = value.get("tables", [value])
    if not isinstance(tables, list):
        return []
    result = []
    for table in tables:
        if not isinstance(table, dict):
            continue
        schema = table.get("tableSchema", value.get("tableSchema"))
        url = _url(table.get("url"))
        if url is None or not isinstance(schema, dict):
            continue
        entry = {"url": url}
        columns = schema.get("columns")
        if isinstance(columns, list):
            named = [c for c in columns if isinstance(c, dict) and isinstance(c.get("name"), str)]
            entry["columns"] = [c["name"] for c in named]
            for key, field in (("separator", "separators"), ("null", "null_markers")):
                pairs = [
                    {"column": c["name"], key: c[key]}
                    for c in named
                    if key in c
                    and (
                        isinstance(c[key], str)
                        or (
                            key == "null"
                            and isinstance(c[key], list)
                            and all(isinstance(marker, str) for marker in c[key])
                        )
                    )
                ]
                if pairs:
                    entry[field] = pairs
        dialect = table.get("dialect", value.get("dialect"))
        if isinstance(dialect, dict) and isinstance(dialect.get("delimiter"), str):
            entry["delimiter"] = dialect["delimiter"]
        if primary := _names(schema.get("primaryKey")):
            entry["primary_key"] = primary
        if links := list(_links(schema)):
            entry["foreign_keys"] = links
        # A JSON-LD base can point outside the upload. Never guess a local resource in its place.
        for scope in (value, table):
            context = scope.get("@context")
            contexts = context if isinstance(context, list) else [context]
            if "@base" in scope or any(isinstance(c, dict) and "@base" in c for c in contexts):
                entry["has_explicit_base"] = True
        result.append(entry)
    return result


def _relative_path(source, url):
    """Resolve only within an import's virtual member names, never to a host/network path."""
    try:
        parsed = urlsplit(url)
        path = unquote(parsed.path, errors="strict")
    except ValueError:
        return None
    if (
        parsed.scheme
        or parsed.netloc
        or parsed.query
        or parsed.fragment
        or not path
        or path.startswith("/")
        or "\\" in path
        or "\x00" in path
    ):
        return None
    parts = source.split("/")[:-1]
    for part in path.split("/"):
        if part == "..":
            if not parts:
                return None
            parts.pop()
        elif part not in {"", "."}:
            parts.append(part)
    return "/".join(parts)


def locate_tables(manifest, tables, files):
    """Names are local candidates only, scoped to the actual ZIP or loose uploads."""
    origin = manifest.get("archive") or {}
    by_path = {}
    for f in files:
        member = f.get("archive") or {}
        if member.get("id") == origin.get("id") and f["id"] != manifest["id"]:
            by_path.setdefault(member.get("path", f["filename"]), []).append(f["id"])
    locations = []
    for table in tables:
        path = _relative_path(origin.get("path", ""), table["url"])
        if table.get("has_explicit_base") or path is None:
            match = {"local_match": "unresolved"}
        elif len(ids := by_path.get(path, [])) == 1:
            match = {"candidate_file_id": ids[0]}
        else:
            match = {"local_match": "ambiguous" if ids else "not_found"}
        locations.append({**table, **match})
    return {"manifest_id": manifest["id"], "sha256": manifest["sha256"], "tables": locations}
