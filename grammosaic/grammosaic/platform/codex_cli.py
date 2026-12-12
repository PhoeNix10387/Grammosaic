"""Run a branch-scoped Sol conversation or a single blind evaluation over Codex CLI."""

import asyncio
import json
import os
import shutil
import signal
import tempfile
from hashlib import sha256
from pathlib import Path
from uuid import UUID, uuid4

from grammosaic.config import ResourceConfig
from grammosaic.platform.codex_session import CodexSession, codex_failure_code
from grammosaic.platform.deepseek import DeepSeekResponseError, check_model_input

MODEL = "gpt-6.2-sol"
ACTION_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "text": {"type": "string"},
        "calls": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "properties": {"name": {"type": "string"}, "arguments": {"type": "string"}},
                "required": ["name", "arguments"],
            },
        },
    },
    "required": ["text", "calls"],
}

OPENING_ACTION_SCHEMA = {
    **ACTION_SCHEMA,
    "properties": {
        **ACTION_SCHEMA["properties"],
        "work_intent": {"type": ["string", "null"]},
    },
    "required": [*ACTION_SCHEMA["required"], "work_intent"],
}

_ACTION_INSTRUCTIONS = (
    "Return one step for Grammosaic. Interpret the supplied Responses input in order. "
    "Request tools only by returning their exact available function names in calls, "
    "with arguments encoded as a JSON object string. Only Grammosaic executes tools. "
    "When requesting tools, set text to an empty string. For a direct answer, use "
    "text and an empty calls list. Follow the supplied instructions about finish."
)
_OPENING_INSTRUCTIONS = (
    "If the supplied evidence answers this request, answer directly; use null for work_intent "
    "on a direct or finish-only reply. When tool work is needed, accompany the first operation "
    "with work_intent: one plain sentence in the researcher's language saying what they will "
    "be able to see or decide. Keep it to the requested deliverable, without internal steps, "
    "assumed findings or optional extensions."
)
_CATALOG_INSTRUCTIONS = (
    "The tools array initializes the allowed catalog for action steps. Later tools objects "
    "update it: install or replace each definition in upsert by function name, and remove "
    "the names in remove. A null tools value leaves availability unchanged. "
    "Research state changes update the named paths in the current workbench view. Removing a path "
    "from the view does not revoke a scientific finding. Apply expert requirements at their stated scope. "
    "A tool receipt's call_position identifies its call in your immediately preceding batch."
)


