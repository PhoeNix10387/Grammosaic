from research_literature.reading.citations import cited_works


def test_local_book_is_versioned_and_never_a_read_passage(tmp_path):
    path = tmp_path / "sources.bib"
    initial = "@book{c, title={Work title}, year={1999}, author={A. Writer}}"
    path.write_text(initial)
    first = cited_works(path, ["c", "cc"])
    assert first["c"]["status"] == "bibliographic_record"
    assert first["c"]["publication_year"] == "1999"
    assert first["cc"]["status"] == "key_not_found"
    path.write_text(initial.replace("Work", "Different work"))
    next_edition = cited_works(path, ["c"])
    assert next_edition["c"]["bibliography_sha256"] != first["c"]["bibliography_sha256"]
    assert cited_works(None, ["c"])["c"]["status"] == "bibliography_unavailable"


def test_replaced_record_with_restored_mtime_uses_current_bytes(tmp_path):
    import os

    path = tmp_path / "edition.bib"
    path.write_text("@book{c, title={First}}")
    before = cited_works(path, ["c"])["c"]
    stat = path.stat()
    path.write_text("@book{c, title={Other}}")
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    after = cited_works(path, ["c"])["c"]
    assert after["title"] == "Other"
    assert after["bibliography_sha256"] != before["bibliography_sha256"]


def test_cited_versions_keep_distinguishing_fields_without_borrowing(tmp_path):
    path = tmp_path / "sources.bib"
    path.write_text("""
        @book{old, title={A grammar}, edition={1}, year={1998}, isbn={x}}
        @book{new, title={A grammar}, edition={2}, year={2011}, isbn={y},
              publisher={Press}, volume={II}}
        @incollection{other, title={A grammar revisited}, booktitle={Essays}, pages={31--56}}
    """)
    cited = cited_works(path, ["old", "new", "other", "A grammar"])
    assert cited["old"]["edition"] == "1" and cited["old"]["isbn"] == "x"
    assert cited["new"]["edition"] == "2" and cited["new"]["isbn"] == "y"
    assert cited["new"]["publisher"] == "Press" and cited["new"]["volume"] == "II"
    assert cited["other"]["pages"] == "31--56" and cited["other"]["booktitle"] == "Essays"
    assert "edition" not in cited["other"]
    assert cited["A grammar"]["status"] == "key_not_found"
