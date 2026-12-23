"""Provider-independent request sizes, usage readings and model errors."""

import json
from dataclasses import dataclass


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
