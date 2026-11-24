"""Replay validated responses from failed batch exports; request only missing/invalid answers."""

import argparse
import asyncio
import json
from pathlib import Path

from research_literature.commands.batch_refine_mineru import MeteredProvider, write
from research_literature.preparation.postprocessing import refine_saved
from research_literature.preparation.provider import StructuredProvider


class ReplayProvider:
    def __init__(self, records, fallback):
        self.records, self.fallback = records, fallback
        self.model = fallback.model

    async def structured(self, **kwargs):
        for record in self.records:
            if (
                record.get("validated")
                and record["operation"] == kwargs["name"]
                and record["prompt"] == kwargs["messages"][0]["content"]
                and record["schema"] == kwargs["schema"]
            ):
                return record["response"], dict(record["metrics"], replayed=True)
        return await self.fallback.structured(**kwargs)


async def run(args):
    args.output.mkdir(parents=True, exist_ok=False)
    args.run.mkdir(parents=True, exist_ok=False)
    manifest = json.loads((args.batch / "manifest.json").read_text())
    status = json.loads((args.batch / "status.json").read_text())
    client = StructuredProvider.from_env(concurrency=8)
    meter = MeteredProvider(client, args.run)
    recovered = []
    try:
        for entry in status["finished"]:
            if entry["state"] != "failed":
                continue
            records = json.loads((Path(entry["output"]) / "failed.json").read_text())["requests"]
            source = next(
                e["source"] for e in manifest["files"] if e["document_id"] == entry["document_id"]
            )
            output = args.output / entry["document_id"].replace(":", "_")
            report = await refine_saved(Path(source), output, ReplayProvider(records, meter))
            recovered.append(
                {
                    "document_id": entry["document_id"],
                    "output": str(output),
                    "state": "complete",
                    "requests": len(report["requests"]),
                    "replayed": sum(bool(r["metrics"].get("replayed")) for r in report["requests"]),
                }
            )
            write(args.run / "recovered.json", recovered)
    finally:
        meter.save()
        await client.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("batch", type=Path)
    parser.add_argument("run", type=Path)
    parser.add_argument("output", type=Path)
    asyncio.run(run(parser.parse_args()))
