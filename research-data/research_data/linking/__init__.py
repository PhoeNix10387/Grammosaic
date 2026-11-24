"""Public readers for the three prepared cross-source associations."""

from .geographic_areas import open_geographic_areas
from .language_references import open_language_references
from .language_society import open_language_society

__all__ = ["open_geographic_areas", "open_language_references", "open_language_society"]
