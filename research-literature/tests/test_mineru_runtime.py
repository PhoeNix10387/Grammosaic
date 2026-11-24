import json

import pytest

from research_literature.commands.mineru_runtime import generate_with_utf8_retry


def test_retry_only_incomplete_final_codepoint():
    class Core:
        calls = []

        def generate(self, body):
            self.calls.append(json.loads(body))
            if len(self.calls) == 1:
                raise UnicodeDecodeError("utf8", b"x\xe4", 1, 2, "unexpected end of data")
            return {"content": "文字"}

    core = Core()
    assert generate_with_utf8_retry(core, '{"n_predict":100}') == {"content": "文字"}
    assert [x["n_predict"] for x in core.calls] == [100, 132]


def test_other_unicode_error_is_not_hidden():
    class Core:
        def generate(self, body):
            raise UnicodeDecodeError("utf8", b"\xff", 0, 1, "invalid start byte")

    with pytest.raises(UnicodeDecodeError):
        generate_with_utf8_retry(Core(), '{"n_predict":100}')


def test_unlimited_generation_gets_one_reproducible_resample():
    class Core:
        calls = []

        def generate(self, body):
            self.calls.append(json.loads(body))
            if len(self.calls) == 1:
                raise UnicodeDecodeError("utf8", b"\xe4", 0, 1, "unexpected end of data")
            return {"content": "文"}

    core = Core()
    assert generate_with_utf8_retry(core, "{}") == {"content": "文"}
    assert core.calls[1] == {"temperature": 0.2, "seed": 0}


def test_repeated_terminal_error_preserves_bytes_and_marks_truncation(tmp_path, monkeypatch):
    monkeypatch.setenv("MINERU_UTF8_EVIDENCE", str(tmp_path))

    class Core:
        def generate(self, body):
            raise UnicodeDecodeError("utf8", b"ok\xe4", 2, 3, "unexpected end of data")

    result = generate_with_utf8_retry(Core(), "{}")
    assert result["content"] == "ok\ufffd"
    assert result["finish_reason"] == "length"
    assert result["tokens_predicted"] is None
    assert next(tmp_path.glob("*/output.bin")).read_bytes() == b"ok\xe4"
