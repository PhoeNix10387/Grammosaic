"""Task-specific instructions and shared model failure boundaries."""

from contextlib import nullcontext
from types import SimpleNamespace

import numpy as np
import pytest

from research_literature.errors import RetrievalDeviceError, SemanticRetrievalUnavailable
from research_literature.search.profile import PROFILE
from research_literature.search.qwen import QwenEncoder, _device_memory, _verify_transfer

VARIABLE_INSTRUCTION = "Retrieve variable definitions."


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


@pytest.mark.parametrize("corrupt", [False, True])
def test_transfer_check_detects_a_single_changed_bit(corrupt):
    def tensor(sample):
        received = sample.copy()
        if corrupt:
            received[-1] ^= 1
        return SimpleNamespace(
            to=lambda device: SimpleNamespace(
                cpu=lambda: SimpleNamespace(numpy=lambda: received)
            )
        )

    torch = SimpleNamespace(from_numpy=tensor, OutOfMemoryError=MemoryError)
    if corrupt:
        with pytest.raises(RetrievalDeviceError, match="transfer mismatch"):
            _verify_transfer(torch)
    else:
        _verify_transfer(torch)


@pytest.mark.parametrize("bad_vector", [[np.nan, 1], [0, 0], [1, 1]])
def test_bad_embedding_is_a_retrieval_outage(bad_vector):
    encoder = QwenEncoder.__new__(QwenEncoder)
    encoder.reranker = False
    encoder._batch = lambda texts: {}
    hidden = np.ones((1, 1, 2)).view(type("Hidden", (np.ndarray,), {"float": lambda x: x}))
    encoder.model = lambda **kw: SimpleNamespace(last_hidden_state=hidden)
    result = SimpleNamespace(cpu=lambda: SimpleNamespace(numpy=lambda: np.array([bad_vector])))
    encoder.torch = SimpleNamespace(
        OutOfMemoryError=MemoryError,
        inference_mode=nullcontext,
        nn=SimpleNamespace(functional=SimpleNamespace(normalize=lambda *a, **kw: result)),
    )
    with pytest.raises(SemanticRetrievalUnavailable, match="invalid vector"):
        encoder.documents(["Language"])


def test_out_of_memory_is_recoverable_but_other_errors_stay_visible():
    class OutOfMemoryError(RuntimeError):
        pass

    torch = SimpleNamespace(OutOfMemoryError=OutOfMemoryError)
    with pytest.raises(SemanticRetrievalUnavailable, match="memory"), _device_memory(torch):
        raise OutOfMemoryError("device full")
    with pytest.raises(RuntimeError, match="incompatible weights"), _device_memory(torch):
        raise RuntimeError("incompatible weights")
