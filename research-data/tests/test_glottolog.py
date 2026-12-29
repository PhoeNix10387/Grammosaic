"""Verify source classification, exact records and read-only subtree access."""

import hashlib
import sqlite3
import tempfile
import unittest
from pathlib import Path

from research_data.glottolog import GlottologReader
from research_data.preprocessing.glottolog import prepare
from snapshot_paths import original_source, pinned_upstream

SOURCE = original_source("glottolog")


class GlottologTests(unittest.TestCase):
    @unittest.skipUnless(
        SOURCE and SOURCE.is_dir(),
        "Set RESEARCH_DATA_GLOTTOLOG_SOURCE for full snapshot verification",
    )
    def test_complete_source_roundtrip(self):
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "prepared"
            manifest = prepare(SOURCE, output)
            if SOURCE == pinned_upstream("glottolog"):
                self.assertEqual(manifest["source"]["provenance"]["version"], "v5.4")
                self.assertEqual(
                    manifest["source"]["snapshot_commit"],
                    "03d53ffb4fb14b135bc2f4001b001232a1a417ed",
                )
            self.assertEqual(
                manifest["counts"], {"nodes": 27275, "edges": 26847, "roots": 428}
            )
            self.assertEqual(
                manifest["levels"],
                {"language": 8623, "dialect": 13773, "family": 4879},
            )
            with GlottologReader(output / "data.sqlite") as db:
                source_files = list((SOURCE / "languoids/tree").rglob("md.ini"))
                self.assertEqual(len(source_files), manifest["counts"]["nodes"])
                records = {r["glottocode"]: r for r in db.nodes()}
                self.assertEqual(len(records), len(source_files))
                for path in source_files:
                    record = records[path.parent.name]
                    data = path.read_bytes()
                    self.assertEqual(record["source_text"].encode("utf-8"), data)
                    self.assertEqual(record["sha256"], hashlib.sha256(data).hexdigest())
                    lineage = path.parent.relative_to(SOURCE / "languoids/tree").parts
                    self.assertEqual(record["ancestors"], list(lineage[:-1]))
                    self.assertEqual(
                        record["parent_id"], lineage[-2] if len(lineage) > 1 else None
                    )
                    for ancestor in record["ancestors"]:
                        self.assertIn(ancestor, records)
                self.assertEqual(
                    manifest["counts"]["edges"], len(list(db.table("edges")))
                )
                self.assertEqual(manifest["counts"]["roots"], len(list(db.roots())))
                self.assertEqual(
                    set(manifest["levels"]), {"family", "language", "dialect"}
                )
                english = db.node("stan1293")
                self.assertEqual(english["level"], "language")
                self.assertEqual(
                    [r["glottocode"] for r in db.ancestors("stan1293")],
                    english["ancestors"],
                )
                self.assertEqual(db.node("japa1258")["parent_id"], "hons1234")
                self.assertIn("hons1234", db.node("aizu1241")["ancestors"])
                subtree = db.subtree("berb1260")
                self.assertIn("afro1255", subtree["ancestor_ids"])
                self.assertEqual(len(subtree["edges"]), len(subtree["nodes"]) - 1)
                isolated = db.subtree("berb1260", include_ancestors=False)
                self.assertEqual(isolated["ancestor_ids"], [])
                self.assertTrue(
                    all(
                        n["glottocode"] == "berb1260" or "berb1260" in n["ancestors"]
                        for n in isolated["nodes"]
                    )
                )
                with self.assertRaises(ValueError):
                    db.node("invalid")
                with self.assertRaises(FileExistsError):
                    prepare(SOURCE, output)

    def test_small_tree(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / "source"
            text = "[core]\r\nname = Example\r\nlevel = language\r\nlatitude = 1.25\r\n[extra]\r\nunknown = preserved\r\n"
            for relative, content in [
                ("root1234", text.replace("language", "family")),
                ("root1234/chil1234", text),
                ("root1234/chil1234/dial1234", text.replace("language", "dialect")),
            ]:
                path = source / "languoids/tree" / relative / "md.ini"
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(content.encode())
            output = Path(temp) / "prepared"
            prepare(source, output)
            with GlottologReader(output / "data.sqlite") as db:
                self.assertIsNone(db.pseudo_roots())
                self.assertEqual(db.node("chil1234")["source_text"], text)
                self.assertEqual(
                    db.node("chil1234")["sections"]["extra"]["unknown"], "preserved"
                )
                self.assertEqual(len(list(db.roots())), 1)
                self.assertEqual(len(db.subtree("chil1234")["nodes"]), 3)
                view = db.subtree("chil1234")
                self.assertTrue(all(row["_source_row"] for row in view["nodes"]))
                labels = db.subtree("chil1234", columns=["name"])
                self.assertEqual(labels["edges"], view["edges"])
                self.assertEqual(labels["nodes"], [{"name": r["name"]} for r in view["nodes"]])
                self.assertEqual(view["root_id"], "root1234")
                self.assertEqual(view["source_root_id"], "root1234")
                self.assertEqual(view["selected_root_id"], "chil1234")
                self.assertEqual(
                    db.subtree("chil1234", include_ancestors=False)["root_id"],
                    "chil1234",
                )
                self.assertEqual(
                    len(db.subtree("chil1234", include_ancestors=False)["nodes"]), 2
                )
                self.assertEqual(db.ancestors("dial1234")[0]["glottocode"], "root1234")

    def test_broken_parent_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / "source"
            child = source / "languoids/tree/miss1234/chil1234"
            child.mkdir(parents=True)
            (child / "md.ini").write_text("[core]\nname = Child\nlevel = language\n")
            with self.assertRaises(sqlite3.IntegrityError):
                prepare(source, Path(temp) / "output")
            self.assertFalse((Path(temp) / "output").exists())
