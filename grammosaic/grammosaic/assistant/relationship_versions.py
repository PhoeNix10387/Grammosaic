"""Current owned additive relationship views; preserve original facts and identities."""

from grammosaic.modeling.methods.additive_contracts import CONTRACT, ResultView

ADDITIVE_CONTRACT = CONTRACT
RELATIONSHIP_CONTRACTS = frozenset((CONTRACT,))
RESULT_VIEW_MODELS = {"relationship-result-view-v3": ResultView}
RESULT_VIEW_VERSIONS = frozenset(RESULT_VIEW_MODELS)


def contrast_names(value):
    return [f"/contrasts/{index}" for index in range(len(value["contrasts"]))]


def parse_result_view(value):
    if value.get("version") not in RESULT_VIEW_VERSIONS:
        raise ValueError("Unsupported relationship result view version")
    return ResultView.model_validate(value, strict=True)
