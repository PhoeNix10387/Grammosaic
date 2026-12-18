"""Shared optional source preparation for real-data checks."""

from pathlib import Path

import pytest
from research_data.preprocessing.dplace import prepare
from snapshot_paths import original_source


@pytest.fixture(scope="session")
def real_prepared(tmp_path_factory):
    location = original_source("dplace")
    if not location:
        pytest.skip(
            "Set RESEARCH_DATA_DPLACE_SOURCE to verify the full source snapshot"
        )
    source = Path(location)
    if source.is_dir():
        source /= "StructureDataset-metadata.json"
    output = tmp_path_factory.mktemp("dplace") / "prepared"
    prepare(source, output)
    return source, output
