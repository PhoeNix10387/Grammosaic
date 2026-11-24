from grammosaic.assistant.workflows.tool_feedback import _reduction_view


def test_derived_projection_preserves_meaning_and_defers_distinct_member_lists():
    value = {
        "definition": "A fixed axis of the saved inputs",
        "estimation_status": "estimated",
        "estimation_members": ["fitted"],
        "application_members": ["fitted", "projected", "missing"],
        "observations": [{"member": "projected", "value": 1}, {"member": "missing", "value": None}],
    }
    overview, context = _reduction_view(value, "result#/data/value")
    assert overview == {
        "definition": value["definition"],
        "estimation_status": "estimated",
        "estimation_object_count": 1,
        "application_object_count": 3,
    }
    for field in ("estimation_members", "application_members", "observations"):
        assert context["detail_reads"][field]["arguments"]["result_ref"].endswith("/" + field)


def test_derived_projection_does_not_infer_estimation_from_output():
    overview, context = _reduction_view(
        {
            "estimation_status": "not_declared",
            "fixed_parameters": None,
            "estimation_members": None,
            "application_members": None,
            "observations": [{"value": 2}],
        },
        "result",
    )
    assert overview == {
        "estimation_status": "not_declared",
        "estimation_object_count": None,
        "application_object_count": None,
    }
    assert context["method_overview"] == {}
