"""Provider-independent request sizes, usage readings and model errors."""

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

MAX_MODEL_IMAGE_BYTES = 8 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class ModelImage:
    """A host-rendered page or crop, never a model-supplied path or URL."""

    label: str
    png: bytes = field(repr=False)


@dataclass(frozen=True, slots=True)
class IncompleteImages:
    """Only host-issued labels and actionable reasons, never a filesystem error."""

    images: Sequence[ModelImage]
    missing: dict[str, str]


# Resolve the current research's grants at dispatch, outside the journal.
# None checks a previously used grant without requesting another image.
ImageLoader = Callable[[], Sequence[ModelImage] | IncompleteImages | None]


class ModelResponseError(RuntimeError):
    def __init__(
        self,
        message: str = "Model request failed",
        *,
        code: str = "provider_error",
        metrics=None,
        invalid_output: str | None = None,
        response_body: bytes | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.metrics = metrics
        self.invalid_output = invalid_output
        self.response_body = response_body


@dataclass(frozen=True, slots=True)
class ModelInput:
    """One projection for the journal, size readings and the CLI message."""

    tools: list | dict | None
    metrics: dict[str, int]
    content: str

    @classmethod
    def encode(cls, input, tools=None, schema=None):
        def encode(value):
            return json.dumps(value, ensure_ascii=False, separators=(",", ":"))

        messages = encode(input)
        menu = encode(tools)
        content = '{"input":' + messages + ',"tools":' + menu + '}'
        # The schema goes separately to the CLI. The application size includes it.
        size = len(encode(schema))
        return cls(tools, {
            "input_characters": len(messages),
            "tools_characters": len(menu),
            "schema_characters": size,
            "request_characters": len(content) + len(',"schema":') + size,
        }, content)


def model_input_metrics(input, tools=None, schema=None):
    """Measure application JSON without altering the request or deciding whether to send."""
    return ModelInput.encode(input, tools, schema).metrics
