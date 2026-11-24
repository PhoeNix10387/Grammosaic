"""Deterministic language references over immutable prepared source stores.

Source objects retain their identities. References describe association decisions,
not source corrections, measurement transformations, or fitted relationships.
"""

from __future__ import annotations

import configparser
import json
import os
import sqlite3
import tempfile
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

from ..access import open_database

FORMAT = "language-references-v1"
SOURCES = ("dplace", "grambank", "wals", "autotyp", "glottolog", "edge")
GRAMBANK_EXCLUSIONS = frozenset(("cent2060", "east2449", "ocea1241", "poly1242"))


def _root(root=None):
    return (
        Path(root or os.environ.get("RESEARCH_DATA_ROOT") or Path(__file__).resolve().parents[2])
        .expanduser()
        .resolve()
    )


def _default_path(root):
    return root / "associations" / "language-references" / "prepared" / "data.sqlite"


def _source_objects(root):
    """Yield original object records, without expanding D-PLACE language lists."""
    for source in SOURCES[:4]:
        with open_database(source, root=root) as reader:
            rows = reader.societies() if source == "dplace" else reader.languages()
            for row in rows:
                yield source, row


def _pseudo_roots(reader):
    """Use the fixed Glottolog snapshot's own language-type configuration."""
    attachment = reader.metadata["source"].get("attachments", {}).get("config")
    if not attachment:
        return set()
    directory = (reader.path.parent / attachment).resolve()
    config = directory / "language_types.ini"
    if not config.is_file():
        raise FileNotFoundError(f"Glottolog language type configuration is missing: {config}")
    parser = configparser.ConfigParser(interpolation=None)
    parser.read(config)
    return {
        parser[s]["pseudo_family_id"].strip()
        for s in parser.sections()
        if parser[s].get("pseudo_family_id", "").strip()
    }


def _dump(value):
    return json.dumps(value, ensure_ascii=False, default=str)


