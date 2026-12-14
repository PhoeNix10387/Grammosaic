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


MODEL_INPUT_CHARACTER_LIMIT = 1_000_000
MODEL_INPUT_LIMIT_MESSAGE = "出现预期外异常情况，请联系管理员"


def check_model_input(input, tools=None, schema=None):
    """Reject abnormal request growth; never truncate scientific input."""
    parts = {"input": input, "tools": tools, "schema": schema}
    encoded = {
        key: json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        for key, value in parts.items()
    }
    metrics = {key + "_characters": len(value) for key, value in encoded.items()}
    metrics["request_characters"] = len(
        "{" + ",".join(json.dumps(key) + ":" + value for key, value in encoded.items()) + "}"
    )
    metrics["limit_characters"] = MODEL_INPUT_CHARACTER_LIMIT
    if metrics["request_characters"] > MODEL_INPUT_CHARACTER_LIMIT:
        raise ModelResponseError(
            "Model input exceeds character limit", code="model_input_too_large", metrics=metrics
        )
    return metrics
