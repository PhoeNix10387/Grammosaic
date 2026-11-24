import asyncio
import json

from research_literature.commands.batch_refine_mineru import MeteredProvider


class FakeProvider:
    model = "DeepSeek-V4.1-Flash"

    async def structured(self, **kwargs):
        return '{"result": {}}', {
            "input_tokens": 500,
            "output_tokens": 6000,
            "cache_hit_tokens": 100,
        }


def test_usage_warning_records_real_usage_without_a_hard_cap(tmp_path):
    meter = MeteredProvider(FakeProvider(), tmp_path)
    raw, metrics = asyncio.run(meter.structured(name="title_leveling"))
    assert raw == '{"result": {}}'
    assert metrics["output_tokens"] == 6000
    usage = json.loads((tmp_path / "usage.json").read_text())
    assert usage["input_tokens"] == 500
    assert usage["output_tokens"] == 6000
    assert usage["cached_input_tokens"] == 100
    assert len(usage["warnings"]) == 1


def test_recovery_replays_only_matching_validated_responses(tmp_path):
    from research_literature.commands.recover_refinement import ReplayProvider

    meter = MeteredProvider(FakeProvider(), tmp_path)
    record = {
        "operation": "title_leveling",
        "prompt": "titles",
        "schema": {},
        "validated": True,
        "response": '{"result": {"0": 2}}',
        "metrics": {"input_tokens": 12, "output_tokens": 4},
    }
    provider = ReplayProvider([record], meter)
    kwargs = {"name": "title_leveling", "messages": [{"content": "titles"}], "schema": {}}
    raw, metrics = asyncio.run(provider.structured(**kwargs))
    assert raw == record["response"] and metrics["replayed"]
    assert not meter.events
    record["validated"] = False
    asyncio.run(provider.structured(**kwargs))
    assert len(meter.events) == 1