def prepare(root, output=None, tree_id="STATE_0") -> Path:
    """Build a small association SQLite; never overwrite an existing output.

    ``output`` is a SQLite file or a directory (containing ``data.sqlite``).
    All six prepared inputs are opened read-only. Decimal graft lengths remain
    decimal strings in storage and Decimal values in the reader.
    """
    root = _root(root)
    output = Path(output).expanduser().absolute() if output else _default_path(root)
    if output.suffix not in (".sqlite", ".db"):
        output = output / "data.sqlite"
    if output.exists():
        raise FileExistsError(output)
    inputs = {}
    for source in SOURCES:
        with open_database(source, root=root) as reader:
            inputs[source] = {"path": str(reader.path), "source": reader.metadata["source"]}
    with open_database("glottolog", root=root) as reader:
        nodes = {
            n["glottocode"]: n
            for n in reader.nodes(
                columns=["glottocode", "name", "level", "parent_id", "root_id", "ancestors"]
            )
        }
        pseudo = _pseudo_roots(reader)
    with open_database("edge", root=root) as reader:
        tree = reader.tree(tree_id)
        languages = {r["language_id"]: r for r in reader.languages()}
    edge_nodes = {r["node_id"]: r for r in tree["nodes"]}
    if len(edge_nodes) != len(tree["nodes"]):
        raise ValueError("Duplicate EDGE node IDs")
    roots = [r["node_id"] for r in edge_nodes.values() if r["parent_id"] is None]
    if roots != [tree["tree"]["root_id"]]:
        raise ValueError("EDGE tree must have one catalogued source root")
    paths, depths = {}, {}

    def edge_path(node_id, visiting=None):
        if node_id in paths:
            return paths[node_id]
        visiting = set() if visiting is None else visiting
        if node_id in visiting or node_id not in edge_nodes:
            raise ValueError(f"Invalid EDGE ancestry at {node_id}")
        visiting.add(node_id)
        n = edge_nodes[node_id]
        parent = n["parent_id"]
        path = edge_path(parent, visiting) + [node_id] if parent is not None else [node_id]
        paths[node_id] = path
        if parent is None:
            depths[node_id] = Decimal(0)
        else:
            value = n["branch_length"]
            if value is None or not Decimal(str(value)).is_finite() or Decimal(str(value)) < 0:
                raise ValueError(f"Invalid EDGE branch length at {node_id}: {value}")
            depths[node_id] = depths[parent] + Decimal(str(value))
        visiting.remove(node_id)
        return path

    for node_id in edge_nodes:
        edge_path(node_id)
    exact, contained = {}, defaultdict(list)
    leaf_ids = set()
    for row in tree["leaves"]:
        if row["node_id"] in leaf_ids:
            raise ValueError(f"Duplicate EDGE leaf: {row['node_id']}")
        leaf_ids.add(row["node_id"])
        code = languages[row["language_id"]]["glottocode"]
        if code in exact:
            raise ValueError(f"Duplicate EDGE leaves for Glottocode: {code}")
        exact[code] = {**row, "glottocode": code}
        if code in nodes:
            for ancestor in [*nodes[code]["ancestors"], code]:
                contained[ancestor].append(code)
    refs, resolved, candidates = {}, {}, {}

    def reference(code):
        if code in resolved:
            return resolved[code]
        node = nodes[code]
        path = [*node["ancestors"], code]
        if code in exact:
            leaf = exact[code]
            ref_id = "edge:" + leaf["node_id"]
            result = (ref_id, "exact_leaf", None)
            refs.setdefault(
                ref_id,
                dict(
                    reference_id=ref_id,
                    glottocode=code,
                    kind="exact_leaf",
                    node_id=leaf["node_id"],
                    parent_id=edge_nodes[leaf["node_id"]]["parent_id"],
                    branch_length=edge_nodes[leaf["node_id"]]["branch_length"],
                    candidate_scope_glottocode=code,
                    inherited_from=None,
                ),
            )
            candidates[code] = [code]
        elif node["level"] == "dialect" and (
            parent := next(
                (c for c in reversed(path[:-1]) if nodes[c]["level"] == "language"), None
            )
        ):
            inherited = reference(parent)
            result = (inherited[0], "parent_language_reference", parent)
            candidates[code] = candidates.get(parent, [])
        else:
            # A pseudo-root is a category, not a genealogical common ancestor.
            scopes = path[1:] if path[0] in pseudo else path
            scope = next((c for c in reversed(scopes) if contained[c]), None)
            choices = sorted(contained[scope]) if scope else []
            candidates[code] = choices
            if choices:
                tips = [exact[c]["node_id"] for c in choices]
                common = list(paths[tips[0]])
                for tip in tips[1:]:
                    common = [a for a, b in zip(common, paths[tip], strict=False) if a == b]
                anchor = common[-1]
                if len(tips) == 1:
                    anchor = edge_nodes[tips[0]]["parent_id"]
                    if anchor is None:
                        raise ValueError("Cannot graft beside a singleton EDGE root")
                length = sum((depths[t] - depths[anchor] for t in tips), Decimal(0)) / Decimal(
                    len(tips)
                )
                ref_id = "graft:" + code
                refs[ref_id] = dict(
                    reference_id=ref_id,
                    glottocode=code,
                    kind="grafted_leaf",
                    node_id=ref_id,
                    parent_id=anchor,
                    branch_length=str(length),
                    candidate_scope_glottocode=scope,
                    inherited_from=None,
                    method="mean_candidate_path_graft",
                    attachment_rule="candidate_parent" if len(tips) == 1 else "candidate_mrca",
                    candidate_count=len(tips),
                )
                result = (ref_id, "grafted_leaf", None)
            else:
                real_family = path[0] not in pseudo and nodes[path[0]]["level"] == "family"
                # Beneath a category, a genuine family may still define a group.
                family = next(
                    (c for c in path if c not in pseudo and nodes[c]["level"] == "family"), None
                )
                kind = "group" if real_family or family else "independent"
                group = family if kind == "group" else code
                ref_id = kind + ":" + group
                refs.setdefault(
                    ref_id,
                    dict(
                        reference_id=ref_id,
                        glottocode=group,
                        kind=kind,
                        node_id=None,
                        parent_id=None,
                        branch_length=None,
                        candidate_scope_glottocode=group,
                        inherited_from=None,
                    ),
                )
                result = (ref_id, kind, None)
        resolved[code] = result
        return result

    objects = []
    seen = set()
    for source, row in _source_objects(root):
        source_id = str(row["society_id"] if source == "dplace" else row["language_id"])
        collection = row.get("society_collection_id") if source == "dplace" else None
        object_id = ":".join(str(x) for x in (source, collection, source_id) if x is not None)
        if object_id in seen:
            raise ValueError(f"Duplicate source object: {object_id}")
        seen.add(object_id)
        code = row.get("glottocode")
        reason = (
            "missing_glottocode"
            if not code
            else "unresolved_glottocode"
            if code not in nodes
            else "grambank_excluded_glottocode"
            if source == "grambank" and code in GRAMBANK_EXCLUSIONS
            else None
        )
        current = nodes.get(code, {})
        ref_id, match, inherited = reference(code) if reason is None else (None, None, None)
        objects.append(
            dict(
                object_id=object_id,
                source=source,
                source_id=source_id,
                collection_id=collection,
                name=row.get("name"),
                glottocode=code,
                source_level=row.get("level"),
                glottolog_level=current.get("level"),
                glottolog_name=current.get("name"),
                glottolog_root_id=current.get("root_id"),
                eligible=reason is None,
                exclusion_reason=reason,
                reference_id=ref_id,
                match_kind=match,
                inherited_from=inherited,
                language_level_glottocodes=row.get("language_level_glottocodes"),
            )
        )
    output.parent.mkdir(parents=True, exist_ok=True)
    fd, staging = tempfile.mkstemp(
        prefix=".language-references-", suffix=".sqlite", dir=output.parent
    )
    os.close(fd)
    try:
        with sqlite3.connect(staging) as db:
            db.executescript(
                """
                CREATE TABLE metadata(key TEXT PRIMARY KEY,value TEXT NOT NULL);
                CREATE TABLE objects(
                    object_id TEXT PRIMARY KEY,source TEXT,source_id TEXT,collection_id TEXT,
                    eligible INTEGER,reference_id TEXT,data TEXT);
                CREATE INDEX objects_source ON objects(source,eligible);
                CREATE TABLE languoids(glottocode TEXT PRIMARY KEY,data TEXT);
                CREATE TABLE leaf_matches(glottocode TEXT PRIMARY KEY,data TEXT);
                CREATE TABLE refs(reference_id TEXT PRIMARY KEY,data TEXT);
                CREATE TABLE resolutions(
                    glottocode TEXT PRIMARY KEY,reference_id TEXT,
                    match_kind TEXT,inherited_from TEXT);
                CREATE TABLE candidates(
                    glottocode TEXT,tip_glottocode TEXT,PRIMARY KEY(glottocode,tip_glottocode));
                """
            )
            metadata = dict(
                method_description=(
                    "Original EDGE root paths and native branch lengths remain unnormalized. "
                    "Grafts share their attachment path and have independent terminal increments. "
                    "Group and independent references have no phylogenetic branch."
                ),
                format=FORMAT,
                root=str(root),
                tree_id=tree_id,
                tree=tree["tree"],
                inputs=inputs,
                pseudo_roots=sorted(pseudo),
            )
            db.executemany(
                "INSERT INTO metadata VALUES (?,?)", [(k, _dump(v)) for k, v in metadata.items()]
            )
            db.executemany(
                "INSERT INTO objects VALUES (?,?,?,?,?,?,?)",
                [
                    (
                        o["object_id"],
                        o["source"],
                        o["source_id"],
                        o["collection_id"],
                        int(o["eligible"]),
                        o["reference_id"],
                        _dump(o),
                    )
                    for o in objects
                ],
            )
            db.executemany(
                "INSERT INTO languoids VALUES (?,?)", [(c, _dump(n)) for c, n in nodes.items()]
            )
            db.executemany(
                "INSERT INTO leaf_matches VALUES (?,?)", [(c, _dump(n)) for c, n in exact.items()]
            )
            db.executemany(
                "INSERT INTO refs VALUES (?,?)", [(c, _dump(n)) for c, n in refs.items()]
            )
            db.executemany(
                "INSERT INTO resolutions VALUES (?,?,?,?)", [(c, *r) for c, r in resolved.items()]
            )
            db.executemany(
                "INSERT INTO candidates VALUES (?,?)",
                [(c, t) for c, ts in candidates.items() for t in ts],
            )
        # Hard-link publication refuses overwrite even if another builder races us.
        os.link(staging, output)
    finally:
        os.unlink(staging)
    return output


