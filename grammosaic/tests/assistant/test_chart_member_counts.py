"""Assistant readings count original keys independently from shared language codes."""

from grammosaic.assistant.workflows.code_feedback import chart_selection_reading


def test_member_counts_keep_original_keys_shared_codes_and_overlapping_bindings_separate():
    rows = [
        ["wals:msg", "dplace:a", "misi1242"],
        ["wals:mhl", "dplace:b", "misi1242"],
        ["wals:mhl", "dplace:c", ""],
        ["wals:other", "", "other123"],
    ]

    def source(role, indices):
        return dict(
            sample_members=True,
            member_role=role,
            reference=dict(run_id="r", artifact_name="members.csv"),
            language_key_column="language",
            society_key_column="society",
            glottocode_column="code",
            selection=dict(
                columns=["language", "society", "code"],
                rows=[rows[i] for i in indices],
                row_indices=indices,
            ),
        )

    sources = [
        source("denominator", [0, 1, 2]),
        source("numerator", [0, 1]),
        source("excluded", [3]),
    ]
    (mark,) = chart_selection_reading({"items": [{"id": "m", "sources": sources}]})["items"]
    (table,) = mark["member_tables"]
    denominator, numerator, excluded = mark["sources"]
    for reading in (table, denominator, numerator, excluded):
        assert "distinct_identified_languages" not in reading
    for reading in (table, denominator):
        assert reading["records"] == 3
        assert reading["distinct_language_keys"] == 2
        assert reading["distinct_society_keys"] == 3
        assert reading["distinct_glottocodes"] == 1
    assert numerator["distinct_language_keys"] == 2
    assert numerator["distinct_society_keys"] == 2
    assert numerator["distinct_glottocodes"] == 1
    assert excluded["distinct_society_keys"] == 0
