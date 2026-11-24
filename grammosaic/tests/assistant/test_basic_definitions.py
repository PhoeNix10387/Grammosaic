"""Basic discovery and complete source followup have no importance machinery."""

from grammosaic.assistant.variables.representation import representations, source_representations
from tests.fixtures.assistant.discovery import Catalog


def test_one_definition_per_measurement_without_importance_fields():
    cards, entries, links = representations(Catalog())
    assert len(cards) == len(entries) == len(links) == 2
    assert all(e["channel"] == e["content_role"] == "definition" for e in entries)
    assert all(
        e["context"] == "Measurement: " + cards[mid]["name"]
        for e, (_, mid, _) in zip(entries, links, strict=True)
    )
    assert all(relation == "direct_description" for _, _, relation in links)
    assert all("retrieval_layer" not in e and "layer_basis" not in e for e in entries)
    assert all(e["read"]["tool"] == "data_describe" for e in entries)


def test_complete_shared_source_is_available_for_followup():
    entries, links = source_representations(Catalog())
    shared = next(e for e in entries if e["id"] == "shared")
    assert shared["text"] == "Shared alienability background.\n\nExamples follow."
    assert len([link for link in links if link[0] == "shared"]) == 2
    assert shared["read"]["arguments"]["kind"] == "section"
    assert any(e["channel"] == "codes" for e in entries)
    assert any(e["channel"] == "metadata" for e in entries)
    assert all("retrieval_layer" not in e and "layer_basis" not in e for e in entries)


class DefinitionCatalog:
    def __init__(self, source, sections=(), description="", codes=(), variable="49A"):
        mid = f"{source}:variable:{variable}"
        self.records = {
            "measurements": [
                dict(
                    measurement_id=mid,
                    source=source,
                    variable_id=variable,
                    name="Question",
                    description=description,
                    unit="language",
                )
            ],
            "sections": [
                dict(section_id=f"{source}:section:{i}", **s) for i, s in enumerate(sections)
            ],
            "codes": [dict(measurement_id=mid, **c) for c in codes],
        }
        self.records["links"] = [
            dict(section_id=s["section_id"], measurement_id=mid, relation="direct_description")
            for s in self.records["sections"]
        ]

    def discovery_records(self, kind):
        return iter(self.records[kind])


def basic(catalog):
    return representations(catalog)[1][0]


def test_grambank_all_summaries_without_procedure_or_examples_and_no_truncation():
    long = "Complete source definition. " * 2500
    catalog = DefinitionCatalog(
        "grambank",
        [
            dict(heading_path=["Summary"], text=long, content_role="definition"),
            dict(heading_path=["Summary"], text="Another boundary.", content_role="definition"),
            dict(heading_path=["Procedure"], text="Procedure material.", content_role="coding"),
            dict(heading_path=["Examples"], text="Example material.", content_role="example"),
        ],
    )
    entry = basic(catalog)
    assert long.strip() in entry["text"] and "Another boundary." in entry["text"]
    assert "Procedure material." not in entry["text"] and "Example material." not in entry["text"]
    sources, _ = source_representations(catalog)
    assert any(e["text"] == long for e in sources)


def test_dplace_description_code_deduplication_and_bibliography_omission():
    codes = [
        dict(value=1, name="Present", description="Present"),
        dict(value=2, name="Absent", description="Not observed"),
    ]
    entry = basic(
        DefinitionCatalog("dplace", description="Author et al. (1976). Reference.", codes=codes)
    )
    assert "Reference." not in entry["text"]
    assert "1: Present\n2: Absent; Not observed" in entry["text"]
    assert entry["provenance"]["bibliography_description_omitted"]
    assert (
        "Actual definition."
        in basic(DefinitionCatalog("dplace", description="Actual definition."))["text"]
    )


def test_wals_section_selection_and_generated_table_removal():
    entry = basic(
        DefinitionCatalog(
            "wals",
            [
                dict(
                    heading_path=["Introduction"],
                    text="Introduction [label](https://example.com).",
                    content_role="explanation",
                ),
                dict(
                    heading_path=["Definition", "Coding"],
                    text=(
                        "Definition including an example.\n\nSource data expansion: generated"
                        "\n\n|a|b|\n|1|2|\n\nFinal boundary."
                    ),
                    content_role="coding",
                ),
                dict(
                    heading_path=["Geographical distribution"],
                    text="Areal material.",
                    content_role="explanation",
                ),
                dict(
                    heading_path=["Map 50A: Definition"],
                    text="Foreign measurement.",
                    content_role="definition",
                ),
            ],
        )
    )
    assert "Introduction label." in entry["text"]
    assert (
        "Definition including an example." in entry["text"] and "Final boundary." in entry["text"]
    )
    assert all(
        t not in entry["text"]
        for t in ("Areal material.", "Foreign measurement.", "Source data expansion:", "|1|2|")
    )


def test_wals_case_counting_definition_exception_is_explicit():
    catalog = DefinitionCatalog(
        "wals",
        [
            dict(
                heading_path=["2. Theoretical issues"],
                text="Count cases including syncretism.",
                content_role="explanation",
            )
        ],
    )
    catalog.records["sections"][0]["section_id"] = "wals:section:chapter_texts:49:text:1"
    catalog.records["links"][0]["section_id"] = "wals:section:chapter_texts:49:text:1"
    assert "Count cases including syncretism." in basic(catalog)["text"]
    # Heading-based selection survives a changed ordinal in the source document.
    catalog.records["sections"][0]["section_id"] = "wals:section:chapter_texts:49:text:9"
    catalog.records["links"][0]["section_id"] = "wals:section:chapter_texts:49:text:9"
    assert "Count cases including syncretism." in basic(catalog)["text"]
    catalog.records["sections"][0]["heading_path"] = ["2. Geographical distribution"]
    assert "Count cases including syncretism." not in basic(catalog)["text"]


def test_missing_definition_keeps_name_and_codes_without_unrelated_prose():
    entry = basic(
        DefinitionCatalog(
            "grambank", [dict(heading_path=["Examples"], text="Unrelated.", content_role="example")]
        )
    )
    assert entry["text"] == "Question\n\nUnit: language"
    assert not entry["provenance"]["definition_available"]
