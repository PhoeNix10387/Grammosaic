"""Provider-independent request sizes, usage readings and model errors."""

import json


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


def model_input_metrics(input, tools=None, schema=None):
    """Measure application JSON without altering the request or deciding whether to send."""
    parts = {"input": input, "tools": tools, "schema": schema}
    metrics = {
        key + "_characters": len(json.dumps(value, ensure_ascii=False, separators=(",", ":")))
        for key, value in parts.items()
    }
    # Count the fixed keys and punctuation without constructing a second full payload.
    punctuation = len("{}") + len(parts) - 1 + sum(len(f'"{key}":') for key in parts)
    metrics["request_characters"] = sum(metrics.values()) + punctuation
    return metrics
