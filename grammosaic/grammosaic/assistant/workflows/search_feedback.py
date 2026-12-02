"""Exact discovery overlap within one supplied reading segment."""

import json
from hashlib import sha256


_SEARCHES = {"web.search", "literature.keyword", "literature.hybrid"}


class SearchOverlap:
    """Keep query overlap separate from new evidence without merging source editions."""

    def __init__(self):
        self.known = {}
        self.pending = {}

    def consumed(self):
        # Previous discovery bodies may now be navigation only. A later decision
        # needs its newly returned text, even when that text was observed before.
        self.pending.clear()

    @staticmethod
    def _hits(result):
        if result.get("status") != "ok" or not result.get("result_ref"):
            return
        tool, data = result.get("tool"), result.get("data") or {}
        if tool not in _SEARCHES:
            return
        for index, row in enumerate(data.get("items") or []):
            field = "snippet" if tool == "web.search" else "excerpt"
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
                "summary_ref",
                "same_excerpt_as",
            }
            identity = {key: value for key, value in row.items() if key not in ignored}
            if tool == "web.search":
                if not row.get("url"):
                    continue
                identity["kind"] = "web"
            else:
                sources = data.get("sources") or []
                source_index = row.get("source_index")
                if type(source_index) is not int or not 0 <= source_index < len(sources):
                    continue
                source = sources[source_index]
                if not source.get("document_id"):
                    continue  # A work alone does not establish the digital edition.
                identity.update(kind="literature", source=source)
            key = sha256(json.dumps([identity, text], ensure_ascii=False, sort_keys=True).encode()).digest()
            ref = row.get("source_ref") or result["result_ref"] + f"#/data/items/{index}"
            yield index, row, field, text, key, ref

    def project(self, result):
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
        if not self.known:
            return exchanges
        pending = self.pending
        self.known, self.pending = {}, {}
        search_calls = {
            item["call_id"] for item in exchanges
            if item.get("type") == "function_call" and item.get("name", "").replace("__", ".") in _SEARCHES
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
                or result.get("tool") not in _SEARCHES
            ):
                rebuilt.append(message)
                continue
            rows = []
            for row in (result.get("data") or {}).get("items") or []:
                row = dict(row)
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
