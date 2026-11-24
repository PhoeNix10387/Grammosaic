"""Local v3 preparation/execution and saved-result reading."""

import argparse
import json
from pathlib import Path

from grammosaic.config import ResourceConfig
from grammosaic.modeling.methods.additive_service import (
    fit_saved,
    prepare_saved,
    read_contribution_page,
    read_input_view,
    read_measurement,
    read_result_view,
)

ROOT = Path(__file__).resolve().parents[2]


def _local_output(path):
    if not path.resolve().is_relative_to((ROOT / "runtime").resolve()):
        raise ValueError("Local outputs must stay in this worktree's runtime")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="command", required=True)
    prepare = subs.add_parser("prepare")
    prepare.add_argument("--source", type=Path, required=True)
    prepare.add_argument("--catalog", type=Path, required=True)
    prepare.add_argument("--specification", type=Path, required=True)
    prepare.add_argument("--output", type=Path, required=True)
    fit = subs.add_parser("fit")
    fit.add_argument("--input", type=Path, required=True)
    fit.add_argument("--output", type=Path, required=True)
    fit.add_argument("--expected-input-id", required=True)
    fit.add_argument("--authorization-note", help="Optional background run note")
    for command in ("input", "result", "measurement", "contributions"):
        read = subs.add_parser(command)
        read.add_argument("directory", type=Path)
        read.add_argument("--expected-input-id", required=True)
        if command == "result":
            read.add_argument("--input", type=Path, required=True)
            read.add_argument("--expected-result-id", required=True)
        elif command == "measurement":
            read.add_argument("--variable-id", required=True)
        elif command == "contributions":
            read.add_argument("--offset", type=int, default=0)
            read.add_argument("--limit", type=int, default=20)
            read.add_argument(
                "--scope", type=json.loads, help="Optional family_roots/society_areas filter"
            )
    args = parser.parse_args()
    if args.command in ("prepare", "fit"):
        _local_output(args.output)
    if args.command == "prepare":
        value = prepare_saved(
            args.source,
            args.catalog,
            json.loads(args.specification.read_text()),
            args.output,
            resources=ResourceConfig(),
        )
    elif args.command == "fit":
        value = fit_saved(
            args.input,
            args.output,
            expected_input_id=args.expected_input_id,
            authorization_note=args.authorization_note,
            stop_requested=lambda: (args.output / "STOP").exists(),
        )
    elif args.command == "input":
        value = read_input_view(args.directory, expected_input_id=args.expected_input_id)
    elif args.command == "result":
        value = read_result_view(
            args.input,
            args.directory,
            expected_input_id=args.expected_input_id,
            expected_result_id=args.expected_result_id,
        )
    elif args.command == "measurement":
        value = read_measurement(
            args.directory,
            args.variable_id,
            expected_input_id=args.expected_input_id,
        )
    else:
        value = read_contribution_page(
            args.directory,
            expected_input_id=args.expected_input_id,
            offset=args.offset,
            limit=args.limit,
            **({"scope": args.scope} if args.scope is not None else {}),
        )
    if hasattr(value, "model_dump"):
        value = value.model_dump(mode="json")
    print(json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2))


if __name__ == "__main__":
    main()
