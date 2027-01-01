"""Exercise stored conversations and capture the actual requests with a controlled provider."""

import json

from grammosaic.platform.codex_cli import ContinuousCodexClient
from grammosaic.platform.model_requests import ModelResponseError
from tests.fixtures.assistant.actions import start, task
from tests.fixtures.assistant.native import response


def reading(request):
    [value] = [m["output"] for m in request["input"] if m.get("type") == "function_call_output"]
    assert value["status"] == "ok", value
    return value["data"]


def context(request):
    return request["input"][1]["content"]["research_context"]


class Discussion:
    """Replace only the provider. Tool discovery, dispatch and storage are real."""

    def __init__(self, lab, study=None):
        self.lab = lab
        if study:
            lab.research = {"id": study}
            lab.root = "/api/researches/" + study
        self.requests = []
        self.scope = None
        self.threads = []
        self.steps = []
        self.read = None
        self.compact = self.lose = False
        log = self

        class Recorder(ContinuousCodexClient):
            async def respond(self, **request):
                log.threads.append(self.thread_id)
                if log.lose:
                    log.lose = False
                    raise ModelResponseError("lost thread", code="conversation_not_found")
                if not self.thread_id:
                    self.thread_id = f"isolated-{len(log.threads)}"
                    self.binding.save(self.thread_id)
                log.requests.append(request)
                if log.steps:
                    step = log.steps.pop(0)
                elif log.read:
                    reader = log.read(request)
                    log.read = None
                    step = {
                        "kind": "tool",
                        "name": reader["tool"],
                        "arguments": reader["arguments"],
                    }
                else:
                    step = {"kind": "answer", "text": f"答复编号{len(log.requests)}"}
                scope, log.scope = log.scope, None
                result = response({"step": step}, scope=scope)
                return result, {"codex_context_compacted": log.compact}

            async def close(self):
                pass

        lab.runtime.client_factory = Recorder

    def run(self, row):
        lab = self.lab
        lab.runtime._execute(lab.owner, lab.research["id"], row)
        result = task(lab, row["id"])
        assert result["status"] == "succeeded", result.get("error")
        return row["id"]

    def ask(self, text, *, scope=None, **kwargs):
        self.scope = scope
        return self.run(start(self.lab, text, **kwargs))

    def body(self, index):
        return json.dumps(self.requests[index]["input"], ensure_ascii=False)

    def assert_original(self, run):
        first, second = self.requests[-2:]
        assert "code__artifact" in {item["name"] for item in first["tools"]}
        [reading] = [
            message["output"]
            for message in second["input"]
            if message.get("type") == "function_call_output"
        ]
        assert reading["status"] == "ok", reading
        assert run.id in str(reading)
        assert "g1" in str(reading) and "g2" not in str(reading), reading
