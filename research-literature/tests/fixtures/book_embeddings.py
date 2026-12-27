"""Offline test encoder with one distinguishable coordinate per input."""

import numpy as np

from research_literature.preparation.append_assets import encode_book
from research_literature.search.profile import PROFILE


class BookEncoder:
    profile = PROFILE

    def __init__(self):
        self.texts = []

    def documents(self, texts):
        vectors = np.eye(
            len(texts), self.profile["embedding"]["dimension"], len(self.texts), dtype=np.float32
        )
        self.texts.extend(texts)
        return vectors


def embedded_book(imported, output):
    return encode_book(imported, output, BookEncoder())
