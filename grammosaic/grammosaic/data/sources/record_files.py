"""Read original cells consistently in file previews and measurement inputs."""

import csv
import io
import json


def text_encoding(data: bytes) -> str:
    return "utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"


def delimited_rows(data: bytes, fmt: str):
    return csv.reader(
        io.StringIO(data.decode(text_encoding(data)), newline=""),
        delimiter="\t" if fmt == "tsv" else ",",
        strict=True,
    )


def _unique_fields(pairs):
    record = dict(pairs)
    if len(record) != len(pairs):
        raise ValueError("JSON records require unique field names")
    return record


def read_record_json(data: bytes):
    return json.loads(data, object_pairs_hook=_unique_fields)
