"""Explicit paid postprocessing of a saved complete MinerU result; never reparse the PDF."""

import argparse
import asyncio
import json
from pathlib import Path

from research_literature.preparation.postprocessing import refine_saved
from research_literature.preparation.provider import StructuredProvider


async def run(args):
    provider = StructuredProvider.from_env(concurrency=2)
    try:
        report = await refine_saved(
            args.source, args.output, provider, heading_mode=args.heading_mode
        )
        print(
            json.dumps(
                {
                    "requests": len(report["requests"]),
                    "changes": len(report["changes"]),
                    "source_unchanged": report["source_unchanged"],
                }
            )
        )
    finally:
        await provider.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--heading-mode", choices=["batched", "whole-document"], default="batched")
    asyncio.run(run(parser.parse_args()))
