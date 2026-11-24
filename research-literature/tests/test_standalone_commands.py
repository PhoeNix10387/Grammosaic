"""Standalone command contracts: no production stores or live model calls."""

import asyncio
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

from research_literature.commands.recover_refinement import ReplayProvider
from research_literature.preparation.provider import StructuredProvider


def test_all_command_help_is_offline():
    commands = Path(__file__).parents[1] / "research_literature" / "commands"
    env = {k: v for k, v in os.environ.items() if not k.startswith("RESEARCH_LITERATURE_")}
    for command in commands.glob("*.py"):
        if "__main__" not in command.read_text():
            continue
        result = subprocess.run(
            [sys.executable, "-m", "research_literature.commands." + command.stem, "--help"],
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert result.returncode == 0, (command.name, result.stderr)


def test_provider_strict_schema_and_metrics():
    calls = []

    async def create(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(
            status="completed",
            output_text='{"result": []}',
            id="test",
            usage=SimpleNamespace(
                input_tokens=10,
                output_tokens=3,
                input_tokens_details=SimpleNamespace(cached_tokens=4),
            ),
        )

    provider = StructuredProvider(
        model="test",
        api_key="test",
        client=SimpleNamespace(responses=SimpleNamespace(create=create)),
    )
    raw, metrics = asyncio.run(
        provider.structured(
            owner_id="test", name="operation", messages=[], schema={"type": "object"}
        )
    )
    assert raw == '{"result": []}'
    assert calls[0]["text"]["format"]["strict"] is True
    assert calls[0]["reasoning"] == {"effort": "none"}
    assert metrics["cache_hit_tokens"] == 4


def test_validated_replay_never_calls_fallback():
    class Fallback:
        model = "test"

        async def structured(self, **kwargs):
            raise AssertionError("Replay must not make a paid request")

    record = {
        "validated": True,
        "operation": "test",
        "prompt": "prompt",
        "schema": {},
        "response": "{}",
        "metrics": {},
    }
    provider = ReplayProvider([record], Fallback())
    raw, metrics = asyncio.run(
        provider.structured(name="test", messages=[{"content": "prompt"}], schema={})
    )
    assert raw == "{}" and metrics["replayed"] is True
