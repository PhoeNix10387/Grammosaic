"""CLI accounting fields shared by receipt collection, totals and withdrawal."""

USAGE_FIELDS = {
    "inputTokens": "input_tokens", "cachedInputTokens": "cached_input_tokens",
    "cacheWriteInputTokens": "cache_write_input_tokens", "outputTokens": "output_tokens",
    "reasoningOutputTokens": "reasoning_output_tokens",
}
CODEX_FIELDS = ("input_tokens", "cached_input_tokens", "output_tokens")


def is_codex_receipt(metrics):
    return any(key in metrics for key in (
        "codex_thread_id", "codex_thread_usage", "codex_usage_incomplete", "codex_not_sent",
    ))
