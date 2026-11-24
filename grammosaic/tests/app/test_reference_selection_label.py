"""Selection display labels preserve authoritative original object keys."""
from grammosaic.research.objects import ExplorationReference, VisualizationReference


def test_selection_labels_round_trip_without_changing_object_keys():
    references = [
        ExplorationReference(query={"variables": ["grambank:Y1"]}, object_keys=["language:1"], selection_label="Austronesian · 1 种语言"),
        VisualizationReference(visualization_id="view-1", object_keys=["language:1"], selection_label="Austronesian · 1 种语言"),
    ]
    for reference in references:
        restored = type(reference).model_validate(reference.model_dump())
        assert restored.selection_label == "Austronesian · 1 种语言"
        assert restored.object_keys == ["language:1"]
