"""Read original comma- and tab-delimited records without changing global CSV limits."""

import csv
import re

# Consume one complete field. Quoted newlines belong to that field. Doubled
# quotes cannot end it. Possessive repeats keep malformed long fields linear.
_FIELD = {
    separator: re.compile(
        rf'(?:"((?:[^"]++|"")*+)"|((?!")[^{separator}\r\n]*+))({separator}|\r\n?|\n|\Z)'
    )
    for separator in (",", "\t")
}


def _wide_rows(text, separator):
    start = 0
    row = []
    while start < len(text) or row:  # A trailing comma introduces an empty last field.
        field = _FIELD[separator].match(text, start)
        if field is None:
            raise csv.Error("invalid quoted field in CSV")
        value = field[2] if field[1] is None else field[1].replace('""', '"')
        if row or field[2] != "" or field[3] == separator:
            row.append(value)
        if field[3] != separator:
            yield row
            row = []
        start = field.end()


def csv_records(stream, *, separator=","):
    """Parse a seekable result file, including long JSON arrays in a single cell."""
    reader = csv.reader(stream, delimiter=separator, strict=True)
    completed_lines = 0
    try:
        for row in reader:
            completed_lines = reader.line_num
            yield row
    except csv.Error as error:
        if "field larger than field limit" not in str(error):
            raise
        # Only a wide field needs the fallback. Start at the last *record*
        # boundary, even if the oversized field spanned several physical lines.
        stream.seek(0)
        for _ in range(completed_lines):
            stream.readline()
        yield from _wide_rows(stream.read(), separator)
