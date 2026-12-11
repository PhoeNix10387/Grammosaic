"""Capabilities of the prepared public source readers, independent of any study or index."""

from typing import Literal, get_args

MeasurementSource = Literal["grambank", "wals", "dplace"]
ObjectSource = Literal[MeasurementSource, "autotyp"]
PublicSource = Literal[MeasurementSource, "glottolog", "autotyp", "edge"]

MEASUREMENT_SOURCES = get_args(MeasurementSource)
# Association readers expose source objects in this established sequence.
OBJECT_SOURCES = tuple(
    sorted(get_args(ObjectSource), key=lambda name: (name not in MEASUREMENT_SOURCES, name))
)
PUBLIC_SOURCES = get_args(PublicSource)


def source_directory():
    """Raw source tables, measurement definitions/search and cross-source object lookup."""
    return [
        {
            "source": source,
            "raw_tables": True,
            "measurement_discovery": source in MEASUREMENT_SOURCES,
            "object_lookup": source in OBJECT_SOURCES,
        }
        for source in PUBLIC_SOURCES
    ]
