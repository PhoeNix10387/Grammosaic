"""Command-line access to the same data tools exposed to agents."""

from __future__ import annotations

import argparse
import json
from typing import Any


def _json(value: str) -> Any:
    try:
        return json.loads(value)
    except json.JSONDecodeError as exc:
        raise argparse.ArgumentTypeError(f"Invalid JSON: {exc.msg}") from exc


def _representation(value: str) -> str | dict[str, Any]:
    return _json(value) if value.lstrip().startswith("{") else value


def _common(parser: argparse.ArgumentParser, *, subcommand: bool = False) -> None:
    default = argparse.SUPPRESS if subcommand else None
    location = parser.add_mutually_exclusive_group()
    location.add_argument("--root", default=default, help="Research-data project root")
    location.add_argument("--path", default=default, help="Prepared data SQLite file")
    parser.add_argument(
        "--database",
        default=argparse.SUPPRESS if subcommand else "dplace",
        help="Database name: dplace, grambank, wals, autotyp, glottolog, edge, language-references geographic-areas or language-society (association resource; default: dplace)",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Query prepared research data through the agent-facing tools.",
        epilog="--root, --path, and --database may appear before or after the command. A command-level value overrides the corresponding global value.",
    )
    _common(parser)
    commands = parser.add_subparsers(dest="command", required=True)
    schemas = commands.add_parser("schemas", help="Print the three tool schemas")
    _common(schemas, subcommand=True)
    catalog = commands.add_parser("catalog", help="Discover available research data")
    _common(catalog, subcommand=True)
    catalog.add_argument(
        "--kind",
        choices=[
            "measurements",
            "documents",
            "sections",
            "profiles",
            "datasets",
            "variables",
            "societies",
            "languages",
            "attachments",
            "tables",
            "chapters",
            "topics",
            "areas",
            "nodes",
            "roots",
            "trees",
            "taxa",
            "objects",
        ],
        default="datasets",
    )
    catalog.add_argument("--profile-id")
    catalog.add_argument("--side", choices=["language", "society"])
    catalog.add_argument("--source")
    catalog.add_argument("--include-excluded", action="store_true")
    catalog.add_argument("--variable-id", help="Discovery measurement ID")
    catalog.add_argument("--document-id", help="Discovery document ID (sections only)")
    catalog.add_argument("--query")
    catalog.add_argument("--dataset-id")
    catalog.add_argument("--society-collection-id")
    catalog.add_argument("--offset", type=int, default=0)
    catalog.add_argument("--limit", type=int, default=20)
    describe = commands.add_parser("describe", help="Describe an item and its metadata")
    _common(describe, subcommand=True)
    describe.add_argument("identifier", nargs="?")
    describe.add_argument(
        "--kind",
        choices=[
            "measurement",
            "document",
            "section",
            "variable",
            "dataset",
            "society",
            "language",
            "chapter",
            "topic",
            "area",
            "node",
            "tree",
            "table",
            "source",
            "object",
            "reference",
            "profile",
            "match",
            "method",
        ],
        default="variable",
    )
    describe.add_argument("--profile-id")
    describe.add_argument("--include-excluded", action="store_true")
    read = commands.add_parser("read", help="Read observations, coverage, or a table")
    _common(read, subcommand=True)
    read.add_argument(
        "--form",
        choices=[
            "discovery",
            "profiles",
            "matches",
            "candidates",
            "long",
            "wide",
            "table",
            "coverage",
            "ancestry",
            "subtree",
            "tree",
            "objects",
            "reference_points",
            "areas",
            "references",
            "lineage",
            "edge_matches",
            "related_tips",
            "phylogeny",
        ],
        default="long",
    )
    read.add_argument("--discovery-kind", choices=["measurements", "codes", "documents", "sections", "links"], help="Discovery record kind; requires --form discovery")
    read.add_argument("--variable-id")
    read.add_argument("--document-id")
    read.add_argument("--query")
    read.add_argument("--dataset-id")
    read.add_argument("--profile-id")
    read.add_argument("--side", choices=["language", "society"])
    read.add_argument("--language-object-ids", nargs="+")
    read.add_argument("--society-object-ids", nargs="+")
    read.add_argument("--state")
    read.add_argument("--source")
    read.add_argument("--object-ids", dest="object_ids", nargs="+")
    read.add_argument("--reference-ids", dest="reference_ids", nargs="+")
    read.add_argument("--include-excluded", action="store_true")
    read.add_argument("--variables", dest="variable_ids", nargs="+")
    read.add_argument("--collections", dest="collection_ids", nargs="+")
    read.add_argument("--societies", dest="society_ids", nargs="+")
    read.add_argument("--languages", dest="language_ids", nargs="+")
    read.add_argument("--node-id")
    read.add_argument("--tree-id")
    read.add_argument(
        "--include-ancestors", action=argparse.BooleanOptionalAction, default=True
    )
    read.add_argument("--table")
    read.add_argument("--columns", nargs="+")
    read.add_argument("--filters", type=_json, help="Filters as JSON")
    read.add_argument(
        "--representation",
        type=_representation,
        default="auto",
        help="Representation name or JSON variable-to-representation map; auto uses D-PLACE defaults or Grambank/WALS codes",
    )
    read.add_argument("--raw", action="store_true")
    read.add_argument(
        "--mode", choices=["overview", "preview", "full", "export"], default="overview"
    )
    read.add_argument("--offset", type=int, default=0)
    read.add_argument("--limit", type=int, default=20)
    read.add_argument("--output-path")
    read.add_argument("--output-format", choices=["jsonl", "csv"], default="jsonl")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    arguments = vars(parser.parse_args(argv))
    command = arguments.pop("command")
    root = arguments.pop("root", None)
    path = arguments.pop("path", None)
    if root is not None and path is not None:
        parser.error("--root and --path cannot be used together")
    from .tools import TOOL_DEFINITIONS, call_tool, json_safe

    if command == "schemas":
        result = {"ok": True, "tools": TOOL_DEFINITIONS}
    else:
        result = call_tool(f"data_{command}", arguments, root=root, path=path)
    print(json.dumps(json_safe(result), ensure_ascii=False, allow_nan=False))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
