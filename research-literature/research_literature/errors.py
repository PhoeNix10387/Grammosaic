"""Missing literature capabilities are distinct from malformed source content."""


class LiteratureUnavailableError(FileNotFoundError):
    """The requested reading or search asset is not installed."""
