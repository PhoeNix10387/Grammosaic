"""Selected literature search profile for passage indexing and querying."""

from research_literature.search.qwen_profile import qwen3_4b_v1

PROFILE = qwen3_4b_v1(
    "qwen3-4b-v1",
    "Given a research question, retrieve scientific passages that provide relevant "
    "definitions, evidence, or methodological guidance.",
)
