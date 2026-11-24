"""Task-specific query instructions reuse weights without changing encoder defaults."""

import pytest
from research_literature.search.profile import PROFILE
from research_literature.search.qwen import QwenEncoder

from grammosaic.assistant.variables.retrieval_profile import VARIABLE_INSTRUCTION


def test_query_instruction_override_is_local_to_each_call():
    encoder = QwenEncoder.__new__(QwenEncoder)
    encoder.profile = PROFILE
    encoder.instruction = VARIABLE_INSTRUCTION
    encoder.documents = lambda texts: texts

    before = encoder.encode("possession")
    literature = encoder.encode("possession", instruction=PROFILE["instruction"])
    after = encoder.encode("possession")

    assert before == after == f"Instruct: {VARIABLE_INSTRUCTION}\nQuery: possession"
    assert literature == f"Instruct: {PROFILE['instruction']}\nQuery: possession"
    assert encoder.instruction == VARIABLE_INSTRUCTION


@pytest.mark.parametrize("instruction", [None, PROFILE["instruction"]])
def test_query_instruction_override_preserves_empty_query_validation(instruction):
    encoder = QwenEncoder.__new__(QwenEncoder)
    encoder.profile = PROFILE
    with pytest.raises(ValueError, match="Empty query"):
        encoder.encode("  ", instruction=instruction)
