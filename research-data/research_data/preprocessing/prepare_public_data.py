"""Download pinned public sources and build an installation in an empty directory."""

import argparse
import gzip
import hashlib
import importlib
import json
import shutil
import tarfile
import tempfile
from pathlib import Path
from urllib.request import urlopen

from research_data.linking import geographic_areas, language_references, language_society
from research_data.preprocessing import discovery
from research_data.source_catalog import MEASUREMENT_SOURCES


def build(root, cache):
    sources = json.loads(Path(__file__).with_name("public_sources.json").read_text())
    for name, spec in sources.items():
        revision = spec.get("commit")
        snapshot = "snapshot-" + revision[:12] if revision else spec["version"]
        base = root / "databases" / name
        original = base / "original" / snapshot
        archive_name = "summary.tree.gz" if name == "edge" else "source.tar.gz"
        original.mkdir(parents=True)
        archive = original / archive_name
        if cache:
            shutil.copyfile(cache / name / "original" / snapshot / archive_name, archive)
        else:
            with urlopen(spec["url"], timeout=120) as response, archive.open("wb") as out:
                shutil.copyfileobj(response, out)
        with archive.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != spec["archive_sha256"]:
                raise ValueError(f"{name}: archive checksum mismatch")
        (original / "provenance.json").write_text(json.dumps(spec, indent=2))
        upstream = original / "upstream"
        if name == "edge":
            upstream.mkdir()
            with gzip.open(archive, "rb") as stream, (upstream / "summary.tree").open("wb") as out:
                shutil.copyfileobj(stream, out)
        else:
            with tempfile.TemporaryDirectory(dir=original) as tmp:
                with tarfile.open(archive) as tar:
                    tar.extractall(tmp, filter="data")
                folder, = Path(tmp).iterdir()
                folder.rename(upstream)
        source = upstream / "cldf" if name in {"grambank", "wals", "dplace"} else upstream
        module = importlib.import_module(f"research_data.preprocessing.{name}")
        module.prepare(source, base / "prepared")
        print(f"Prepared {name}", flush=True)
    for name in MEASUREMENT_SOURCES:
        discovery.prepare(name, root=root)
    language_references.prepare(root)
    geographic_areas.prepare(root, seed=0)
    language_society.prepare(root, seed=0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, help="New data directory")
    parser.add_argument("--archive-cache", type=Path, help="Existing databases/ archive tree")
    args = parser.parse_args()
    target = args.destination.resolve()
    if target.exists():
        parser.error("Choose a new destination directory.")
    target.parent.mkdir(parents=True, exist_ok=True)
    # Stored source paths are resolved during preparation. Build at their final location.
    target.mkdir()
    try:
        build(target, args.archive_cache)
    except BaseException:
        shutil.rmtree(target)
        raise


if __name__ == "__main__":
    main()
