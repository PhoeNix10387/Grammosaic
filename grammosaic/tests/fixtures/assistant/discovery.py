"""Controlled structured discovery records without model dependencies."""


class Catalog:
    fingerprint = "controlled"

    def check(self):
        pass

    def discovery_records(self, kind):
        return iter(
            {
                "measurements": [
                    {
                        "measurement_id": "grambank:variable:GB059",
                        "source": "grambank",
                        "variable_id": "GB059",
                        "name": "Alienability",
                        "description": "Possessive construction distinction.",
                    },
                    {
                        "measurement_id": "wals:variable:59",
                        "source": "wals",
                        "variable_id": "59",
                        "name": "Noun classes",
                        "description": "Gender classification.",
                    },
                ],
                "codes": [
                    {
                        "measurement_id": "grambank:variable:GB059",
                        "code": "1",
                        "description": "Present inalienable possession",
                    }
                ],
                "sections": [
                    {
                        "section_id": "shared",
                        "text": "Shared alienability background.\n\nExamples follow.",
                        "heading_path": ["Examples"],
                        "content_role": "example",
                        "role_basis": {"kind": "heading", "heading_path": ["Examples"]},
                    }
                ],
                "links": [
                    {
                        "section_id": "shared",
                        "measurement_id": m,
                        "relation": "shared_context",
                        "scope": "chapter",
                    }
                    for m in ("grambank:variable:GB059", "wals:variable:59")
                ],
            }[kind]
        )
