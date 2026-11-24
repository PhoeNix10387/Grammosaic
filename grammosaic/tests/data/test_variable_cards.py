import json

from grammosaic.data.variables.cards import CardEnrichment


def test_autotyp_nested_overview_and_variant_definition_are_traceable(tmp_path):
    upstream = tmp_path / "upstream"
    (upstream / "metadata/NP").mkdir(parents=True)
    (upstream / "variables_overview.csv").write_text(
        "dataset,variable,variant_of\nRelations,Markers$Short,Long\n"
    )
    fields = {
        "Markers": {
            "data": "table",
            "description": "Marker observations",
            "fields": {
                "Short": {"description": "<pending>", "data": "logical"},
                "Long": {"description": "Presence of adnominal agreement", "data": "logical"},
            },
        }
    }
    (upstream / "metadata/NP/Relations.yaml").write_text(json.dumps({"fields": fields}))
    card = CardEnrichment("autotyp", upstream).enrich(
        {
            "id": "autotyp:NP/Relations:Markers",
            "source_table": "NP/Relations",
            "context": {},
            "parameter": {"ID": "Markers", **fields["Markers"]},
        }
    )
    assert card["field_role"] == "nested_record"
    assert card["field_paths"] == ["Markers$Short", "Markers$Long"]
    assert card["variant_bases"][0]["base_path"] == "Markers$Long"
    assert card["variant_bases"][0]["metadata"]["description"] == "Presence of adnominal agreement"
    assert card["parameter"]["fields"]["Short"]["description"] == "<pending>"


def test_missing_definition_and_explicit_nonvariable_are_not_claimed_complete(tmp_path):
    upstream = tmp_path / "upstream"
    (upstream / "metadata/NP").mkdir(parents=True)
    (upstream / "variables_overview.csv").write_text(
        "dataset,variable,variant_of\nR,Label,\nR,Flag,\n"
    )
    (upstream / "metadata/NP/R.yaml").write_text("fields: {}")
    (upstream / "data/json/NP").mkdir(parents=True)
    (upstream / "data/json/NP/R.json").write_text('[{"Flag": false}, {"Flag": null}]')
    enrichment = CardEnrichment("autotyp", upstream)
    for parameter, role, status in [
        (
            {"ID": "Label", "description": "Not a variable!", "data": "comment"},
            "supporting_field",
            "present",
        ),
        (
            {"ID": "Flag", "description": "<pending>", "data": "logical"},
            "candidate_measurement",
            "pending",
        ),
    ]:
        card = enrichment.enrich({"source_table": "NP/R", "parameter": parameter, "context": {}})
        assert card["field_role"] == role
        assert card["documentation"]["definition_status"] == status
        if parameter["ID"] == "Flag":
            assert card["source_field_coverage"]["nonnull"] == 1
    assert (
        enrichment.enrich({"source_table": "NP/R", "parameter": {"ID": "Flag"}, "context": {}})[
            "documentation"
        ]["definition_status"]
        == "missing"
    )


def test_autotyp_identifier_is_not_offered_as_a_measurement_scale(tmp_path):
    (tmp_path / "metadata/NP").mkdir(parents=True)
    (tmp_path / "variables_overview.csv").write_text("dataset,variable,variant_of\nR,MarkerID,\n")
    (tmp_path / "metadata/NP/R.yaml").write_text("fields: {}")
    card = CardEnrichment("autotyp", tmp_path).enrich(
        {
            "source_table": "NP/R",
            "context": {},
            "parameter": {
                "ID": "MarkerID",
                "data": "integer",
                "description": "Unique ID of a marker",
            },
        }
    )
    assert card["field_role"] == "record_identity"
    assert "identifier_requires_resolution" in card["documentation"]["warnings"]
