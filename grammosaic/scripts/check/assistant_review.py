"""Offline export of a saved task and artifacts for manual review."""

import argparse
from pathlib import Path

from grammosaic.assistant.workflows.review import export_review
from grammosaic.config import ResourceConfig


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        destination = export_review(args.input, args.output, ResourceConfig().runtime_root)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(f"Review package: {destination}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
