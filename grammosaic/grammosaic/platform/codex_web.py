"""Turn-local observations shared by Codex app-server and exec --json."""

from grammosaic.platform.model_requests import ModelResponseError

_ACTIONS = {
    "search": "search",
    "openPage": "open_page",
    "open_page": "open_page",
    "findInPage": "find_in_page",
    "find_in_page": "find_in_page",
}


class WebPermissionRevoked(Exception):
    """A live connection lost permission before any turn input was written."""


class WebSearch:
    """Report actual CLI actions without feeding their results back to the same CLI."""

    def __init__(self, enabled=False, progress=None, *, allowed=None):
        self.enabled = enabled
        self.progress = progress
        self.allowed = allowed
        self.pending = set()
        self.completed = {}

    @property
    def mode(self):
        return "live" if self.enabled else "disabled"

    def check_before_send(self):
        if self.enabled and self.allowed and not self.allowed():
            raise WebPermissionRevoked

    def observe(self, item, *, done):
        """Return true only for the first completed result for this identity."""
        if not self.enabled:
            raise ModelResponseError("Unexpected native web action", code="provider_error")
        identity = item.get("call_id") or item.get("id")
        if not isinstance(identity, str) or not identity:
            raise ModelResponseError("Codex web event has no identifier")
        if identity in self.completed:
            return False
        if not done:
            if not self.pending and self.progress:
                self.progress("web_active")
            self.pending.add(identity)
            return False
        self.pending.discard(identity)
        action = item.get("action") or {}
        kind = _ACTIONS.get(action.get("type"), "other")
        # Search snippets and a page-open notification (sometimes just the line
        # count) are not the text of the page the model saw.
        sources = []
        fields = (
            ("url", "title", "ref_id", "snippet")
            if kind == "search"
            else ("url", "title", "ref_id")
        )
        for result in item.get("results") or ():
            if not isinstance(result, dict) or not isinstance(result.get("url"), str):
                continue
            sources.append({k: result[k] for k in fields if isinstance(result.get(k), str)})
        if not sources and action.get("url"):
            sources.append({"url": action["url"]})
        self.completed[identity] = {
            "id": identity,
            "action": kind,
            "query": action.get("query") or item.get("query") or "",
            **{k: action[k] for k in ("queries", "url", "pattern") if action.get(k)},
            "sources": sources,
        }
        if not self.pending and self.progress:
            self.progress("web_finished")
        return True

    def metrics(self):
        return {"codex_web_mode": self.mode, "codex_web_actions": len(self.completed)}
