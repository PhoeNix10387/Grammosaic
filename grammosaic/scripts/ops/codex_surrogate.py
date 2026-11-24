"""Temporary model transport for an explicitly requested internal release."""

import asyncio
import json
import os
import shutil
import tempfile
from pathlib import Path
from uuid import uuid4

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


class CodexSol:
    activity_source = "surrogate"

    def __init__(self):
        self.executable = shutil.which("codex")
        self.available = bool(self.executable)

    async def close(self):
        pass

    async def respond(
        self, *, owner_id, input, tools=None, schema=None, name="research_step",
        thinking="disabled", timeout=300, max_output_tokens=8192,
    ):
        if not self.executable:
            raise DeepSeekResponseError("Codex CLI not installed", code="model_unavailable")
        dimensions = check_model_input(input, tools, schema)
        tool_step = schema is None
        instruction = (
            'Return one step for Grammosaic. Interpret the supplied Responses input in order, '
            'including the original system instructions and preceding tool results. '
            'Request tools only by returning their exact supplied function names in calls, '
            'with arguments encoded as a JSON object string. Only Grammosaic executes tools. '
            'When requesting tools, set text to an empty string. For a direct answer, use '
            'text and an empty calls list. Follow the supplied instructions about finish.'
            if tool_step
            else 'Return the structured result requested by the supplied messages. Match the output schema.'
        )
        prompt = instruction + "\n\nGrammosaic request:\n" + json.dumps(
            {"input": input, "tools": tools}, ensure_ascii=False
        )
        effort = thinking if thinking in {"low", "medium", "high", "xhigh"} else "low"
        # Use the existing CLI login. The model process receives no app/API credentials.
        env = {
            key: os.environ[key]
            for key in ("HOME", "PATH", "LANG", "LC_ALL", "CODEX_HOME", "XDG_CONFIG_HOME")
            if key in os.environ
        }
        with tempfile.TemporaryDirectory(prefix="grammosaic-sol-") as folder:
            output_schema = Path(folder) / "schema.json"
            output_schema.write_text(json.dumps(ACTION_SCHEMA if tool_step else schema))
            last_message = Path(folder) / "last.json"
            args = [
                self.executable, "exec", "--ephemeral", "--ignore-user-config", "--ignore-rules",
                "--skip-git-repo-check", "-C", folder, "-s", "read-only", "-m", MODEL,
                "--disable", "shell_tool", "--disable", "multi_agent",
                "--disable", "apps", "--disable", "image_generation",
                "-c", 'web_search="disabled"', "-c", f'model_reasoning_effort="{effort}"',
                "--output-schema", str(output_schema), "-o", str(last_message), "-",
            ]
            process = await asyncio.create_subprocess_exec(
                *args, env=env, stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
            )
            try:
                await asyncio.wait_for(process.communicate(prompt.encode()), timeout)
            except (TimeoutError, asyncio.CancelledError) as exc:
                if process.returncode is None:
                    process.kill()
                await process.wait()
                if isinstance(exc, asyncio.CancelledError):
                    raise
                raise DeepSeekResponseError("Codex Sol timed out", code="provider_timeout") from exc
            if process.returncode or not last_message.is_file():
                raise DeepSeekResponseError("Codex Sol invocation failed", code="provider_error")
            body = json.loads(last_message.read_text())
        output = []
        if tool_step:
            allowed = {tool["name"] for tool in (tools or ()) if tool.get("type") == "function"}
            for call in body["calls"]:
                if call["name"] not in allowed:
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
        return (
            {"status": "completed", "model": MODEL, "output": output},
            {**dimensions, "model": MODEL, "provider_api": False, "usage_available": False},
        )
