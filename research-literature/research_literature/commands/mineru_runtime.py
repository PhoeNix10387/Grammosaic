"""Explicit local-engine recovery for a truncated UTF-8 generation boundary."""

import json
import logging
import os
import uuid
from pathlib import Path


def generate_with_utf8_retry(core, body):
    try:
        return core.generate(body)
    except UnicodeDecodeError as error:
        # Only retry an incomplete final codepoint, never discard/replace source characters.
        if error.reason != "unexpected end of data" or error.end != len(error.object):
            raise
        request = json.loads(body)
        limit = request.get("n_predict")
        if isinstance(limit, int) and limit > 0:
            request["n_predict"] = limit + 32
        else:
            request["temperature"] = 0.2
            request["seed"] = 0
        logging.warning(
            "Retrying truncated local VLM output: n_predict=%s; "
            "explicit limit +32 or unlimited generation with temperature=0.2, seed=0",
            limit,
        )
        try:
            return core.generate(json.dumps(request))
        except UnicodeDecodeError as final:
            if final.reason != "unexpected end of data" or final.end != len(final.object):
                raise
            evidence_root = os.environ.get("MINERU_UTF8_EVIDENCE")
            if not evidence_root:
                raise
            evidence = Path(evidence_root) / uuid.uuid4().hex
            evidence.mkdir(parents=True)
            (evidence / "output.bin").write_bytes(final.object)
            (evidence / "request.json").write_text(json.dumps(request))
            (evidence / "limitation.json").write_text(
                json.dumps(
                    {
                        "reason": "local VLM output ended inside a UTF-8 codepoint after retry",
                        "invalid_start": final.start,
                        "invalid_end": final.end,
                        "representation": "valid prefix plus U+FFFD; explicitly truncated",
                        "token_usage": None,
                    }
                )
            )
            logging.warning("Preserved truncated local VLM bytes and request at %s", evidence)
            return {
                "content": final.object[: final.start].decode("utf-8") + "\ufffd",
                "finish_reason": "length",
                "tokens_evaluated": None,
                "tokens_predicted": None,
                "timings": None,
            }


def install_utf8_retry():
    from mineru_llama_cpp.engine import Engine, _timings_from_dict
    from mineru_llama_cpp.types import GenerateResult

    def generate(self, messages, sampling_params=None):
        data = generate_with_utf8_retry(
            self._core, self._build_body(messages, sampling_params, stream=False)
        )
        return GenerateResult(
            content=data["content"],
            finish_reason=data["finish_reason"],
            tokens_evaluated=data["tokens_evaluated"],
            tokens_predicted=data["tokens_predicted"],
            timings=_timings_from_dict(data["timings"]),
        )

    Engine.generate = generate