def _tool_fingerprints(tools):
    return {
        tool["name"]: sha256(json.dumps(
            tool, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode()).hexdigest()
        for tool in tools or ()
        if tool.get("type") == "function"
    }


def cli_environment(codex_home=None):
    """Allow CLI login and networking without exposing application API credentials."""
    # Standalone evaluations have no workbench config. Keep them in the test store.
    target = codex_home if codex_home is not None else ResourceConfig(cli_scope="test").codex_home
    home = Path(target).resolve()
    if home.is_relative_to((Path.home() / ".codex").resolve()):
        raise ValueError("Grammosaic CLI state must be outside the personal Codex home")
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    env = {
        key: os.environ[key]
        for key in ("HOME", "PATH", "LANG", "LC_ALL", "XDG_CONFIG_HOME",
                    "https_proxy", "HTTPS_PROXY", "http_proxy", "HTTP_PROXY", "NO_PROXY", "no_proxy")
        if key in os.environ
    }
    env["CODEX_HOME"] = str(home)
    return env


class CodexSol:
    activity_source = "surrogate"
    persistent = False

    def __init__(self, *, codex_home=None):
        self.codex_home = codex_home
        self.executable = shutil.which("codex")
        self.available = bool(self.executable)

    async def close(self):
        pass

    def _request_tools(self, tools, schema):
        return tools

    def _instructions(self, schema):
        if schema is not None:
            return "Return the structured result requested by the supplied messages. Match the output schema."
        return _ACTION_INSTRUCTIONS

    def _save_response(self, transport, tools, schema):
        pass

    async def respond(
        self, *, owner_id, input, tools=None, schema=None, name="research_step",
        thinking="disabled", timeout=300, max_output_tokens=8192,
    ):
        if not self.executable:
            raise DeepSeekResponseError("Codex CLI not installed", code="model_unavailable")
        request_tools = self._request_tools(tools, schema)
        dimensions = check_model_input(input, request_tools, schema)
        tool_step = schema is None
        opening = tool_step and name == "research_opening"
        instructions = self._instructions(schema)
        if isinstance(request_tools, dict) and request_tools.get("restore"):
            instructions += " Restore re-enables the named tools with their earlier definitions."
        if opening:
            instructions += " " + _OPENING_INSTRUCTIONS
        prompt = instructions + "\n\nGrammosaic request:\n" + json.dumps(
            {"input": input, "tools": request_tools}, ensure_ascii=False, separators=(",", ":")
        )
        effort = thinking if thinking in {"low", "medium", "high", "xhigh"} else "low"
        output_schema = schema
        if tool_step:
            output_schema = OPENING_ACTION_SCHEMA if opening else ACTION_SCHEMA
        body, transport = await self._run(prompt, output_schema, effort, timeout)
        metrics = {**dimensions, "model": MODEL, "provider_api": False,
                   **transport}
        self._save_response(transport, tools, schema)
        try:
            output = self._project_response(body, tool_step, tools)
        except DeepSeekResponseError as exc:
            exc.metrics = metrics
            raise
        response = {"status": "completed", "model": MODEL, "output": output}
        if opening and isinstance(intent := body.get("work_intent"), str) and intent.strip():
            response["work_intent"] = intent.strip()
        return response, metrics

    def _project_response(self, body, tool_step, tools):
        output = []
        if tool_step:
            # Saved read recipes spell the same issued function with dots. Keep
            # the original spelling for the journal; the runner binds the call.
            allowed = {
                name
                for tool in (tools or ()) if tool.get("type") == "function"
                for name in (tool["name"], tool["name"].replace("__", "."))
            }
            if not isinstance(body.get("text"), str) or not isinstance(body.get("calls"), list):
                raise DeepSeekResponseError("Invalid Codex action response", code="provider_error")
            for call in body["calls"]:
                if not isinstance(call, dict) or not isinstance(call.get("arguments"), str):
                    raise DeepSeekResponseError("Invalid Codex tool call", code="provider_error")
                if not isinstance(call.get("name"), str) or call["name"] not in allowed:
                    raise DeepSeekResponseError("Codex Sol selected an unavailable tool", code="provider_error")
                output.append({
                    "type": "function_call",
                    "name": call["name"],
                    "arguments": call["arguments"],
                    "call_id": "call_" + uuid4().hex,
                    "status": "completed",
                })
            content = body["text"]
        else:
            content = json.dumps(body, ensure_ascii=False)
        if content:
            output.append({
                "type": "message", "role": "assistant", "status": "completed",
                "content": [{"type": "output_text", "text": content}],
            })
        if not output:
            raise DeepSeekResponseError("Codex Sol returned an empty step", code="provider_error")
        return output

    async def _run(self, prompt, schema, effort, timeout):
        # Keep the process environment independent of application and API credentials.
        env = cli_environment(self.codex_home)
        with tempfile.TemporaryDirectory(prefix="grammosaic-sol-") as folder:
            cwd = Path(folder)
            output_schema = Path(folder) / "schema.json"
            output_schema.write_text(json.dumps(schema))
            args = [
                self.executable, "exec", "-C", str(cwd), "-s", "read-only",
                "--disable", "shell_tool", "--disable", "multi_agent", "--disable", "plugins",
                "--disable", "apps", "--disable", "image_generation", "--disable", "view_image",
                "--disable", "hooks", "--disable", "memories",
                "--enable", "skip_host_skill_discovery", "-c", "project_doc_max_bytes=0",
                "-c", 'approval_policy="never"', "-c", 'web_search="disabled"',
                "-c", f'model_reasoning_effort="{effort}"',
            ]
            args += ["--ignore-user-config", "--ignore-rules", "--skip-git-repo-check",
                     "-m", MODEL, "--output-schema", str(output_schema), "--json"]
            args.extend(["--ephemeral", "-"])
            process = await asyncio.create_subprocess_exec(
                *args, cwd=cwd, env=env, start_new_session=True, stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            )
            try:
                stdout, stderr = await asyncio.wait_for(process.communicate(prompt.encode()), timeout)
            except (TimeoutError, asyncio.CancelledError) as exc:
                if process.returncode is None:
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                await process.wait()
                if isinstance(exc, asyncio.CancelledError):
                    raise
                raise DeepSeekResponseError("Codex Sol timed out", code="provider_timeout") from exc
        body, actual_thread, usage = _read_turn(stdout, stderr, process.returncode, None)
        return body, {
            "codex_thread_id": actual_thread, "codex_resumed": False,
            "codex_thread_usage": usage,
        }


def _read_turn(stdout, stderr, returncode, expected_thread):
    thread_id = None
    message = None
    usage = None
    errors = []
    try:
        for line in stdout.splitlines():
            event = json.loads(line)
            kind = event.get("type")
            if kind == "thread.started":
                thread_id = str(UUID(event["thread_id"]))
            elif kind == "turn.completed":
                usage = event.get("usage") or {}
            elif kind == "item.completed":
                item = event["item"]
                if item["type"] == "agent_message":
                    message = item["text"]
                elif item["type"] not in {"reasoning", "error", "context_compaction", "contextCompaction"}:
                    raise DeepSeekResponseError("Unexpected Codex native action", code="provider_error")
            elif kind in {"turn.failed", "error"}:
                errors.append(str(event.get("error") or event.get("message") or ""))
        if returncode or usage is None:
            diagnostic = " ".join(errors) + stderr.decode(errors="replace")
            code = codex_failure_code(diagnostic, resuming=bool(expected_thread))
            raise DeepSeekResponseError("Codex Sol did not complete the step", code=code)
        if not thread_id or (expected_thread and thread_id != expected_thread):
            raise DeepSeekResponseError("Codex returned an unexpected thread identity", code="provider_error")
        body = json.loads(message)
        if not isinstance(body, dict):
            raise ValueError("expected a structured reply")
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise DeepSeekResponseError("Invalid Codex step response", code="provider_error") from exc
    return body, thread_id, usage


class ContinuousCodexSol(CodexSol):
    persistent = True

    def __init__(self, *, codex_home=None):
        super().__init__(codex_home=codex_home)
        self.session = CodexSession()
        self.on_progress = None

    async def close(self):
        await self.session.close()

    async def _run(self, prompt, schema, effort, timeout):
        expected = self._get_thread()
        try:
            return await self.session.step(
                self.executable, self.binding.cwd, cli_environment(self.codex_home), MODEL, expected,
                prompt, schema, effort, timeout, on_progress=self.on_progress,
            )
        except TimeoutError as exc:
            await self._close_failed_step()
            raise DeepSeekResponseError("Codex Sol timed out", code="provider_timeout",
                                        metrics=self.failure_metrics()) from exc
        except (ValueError, KeyError, AttributeError, TypeError, OSError) as exc:
            await self._close_failed_step()
            raise DeepSeekResponseError("Invalid Codex session response", code="provider_error",
                                        metrics=self.failure_metrics()) from exc
        except (DeepSeekResponseError, asyncio.CancelledError) as exc:
            exc.metrics = self.failure_metrics()
            await self._close_failed_step()
            raise

    async def _close_failed_step(self):
        # Once sent, a failed turn may have changed the CLI context or its tool menu.
        receipt = self.failure_metrics()
        if receipt.get("codex_thread_id") and not receipt.get("codex_not_sent"):
            self.binding.save(receipt["codex_thread_id"], tool_catalog={})
            self.thread_id = receipt["codex_thread_id"]
            self.tool_catalog = {}
        await self.close()

    def failure_metrics(self):
        return dict(getattr(self.session, "receipt", {"codex_usage_incomplete": True}))

    def bind_research_thread(self, binding):
        self.binding = binding
        self.claimed = False
        self.thread_id = None
        self.prompt_state = {}
        self.tool_catalog = None

    def _get_thread(self):
        if not hasattr(self, "binding"):
            raise RuntimeError("Continuous Sol requires a research task binding")
        if not self.claimed:
            self.thread_id = self.binding.claim()
            self.prompt_state = self.binding.prompt_state
            self.tool_catalog = self.binding.tool_catalog
            self.claimed = True
        return self.thread_id

    def open_prompt_state(self) -> dict:
        self._get_thread()
        return dict(self.prompt_state)

    async def release_for_interjection(self):
        self._get_thread()
        await self.close()
        self.binding.lending(True)

    def refresh_after_interjection(self):
        cursor = self.binding.lending(False)
        if cursor is None:
            return None
        self.thread_id = cursor.get("thread_id")
        self.prompt_state = cursor.get("prompt_state") or {}
        self.tool_catalog = cursor.get("tool_catalog")
        return dict(self.prompt_state)

    def restart_missing_thread(self):
        if not self._get_thread():
            return False
        self.thread_id = None
        self.prompt_state = {}
        self.tool_catalog = None
        return True

    def save_prompt_state(self, state: dict) -> None:
        thread_id = self._get_thread()
        if thread_id and state != self.prompt_state:
            self.binding.save(thread_id, prompt_state=state)
            self.prompt_state = dict(state)

    def project_tools(self, tools, *, schema=None):
        return self._request_tools(tools, schema)

    def _request_tools(self, tools, schema):
        self._get_thread()
        if schema is not None:
            return None
        if not self.tool_catalog:
            return list(tools or ())
        current = _tool_fingerprints(tools)
        known = self.tool_catalog["definitions"]
        available = set(self.tool_catalog["available"])
        upsert = [
            tool for tool in tools or ()
            if tool.get("type") == "function" and known.get(tool["name"]) != current[tool["name"]]
        ]
        restore = sorted(
            name for name in current.keys() - available if known.get(name) == current[name]
        )
        remove = sorted(available - current.keys())
        if upsert or restore or remove:
            return {"upsert": upsert, "remove": remove, **({"restore": restore} if restore else {})}
        return None

    def _instructions(self, schema):
        if schema is None:
            if not self.tool_catalog:
                return _ACTION_INSTRUCTIONS + " " + _CATALOG_INSTRUCTIONS
            return "Continue the Grammosaic action protocol with this request."
        return super()._instructions(schema)

    def _save_response(self, transport, tools, schema):
        thread_id = transport["codex_thread_id"]
        catalog = self.tool_catalog
        if transport.get("codex_context_compacted"):
            # The CLI summary need not retain any previously supplied definition.
            catalog = {}
        elif schema is None:
            active = _tool_fingerprints(tools)
            known = (catalog or {}).get("definitions", {})
            catalog = {"definitions": {**known, **active}, "available": sorted(active)}
        if thread_id != self.thread_id or catalog != self.tool_catalog:
            self.binding.save(thread_id, tool_catalog=catalog)
            self.thread_id = thread_id
            self.tool_catalog = catalog
