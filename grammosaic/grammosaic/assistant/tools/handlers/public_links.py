"""Classify public link hints without fetching or claiming their contents."""

from pathlib import PurePosixPath
from urllib.parse import unquote, urlsplit

from grammosaic.data.sources.record_files import DELIMITED_FORMATS

DATA_FORMATS = {
    "text/csv": ".csv",
    "application/csv": ".csv",
    "text/tab-separated-values": ".tsv",
    "application/json": ".json",
    "application/ld+json": ".json",
    "application/zip": ".zip",
    "application/x-zip-compressed": ".zip",
}
DATA_SUFFIXES = {*DATA_FORMATS.values(), *DELIMITED_FORMATS}


def link_kind(url, filename=""):
    """Use the URL extension, or a repository filename for opaque links."""
    suffix = PurePosixPath(unquote(urlsplit(url).path)).suffix.casefold()
    if not suffix:
        suffix = PurePosixPath(filename).suffix.casefold()
    if suffix in DATA_SUFFIXES:
        return "data_links"
    if suffix in {".pdf", ".htm", ".html"}:
        return "reading_links"
    return "external_links"
