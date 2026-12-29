"""Exact discovery overlap within one supplied reading segment."""

import json
from hashlib import sha256

from research_literature.reading.chunks import navigation_kind

from grammosaic.research.evidence_readings import reading_target
from grammosaic.research.passages import SEARCHES


class SearchOverlap:
    """Keep query overlap separate from new evidence without merging source editions."""

    def __init__(self):
        self.known = {}
        self.pending = {}
        self.passage_hits = {}
        self.passage_reads = {}

    def consumed(self):
        # Previous discovery bodies may now be navigation only. A later decision
        # needs its newly returned text, even when that text was observed before.
        self.pending.clear()

    @staticmethod
    def _hits(result):
        if result.get("status") != "ok" or not result.get("result_ref"):
            return
        tool, data = result.get("tool"), result.get("data") or {}
        if tool not in SEARCHES:
            return
        for index, row in enumerate(data.get("items") or []):
            field = "excerpt"
            text = row.get(field)
            if not isinstance(text, str) or not text:
                continue
            ignored = {
                field,
                "source_ref",
                "source_index",
                "rank",
                "score",
                "ranking",
                "same_excerpt_as",
                "hit_ref",
                "passage_previously_read",
            }
            identity = {key: value for key, value in row.items() if key not in ignored}
            sources = data.get("sources") or []
            source_index = row.get("source_index")
            if type(source_index) is not int or not 0 <= source_index < len(sources):
                continue
            source = sources[source_index]
            if not source.get("document_id"):
                continue  # A work alone does not establish the digital edition.
            identity.update(kind="literature", source=source)
            key = sha256(json.dumps([identity, text], ensure_ascii=False, sort_keys=True).encode()).digest()
            ref = row.get("hit_ref") or row.get("source_ref") or result["result_ref"] + f"#/data/items/{index}"
            yield index, row, field, text, key, ref

    @staticmethod
    def _passage_key(source, block_id):
        document_id = source.get("document_id")
        edition = tuple(source.get(k) for k in ("file_sha256", "representation_sha256", "release"))
        if (isinstance(document_id, str) and document_id and isinstance(block_id, str) and block_id
                and any(edition) and all(v is None or isinstance(v, str) for v in edition)):
            return (document_id, *edition, block_id)

    def _remember_read(self, result):
        if result.get("tool") not in {"evidence.result", "literature.read"} or result.get("status") != "ok":
            return
        if result["tool"] == "evidence.result":
            if result.get("projection") != "selected_search_passage":
                return
        data = result.get("data") or {}
        if not isinstance(data, dict):
            return
        value = data.get("value", data)
        if not isinstance(value, dict) or not isinstance(value.get("source"), dict):
            return
        content = value.get("content")
        hit = content.get("hit", content) if isinstance(content, dict) else None
        if hit is not None and not isinstance(hit, dict):
            return
        if navigation_kind(hit or value) or (value.get("reading") or {}).get("scope") in {
            "citation_only", "catalogue"
        }:
            return
        location = hit or value.get("location") or {}
        text = (hit.get("source_text") or hit.get("text")) if hit else value.get("text")
        if isinstance(text, str) and text.strip() and isinstance(location, dict):
            key = self._passage_key(value["source"], location.get("id"))
            if key and result.get("result_ref"):
                self.passage_reads.setdefault(key, reading_target(result))

    def project(self, result):
        self._remember_read(result)
        rows = None
        seen = []
        for index, row, field, text, key, ref in self._hits(result):
            prior = self.known.get(key)
            if prior and prior != ref:
                projected = row
                # Only a still-pending original supplies the omitted text. The
                # retained navigation is prepared from the full original receipt.
                if prior in self.pending:
                    without_text = {
                        **{key: value for key, value in row.items() if key != field},
                        "same_excerpt_as": prior,
                    }
                    if len(json.dumps(without_text, ensure_ascii=False)) < len(
                        json.dumps(row, ensure_ascii=False)
                    ):
                        projected = without_text
                if field in projected:
                    seen.append(index)
                if rows is None:
                    rows = list(result["data"]["items"])
                rows[index] = projected
            if field == "excerpt" and not row.get("navigation"):
                source = result["data"]["sources"][row["source_index"]]
                passage = self._passage_key(source, row.get("passage_id"))
                if passage:
                    earlier = self.passage_hits.setdefault(passage, ref)
                    read = self.passage_reads.get(passage)
                    if read or earlier != ref:
                        if rows is None:
                            rows = list(result["data"]["items"])
                        target = read or earlier
                        rows[index] = {**rows[index], "source_ref": target,
                                       **({"hit_ref": ref} if ref != target else {}),
                                       **({"passage_previously_read": True} if read else {})}
            if rows is None or field in rows[index]:
                # A newly visible copy is a valid source for the next hit in
                # this batch. Never point through an already substituted row.
                self.known[key] = ref
                self.pending[ref] = (field, text)
        if rows is None:
            return result
        return {
            **result,
            "data": {
                **result["data"],
                "items": rows,
                **({"seen_excerpt_indices": seen} if seen else {}),
            },
        }

    def rebuild(self, exchanges):
        """Reindex only the retained final batch; drop links to earlier segments."""
        if not (self.known or self.passage_reads):
            return exchanges
        pending = self.pending
        self.known, self.pending = {}, {}
        self.passage_hits.clear()
        self.passage_reads.clear()
        readers = SEARCHES | {"evidence.result", "literature.read"}
        search_calls = {
            item["call_id"] for item in exchanges
            if item.get("type") == "function_call"
            and item.get("name", "").replace("__", ".") in readers
        }
        if not search_calls:
            return exchanges
        rebuilt = []
        for message in exchanges:
            if message.get("type") != "function_call_output" or message.get("call_id") not in search_calls:
                rebuilt.append(message)
                continue
            try:
                result = json.loads(message["output"])
            except (TypeError, ValueError, KeyError):
                rebuilt.append(message)
                continue
            if (
                not isinstance(result, dict)
                or result.get("status") != "ok"
            ):
                rebuilt.append(message)
                continue
            if result.get("tool") not in SEARCHES:
                self._remember_read(result)
                rebuilt.append(message)
                continue
            rows = []
            for row in (result.get("data") or {}).get("items") or []:
                row = dict(row)
                row.pop("passage_previously_read", None)
                if "hit_ref" in row:
                    row["source_ref"] = row.pop("hit_ref")
                prior = row.pop("same_excerpt_as", None)
                if prior in pending:
                    field, text = pending[prior]
                    row.setdefault(field, text)
                rows.append(row)
            data = {
                key: value
                for key, value in result.get("data", {}).items()
                if key != "seen_excerpt_indices"
            }
            result = self.project({**result, "data": {**data, "items": rows}})
            rebuilt.append({**message, "output": json.dumps(result, ensure_ascii=False)})
        return rebuilt
