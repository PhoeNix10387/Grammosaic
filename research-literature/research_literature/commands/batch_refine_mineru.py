"""Refine saved advanced outputs, retaining live provider usage and per-file outcomes."""

import argparse
import asyncio
import hashlib
import json
from pathlib import Path

from research_literature.preparation.postprocessing import refine_saved
from research_literature.preparation.provider import StructuredProvider


def write(path, data):
    temp = path.with_suffix(path.suffix + ".partial")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    temp.replace(path)


class MeteredProvider:
    def __init__(self, provider, run):
        self.provider, self.run = provider, run
        self.model = provider.model
        self.events = []

    async def structured(self, **kwargs):
        key = hashlib.sha256(json.dumps(kwargs, sort_keys=True).encode()).hexdigest()
        try:
            raw, metrics = await self.provider.structured(**kwargs)
        except Exception as error:
            self.events.append(
                {
                    "request_key": key,
                    "operation": kwargs["name"],
                    "error_type": type(error).__name__,
                    "metrics": getattr(error, "metrics", None),
                }
            )
            self.save()
            raise
        self.events.append({"request_key": key, "operation": kwargs["name"], "metrics": metrics})
        self.save()
        return raw, metrics

    def save(self):
        metrics = [e["metrics"] for e in self.events if e.get("metrics")]
        warnings = [
            e
            for e in self.events
            if e.get("metrics")
            and (e["metrics"].get("output_tokens") or 0)
            > max(4096, 2 * (e["metrics"].get("input_tokens") or 0))
        ]
        write(
            self.run / "usage.json",
            {
                "requests_returned": len(self.events),
                "input_tokens": sum(m.get("input_tokens") or 0 for m in metrics),
                "output_tokens": sum(m.get("output_tokens") or 0 for m in metrics),
                "cached_input_tokens": sum(m.get("cache_hit_tokens") or 0 for m in metrics),
                "warnings": warnings,
                "events": self.events,
                "note": "Observed Responses usage; transport attempts without a response "
                "may not be metered. "
                "Warnings flag unusually long answers; no strict total-token cap.",
            },
        )


async def run(args):
    args.run.mkdir(parents=True, exist_ok=False)
    args.output.mkdir(parents=True, exist_ok=False)
    manifest = json.loads(args.manifest.read_text())
    write(args.run / "manifest.json", manifest)
    client = StructuredProvider.from_env(concurrency=8)
    meter = MeteredProvider(client, args.run)
    outcomes = list(manifest["reused_or_not_applicable"])
    running = set()
    slots = asyncio.Semaphore(4)

    def save(state):
        write(
            args.run / "status.json",
            {
                "state": state,
                "total_documents": manifest["total_documents"],
                "finished": outcomes,
                "running": sorted(running),
            },
        )

    async def one(entry):
        async with slots:
            if (args.run / "STOP").exists():
                return
            identity = entry["document_id"]
            running.add(identity)
            save("running")
            output = args.output / identity.replace(":", "_")
            try:
                report = await refine_saved(
                    Path(entry["source"]), output, meter, heading_mode=args.heading_mode
                )
                outcomes.append(
                    {
                        "document_id": identity,
                        "state": "complete",
                        "output": str(output),
                        "requests": len(report["requests"]),
                        "changes": len(report["changes"]),
                    }
                )
            except Exception as error:
                outcomes.append(
                    {
                        "document_id": identity,
                        "state": "failed",
                        "error_type": type(error).__name__,
                        "output": str(output) + ".partial",
                    }
                )
            finally:
                running.remove(identity)
                save("running")

    try:
        save("running")
        await asyncio.gather(*(one(e) for e in manifest["files"]))
        save(
            "stopped"
            if (args.run / "STOP").exists()
            else "complete_with_failures"
            if any(e["state"] == "failed" for e in outcomes)
            else "complete"
        )
        meter.save()
    finally:
        await client.close()


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("manifest", type=Path)
    p.add_argument("run", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--heading-mode", choices=["batched", "whole-document"], default="batched")
    asyncio.run(run(p.parse_args()))
