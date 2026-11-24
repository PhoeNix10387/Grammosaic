"""Versioned measurement search profile, persisted in variable index manifests."""

from research_literature.search.qwen_profile import qwen3_4b_v1

VARIABLE_INSTRUCTION = (
    "Retrieve source measurements that operationalize or directly describe the requested concept. "
    "Use measurement definitions, coding criteria and units to assess relevance. "
    "Distinguish direct measurement from related background discussion."
)
VARIABLE_PROFILE = qwen3_4b_v1("qwen3-4b-measurement-v1", VARIABLE_INSTRUCTION)
