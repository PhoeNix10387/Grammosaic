"""Create an empty, readable library on a new installation."""

import argparse
import json
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from research_literature.commands.paths import default_library
from research_literature.reading.identity import sha256
from research_literature.releases import SCHEMA, describe_installation
from research_literature.search.knowledge_base import catalog_content_sha256


def create_catalog(connection):
    connection.executescript(Path(__file__).with_name("catalog_schema.sql").read_text())


def initialize(destination):
    root = Path(destination).resolve()
    root.parent.mkdir(parents=True, exist_ok=True)
    if root.exists():
        raise FileExistsError(root)
    with tempfile.TemporaryDirectory(dir=root.parent) as temp:
        staging = Path(temp) / "library"
        staging.mkdir()
        folder = staging / "releases/empty"
        folder.mkdir(parents=True)
        catalog = folder / "catalog.sqlite"
        with closing(sqlite3.connect(catalog)) as connection:
            create_catalog(connection)
        descriptor = folder / "manifest.json"
        descriptor.write_text(
            json.dumps(
                {
                    "schema": SCHEMA,
                    "readings": [],
                    "status": "locked",
                    "id": "empty",
                    "empty": True,
                    "catalog_content_sha256": catalog_content_sha256(catalog),
                }
            )
        )
        (staging / "current.json").write_text(
            json.dumps(
                {
                    "release": str(descriptor.relative_to(staging)),
                    "sha256": sha256(descriptor),
                }
            )
        )
        describe_installation(staging)
        staging.rename(root)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", nargs="?", type=Path, default=default_library())
    initialize(parser.parse_args().destination)
