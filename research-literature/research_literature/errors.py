"""Missing literature capabilities are distinct from malformed source content."""


class LiteratureDocumentNotFound(KeyError):
    """The supplied identity does not name a selected library document."""


class InvalidQuotation(ValueError):
    """The quotation locator does not match the requested source unit."""


class LiteratureUnavailableError(FileNotFoundError):
    """The requested reading or search asset is not installed."""


class SemanticRetrievalUnavailable(RuntimeError):
    """The installed process cannot run the requested semantic retrieval model."""


class RetrievalDeviceError(SemanticRetrievalUnavailable):
    """A byte-for-byte transfer failed on the shared retrieval device."""
