import json
import sqlite3
from unittest.mock import patch

import pytest

from research_literature.preparation.chunk_assets import write_shard
from research_literature.preparation.prose_blocks import prose_blocks
from research_literature.reading.chunks import ChunkReader
from tests.test_chunking import sample


def shard(tmp_path, count=103):
    units = sample([("text", f"Source paragraph {i}: ŋa.") for i in range(count)])
    path = tmp_path / "chunks.sqlite"
    write_shard(path, {"asset": {"document_id": "doc"}}, units, prose_blocks(units))
    return ChunkReader(path), units


def test_contents_pages_decode_only_requested_units_and_keep_source_order(tmp_path):
    reader, units = shard(tmp_path)
    try:
        with patch("research_literature.reading.chunks.json.loads", wraps=json.loads) as decode:
            page = reader.contents(offset=40, limit=17)
            assert decode.call_count == 17
        assert page == {"total": 103, "offset": 40, "units": units[40:57], "next_offset": 57}
        collected, offset = [], 0
        while offset is not None:
            page = reader.contents(offset=offset, limit=17)
            collected.extend(page["units"])
            offset = page["next_offset"]
        assert collected == units
        assert reader.contents(offset=103)["units"] == []
        assert reader.contents(offset=999)["next_offset"] is None
    finally:
        reader.close()


@pytest.mark.parametrize("index,neighbors", [(0, [1]), (51, [50, 52]), (102, [101])])
def test_neighbors_decode_only_hit_and_adjacent_units_with_exact_quotes(tmp_path, index, neighbors):
    reader, units = shard(tmp_path)
    try:
        with patch("research_literature.reading.chunks.json.loads", wraps=json.loads) as decode:
            context = reader.unit_context(units[index]["id"])
            assert decode.call_count == 1 + len(neighbors)
        assert context["hit"] == units[index]
        assert context["adjacent_blocks"] == [
            {**units[i], "direction": "previous" if i < index else "next"} for i in neighbors
        ]
        unit = context["hit"]
        quote = reader.quote(unit["id"], 0, len(unit["text"]), unit["text_sha256"])
        assert quote["text"] == unit["text"]
        assert quote["anchor"] == unit["anchor"]
        assert quote["fragments"][0]["content_path"] == unit["segments"][0]["path"]
        with pytest.raises(KeyError):
            reader.unit_context("missing")
    finally:
        reader.close()


def test_writer_persists_document_order_when_input_is_reordered(tmp_path):
    units = sample([("text", f"Paragraph {i}.") for i in range(4)])
    path = tmp_path / "reordered.sqlite"
    write_shard(path, {"asset": {"document_id": "doc"}}, units[::-1], prose_blocks(units))
    reader = ChunkReader(path)
    try:
        assert reader.contents()["units"] == units
        with sqlite3.connect(path) as db:
            # A removed row must not make rowid-neighbor seeks skip source context.
            db.execute("DELETE FROM units WHERE id=?", (units[1]["id"],))
        assert reader.unit_context(units[2]["id"])["adjacent_blocks"] == [
            {**units[0], "direction": "previous"},
            {**units[3], "direction": "next"},
        ]
    finally:
        reader.close()


def test_prose_neighbor_direction_survives_intervening_objects_and_stops_at_boundary(tmp_path):
    units = sample(
        [
            ("text", "one " * 450),
            ("table", "Observation counts"),
            ("text", "two " * 450),
            ("page_footnote", "Editorial note"),
            ("text", "end " * 450),
            ("paragraph_title", "New section"),
            ("text", "Another section."),
        ]
    )
    blocks = prose_blocks(units)
    path = tmp_path / "interleaved.sqlite"
    write_shard(path, {"asset": {"document_id": "doc"}}, units, blocks)
    reader = ChunkReader(path)
    try:
        before, hit, after, _ = [block for block in blocks if block["role"] == "body"]
        assert before["id"] != hit["previous_id"] and after["id"] != hit["next_id"]
        assert reader.context(hit["id"], adjacent=True)["adjacent_blocks"] == [
            {**before, "direction": "previous"},
            {**after, "direction": "next"},
        ]
        assert reader.context(after["id"], adjacent=True)["adjacent_blocks"] == [
            {**hit, "direction": "previous"}
        ]
        assert reader.context(blocks[-2]["id"])["hit"]["navigation"] == "heading"
    finally:
        reader.close()


@pytest.mark.parametrize("arguments", [{"offset": -1}, {"limit": 0}, {"limit": -2}])
def test_contents_rejects_unbounded_or_backward_pages(tmp_path, arguments):
    reader, _ = shard(tmp_path, 1)
    try:
        with pytest.raises(ValueError):
            reader.contents(**arguments)
    finally:
        reader.close()
