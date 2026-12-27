"""Prepare every published EDGE summary topology and its original annotations."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import tempfile
from decimal import Decimal
from pathlib import Path

from commonnexus import Nexus

from ..source_catalog import SOURCE_FORMATS

FORMAT = SOURCE_FORMATS["edge"]


def _parse(text: str):
    """Adapt invalid unquoted Translate labels before the standard NEXUS parser.

    This publisher writes exactly one numeric token/label pair per line, including
    unquoted parentheses. Only this validated Translate section is quoted; neither
    topology nor annotations are rewritten. Original text is retained separately.
    """
    marker = "Translate"
    start = text.index(marker)
    end = text.index(";", start)
    pairs = []
    for line in text[start + len(marker) : end].strip().splitlines():
        key, label = line.strip().removesuffix(",").split(None, 1)
        if not key.isdigit() or not label or any(c in label for c in "\n\r;"):
            raise ValueError("Unsupported EDGE Translate entry")
        if label.startswith("'"):
            if not label.endswith("'"):
                raise ValueError("Unclosed Translate label")
            label = label[1:-1].replace("''", "'")
        pairs.append((key, label))
    if len({p[0] for p in pairs}) != len(pairs) or len({p[1] for p in pairs}) != len(
        pairs
    ):
        raise ValueError("Duplicate EDGE Translate token or label")
    quoted = ",\n".join(k + " '" + v.replace("'", "''") + "'" for k, v in pairs)
    nexus = Nexus(text[:start] + marker + "\n" + quoted + text[end:])
    mapping = nexus.TREES.TRANSLATE.mapping
    if mapping != dict(pairs):
        raise ValueError("Translate roundtrip mismatch")
    return nexus.TREES.trees, mapping


def prepare(source: str | Path, output: str | Path) -> dict:
    """Prepare a local summary.tree file or its containing upstream directory."""
    source, output = Path(source).resolve(), Path(output).resolve()
    if source.is_dir():
        source = source / "summary.tree"
    if any((output / name).exists() for name in ("data.sqlite", "manifest.json")):
        raise FileExistsError(f"Prepared output already exists: {output}")
    original = source.read_bytes()
    trees, mapping = _parse(original.decode("utf-8"))
    if not trees or len({t.name for t in trees}) != len(trees):
        raise ValueError("Expected distinct published tree names")
    output.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".edge-", suffix=".sqlite", dir=output)
    os.close(fd)
    conn = sqlite3.connect(temporary)
    tables = {}

    def create(name, fields):
        conn.execute(
            'CREATE TABLE "'
            + name
            + '" ('
            + ",".join('"' + f + '" TEXT' for f in fields)
            + ", _source_row INTEGER PRIMARY KEY)"
        )
        tables[name] = {
            "source_table": None,
            "columns": {
                f: {
                    "name": f,
                    "datatype": "json"
                    if f == "comments"
                    else "decimal"
                    if f == "branch_length"
                    else "integer"
                    if f in {"node_count", "leaf_count", "annotated_node_count"}
                    else "string",
                    "null": [""],
                }
                for f in fields
            },
            "row_count": 0,
        }

    def insert(name, values):
        tables[name]["row_count"] += 1
        conn.execute(
            'INSERT INTO "'
            + name
            + '" VALUES ('
            + ",".join("?" for _ in range(len(values) + 1))
            + ")",
            [*values, tables[name]["row_count"]],
        )

    try:
        create(
            "trees",
            ["tree_id", "root_id", "node_count", "leaf_count", "annotated_node_count"],
        )
        create(
            "nodes",
            [
                "tree_id",
                "node_id",
                "parent_id",
                "source_name",
                "source_label",
                "branch_length",
                "branch_length_raw",
                "comments",
            ],
        )
        create(
            "edges",
            ["tree_id", "parent_id", "child_id", "branch_length", "branch_length_raw"],
        )
        create("languages", ["language_id", "name", "glottocode"])
        create("leaves", ["tree_id", "node_id", "language_id", "source_label"])
        for key, label in mapping.items():
            glottocode = label.partition("_")[0]
            if len(glottocode) != 8 or not glottocode[-4:].isdigit():
                raise ValueError(f"Unexpected source label: {label}")
            insert("languages", [key, label, glottocode])
        for tree in trees:
            nodes = list(tree.newick.walk())
            ids = {id(node): f"{tree.name}:{i}" for i, node in enumerate(nodes, 1)}
            seen_leaves = []
            annotated = 0
            for node in nodes:
                node_id = ids[id(node)]
                parent_id = (
                    ids[id(node.ancestor)] if node.ancestor is not None else None
                )
                # newick retains the original lexeme in _length; .length is float.
                length = node._length
                if length is not None and not Decimal(length).is_finite():
                    raise ValueError("Nonfinite published branch length")
                label = mapping.get(node.name) if node.is_leaf else None
                if node.is_leaf:
                    if label is None:
                        raise ValueError(f"Untranslated leaf: {node.name}")
                    seen_leaves.append(node.name)
                    insert("leaves", [tree.name, node_id, node.name, label])
                annotated += bool(node.comments)
                insert(
                    "nodes",
                    [
                        tree.name,
                        node_id,
                        parent_id,
                        node.name,
                        label,
                        length,
                        length,
                        json.dumps(node.comments, ensure_ascii=False),
                    ],
                )
                if parent_id:
                    insert("edges", [tree.name, parent_id, node_id, length, length])
            if len(seen_leaves) != len(set(seen_leaves)) or set(seen_leaves) != set(
                mapping
            ):
                raise ValueError(f"Translate/leaf mismatch in {tree.name}")
            insert(
                "trees",
                [
                    tree.name,
                    ids[id(tree.newick)],
                    str(len(nodes)),
                    str(len(seen_leaves)),
                    str(annotated),
                ],
            )
        conn.execute("CREATE TABLE original_source (content BLOB NOT NULL)")
        conn.execute("INSERT INTO original_source VALUES (?)", [original])
        provenance_path = source.parent.parent / "provenance.json"
        source_info = {
            "metadata": {},
            "metadata_path": os.path.relpath(source, output),
            "attachments": {"summary_tree": os.path.relpath(source, output)},
            "sha256": hashlib.sha256(original).hexdigest(),
            "provenance": json.loads(provenance_path.read_text())
            if provenance_path.exists()
            else {},
            "translate_adapter": "Quote validated line-based labels for NEXUS parsing; original bytes retained",
        }
        metadata = {
            "format": FORMAT,
            "source": source_info,
            "tables": tables,
            "scope": "Published summary trees, not a posterior ensemble; retain source roots, paths, branch lengths and comments",
        }
        conn.execute(
            "CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL)"
        )
        conn.executemany(
            "INSERT INTO metadata VALUES (?,?)",
            [(k, json.dumps(v, ensure_ascii=False)) for k, v in metadata.items()],
        )
        conn.commit()
        conn.close()
        os.replace(temporary, output / "data.sqlite")
        (output / "manifest.json").write_text(
            json.dumps(metadata, ensure_ascii=False, indent=2) + "\n"
        )
        return metadata
    except BaseException:
        conn.close()
        Path(temporary).unlink(missing_ok=True)
        raise