class LanguageReferencesReader:
    """Read associations; source objects are eligible by default."""

    def __init__(self, path, *, root=None):
        self.path = Path(path).expanduser().resolve()
        self.connection = sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)
        try:
            self.metadata = {
                k: json.loads(v)
                for k, v in self.connection.execute("SELECT key,value FROM metadata")
            }
            # A relocated installation resolves dependencies from its selected root.
            # A standalone association file keeps the source recorded at preparation.
            standard = self.path.parts[-4:] == ("associations", "language-references", "prepared", "data.sqlite")
            base = root if root is not None else (self.path.parents[3] if standard else None)
            self.edge_path = (
                Path(base) / "databases/edge/prepared/data.sqlite"
                if base is not None else Path(self.metadata["inputs"]["edge"]["path"])
            )
            if self.metadata.get("format") != FORMAT:
                raise ValueError("Unsupported language reference format")
        except Exception:
            self.close()
            raise

    def close(self):
        self.connection.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def objects(self, source=None, object_ids=None, collection_ids=None, include_excluded=False):
        conditions, params = [], []
        if not include_excluded:
            conditions.append("eligible=1")
        for field, values in [
            ("source", source),
            ("object_id", object_ids),
            ("collection_id", collection_ids),
        ]:
            if values is not None:
                values = [values] if isinstance(values, str) else list(values)
                conditions.append(field + " IN (" + ",".join("?" for _ in values) + ")")
                params.extend(values)
        sql = (
            "SELECT data FROM objects"
            + (" WHERE " + " AND ".join(conditions) if conditions else "")
            + " ORDER BY rowid"
        )
        for (data,) in self.connection.execute(sql, params):
            yield json.loads(data)

    def references(self, reference_ids=None):
        selected = (
            None
            if reference_ids is None
            else {reference_ids}
            if isinstance(reference_ids, str)
            else set(reference_ids)
        )
        known = set()
        for ref_id, data in self.connection.execute(
            "SELECT reference_id,data FROM refs ORDER BY reference_id"
        ):
            if selected is None or ref_id in selected:
                known.add(ref_id)
                row = json.loads(data)
                if row["branch_length"] is not None:
                    row["branch_length"] = Decimal(str(row["branch_length"]))
                yield row
        if selected is not None and selected - known:
            raise KeyError(f"Unknown language references: {sorted(selected - known)}")

    def summary(self):
        counts = {}
        for row in self.objects(include_excluded=True):
            value = counts.setdefault(
                row["source"],
                dict(
                    source_count=0,
                    eligible_count=0,
                    excluded_count=0,
                    exclusions={},
                    match_kind_counts={},
                ),
            )
            value["source_count"] += 1
            value["eligible_count" if row["eligible"] else "excluded_count"] += 1
            if row["eligible"]:
                match = row["match_kind"]
                value["match_kind_counts"][match] = value["match_kind_counts"].get(match, 0) + 1
            if not row["eligible"]:
                reason = row["exclusion_reason"]
                value["exclusions"][reason] = value["exclusions"].get(reason, 0) + 1
        selected = {r["reference_id"] for r in self.objects()}
        kinds = defaultdict(int)
        for ref in self.references(selected):
            kinds[ref["kind"]] += 1
        return dict(
            reference_count=len(selected),
            graft_count=kinds["grafted_leaf"],
            group_count=kinds["group"],
            independent_count=kinds["independent"],
            exact_count=kinds["exact_leaf"],
            sources=counts,
            source_count=sum(v["source_count"] for v in counts.values()),
            eligible_count=sum(v["eligible_count"] for v in counts.values()),
            excluded_count=sum(v["excluded_count"] for v in counts.values()),
            tree_id=self.metadata["tree_id"],
        )

    def lineage(self, glottocode):
        row = self.connection.execute(
            "SELECT data FROM languoids WHERE glottocode=?", (glottocode,)
        ).fetchone()
        if row is None:
            raise KeyError(f"Unknown Glottocode: {glottocode}")
        node = json.loads(row[0])
        return [
            json.loads(
                self.connection.execute(
                    "SELECT data FROM languoids WHERE glottocode=?", (code,)
                ).fetchone()[0]
            )
            for code in [*node["ancestors"], glottocode]
        ]

    def edge_matches(self, glottocode):
        return [
            json.loads(r[0])
            for r in self.connection.execute(
                "SELECT data FROM leaf_matches WHERE glottocode=?", (glottocode,)
            )
        ]

    def related_tips(self, glottocode):
        self.lineage(glottocode)
        rows = [
            json.loads(r[0])
            for r in self.connection.execute(
                "SELECT l.data FROM candidates c "
                "JOIN leaf_matches l ON l.glottocode=c.tip_glottocode "
                "WHERE c.glottocode=? ORDER BY c.tip_glottocode",
                (glottocode,),
            )
        ]
        resolution = self.connection.execute(
            "SELECT reference_id FROM resolutions WHERE glottocode=?", (glottocode,)
        ).fetchone()
        if resolution is None and (exact := self.edge_matches(glottocode)):
            return exact
        if resolution is None:
            if not hasattr(self, "_contained"):
                self._contained = defaultdict(list)
                for (data,) in self.connection.execute("SELECT data FROM leaf_matches"):
                    leaf = json.loads(data)
                    match = self.connection.execute(
                        "SELECT data FROM languoids WHERE glottocode=?", (leaf["glottocode"],)
                    ).fetchone()
                    if match:
                        node = json.loads(match[0])
                        for scope in [*node["ancestors"], node["glottocode"]]:
                            self._contained[scope].append(leaf)
            path = self.lineage(glottocode)
            if path[-1]["level"] == "dialect":
                parent = next((n for n in reversed(path[:-1]) if n["level"] == "language"), None)
                if parent:
                    return self.related_tips(parent["glottocode"])
            scopes = path[1:] if path[0]["glottocode"] in self.metadata["pseudo_roots"] else path
            scope = next(
                (n["glottocode"] for n in reversed(scopes) if self._contained[n["glottocode"]]),
                None,
            )
            rows = sorted(self._contained[scope], key=lambda r: r["glottocode"]) if scope else []
        ref = next(self.references([resolution[0]])) if resolution else None
        if ref and ref["kind"] == "grafted_leaf":
            if not hasattr(self, "_edge_nodes"):
                with open_database("edge", path=self.edge_path) as reader:
                    self._edge_nodes = {
                        n["node_id"]: n for n in reader.tree(self.metadata["tree_id"])["nodes"]
                    }
            for row in rows:
                current, distance = row["node_id"], Decimal(0)
                while current != ref["parent_id"]:
                    node = self._edge_nodes[current]
                    distance += Decimal(str(node["branch_length"]))
                    current = node["parent_id"]
                    if current is None:
                        raise ValueError("Candidate is not below its graft attachment")
                row["distance_to_attachment"] = distance
        return rows

    def phylogeny(self, reference_ids=None):
        if reference_ids is None:
            reference_ids = {r["reference_id"] for r in self.objects()}
        refs = list(self.references(reference_ids))
        original = {r["node_id"] for r in refs if r["kind"] == "exact_leaf"}
        anchors = {r["parent_id"] for r in refs if r["kind"] == "grafted_leaf"}
        with open_database("edge", path=self.edge_path) as reader:
            tree = reader.tree(self.metadata["tree_id"])
        by_id = {n["node_id"]: n for n in tree["nodes"]}
        keep = set()
        for node_id in [*original, *anchors]:
            while node_id is not None and node_id not in keep:
                keep.add(node_id)
                node_id = by_id[node_id]["parent_id"]
        nodes = [n for n in tree["nodes"] if n["node_id"] in keep]
        edges = [e for e in tree["edges"] if e["child_id"] in keep]
        exact_refs = {r["node_id"]: r["reference_id"] for r in refs if r["kind"] == "exact_leaf"}
        leaves = [
            {**leaf, "reference_id": exact_refs[leaf["node_id"]], "synthetic": False}
            for leaf in tree["leaves"]
            if leaf["node_id"] in original
        ]
        for ref in refs:
            if ref["kind"] == "grafted_leaf":
                nodes.append(
                    dict(
                        tree_id=self.metadata["tree_id"],
                        node_id=ref["node_id"],
                        parent_id=ref["parent_id"],
                        source_name=None,
                        display_name=ref["glottocode"],
                        source_label=None,
                        branch_length=ref["branch_length"],
                        branch_length_raw=None,
                        comments=[],
                        reference_id=ref["reference_id"],
                        synthetic=True,
                    )
                )
                edges.append(
                    dict(
                        tree_id=self.metadata["tree_id"],
                        parent_id=ref["parent_id"],
                        child_id=ref["node_id"],
                        branch_length=ref["branch_length"],
                        branch_length_raw=None,
                        synthetic=True,
                    )
                )
                leaves.append(
                    dict(
                        tree_id=self.metadata["tree_id"],
                        node_id=ref["node_id"],
                        language_id=None,
                        glottocode=ref["glottocode"],
                        reference_id=ref["reference_id"],
                        synthetic=True,
                    )
                )
        return dict(
            tree=tree["tree"],
            selected_node_count=len(nodes),
            selected_leaf_count=len(leaves),
            nodes=nodes,
            edges=edges,
            leaves=leaves,
            group_references=[r for r in refs if r["kind"] == "group"],
            independent_references=[r for r in refs if r["kind"] == "independent"],
            source=tree["source"],
        )


def open_language_references(root=None, path=None):
    if root is not None and path is not None:
        raise ValueError("Specify either root or path")
    if path is not None:
        return LanguageReferencesReader(path)
    root = _root(root)
    return LanguageReferencesReader(_default_path(root), root=root)
