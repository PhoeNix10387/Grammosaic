from research_literature.catalog.bibliography import initialize_bibliography
from tests.fixtures.sources import fixture


def inputs(tmp_path):
    root = tmp_path / "library"
    doc, _ = fixture(root)
    initialize_bibliography(root)
    labels = {
        "records": [
            {
                "work_id": "work",
                "standard_version": "0.4.1",
                "priority": "P1",
                "categories": ["data-resources"],
                "reason": "Defines source units",
                "basis": [{"kind": "local-pdf-text", "pages": [1]}],
            }
        ]
    }
    docs = [
        {
            "document_id": "doc",
            "work_id": "work",
            "sha256": doc["sha256"],
            "parse_status": "complete",
            "search_allowed": True,
            "screening": {"readable": True, "text_pages": 1, "pages": 1, "image_only_pages": []},
        }
    ]
    return root, labels, docs
