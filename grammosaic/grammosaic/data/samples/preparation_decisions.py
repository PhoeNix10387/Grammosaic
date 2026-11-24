"""Fixed type configuration, Glottolog classification and actual EDGE leaf bindings."""

import configparser
import hashlib
import re

from grammosaic.data.samples.phylogeny import _strip_comments

RULE = "data-preparation-decisions-v1"
FAMILY_COLUMNS = [
    "language_family_code",
    "language_family_name",
    "language_family_source",
    "language_family_version",
    "language_classification_state",
    "language_type",
    "language_classification_root_code",
    "language_classification_root_name",
]
TREE_COLUMNS = [
    "language_edge_tip_id",
    "language_edge_mapping_state",
    "language_edge_tree_identity",
    "language_edge_translation_identity",
]


def bind_decision_sources(loaded, data_root):
    """Bind the fixed type configuration and confirm Translate IDs are actual leaves."""
    loaded["pseudo_roots"], loaded["type_config_identity"] = {}, None
    identity = loaded["sources"].get("glottolog")
    if identity:
        path = (
            data_root
            / "public/glottolog"
            / identity.snapshot
            / "upstream/config/language_types.ini"
        )
        if path.is_file():
            parser = configparser.ConfigParser()
            parser.read(path, encoding="utf-8")
            loaded["type_config_identity"] = hashlib.sha256(path.read_bytes()).hexdigest()
            loaded["pseudo_roots"] = {
                parser[section]["pseudo_family_id"].strip(): section
                for section in parser.sections()
                if parser[section].get("pseudo_family_id", "").strip()
            }
    loaded["actual_tip_ids"] = None
    identity = loaded["sources"].get("edge")
    if identity and loaded["tree_identity"]:
        path = data_root / "public/edge" / identity.snapshot / "upstream/summary.tree"
        text = path.read_text(encoding="utf-8")
        start = text.lower().find("translate")
        match = re.search(r";\s*tree\s+[^=]+=", text[start:], re.I)
        if start < 0 or match is None:
            raise ValueError("EDGE tree is missing its Translate/topology blocks")
        block = text[start + len("translate") : start + match.start()]
        translations = {}
        for line in block.splitlines():
            item = re.match(r"\s*(\S+)\s+(.+?)\s*,?\s*$", line)
            if item:
                identifier, label = item.groups()
                if identifier in translations:
                    raise ValueError("Duplicate EDGE Translate ID")
                translations[identifier] = label.rstrip(",").strip().strip("'\"")
        topology = _strip_comments(text[start + match.end() :]).split(";", 1)[0]
        # EDGE's Nexus topology uses unquoted Translate IDs, not source names.
        leaves = re.findall(r"(?:\(|,)\s*([^():,;\s]+)\s*(?=:|,|\))", topology)
        if not leaves or len(leaves) != len(set(leaves)) or not set(leaves) <= translations.keys():
            raise ValueError("EDGE leaf/Translate identity mismatch")
        for tips in loaded["tips"].values():
            for tip in tips:
                if translations.get(str(tip["ID"])) != tip["label"]:
                    raise ValueError("EDGE prepared Translate differs from fixed tree")
        loaded["actual_tip_ids"] = set(leaves)
    return {
        "tree_identity": loaded["tree_identity"],
        "translation_identity": loaded["translation_identity"],
        "type_config_identity": loaded["type_config_identity"],
    }


def classification_summary(obj, loaded):
    result = dict.fromkeys(FAMILY_COLUMNS)
    code = obj["glottocode"]
    node = loaded["languoids"].get(code)
    state = "source_unavailable" if "glottolog" not in loaded["available"] else "not_matched"
    if node:
        chain = [*node.get("ancestors", []), code]
        nodes = [loaded["languoids"].get(item) for item in chain]
        state = "incomplete" if any(item is None for item in nodes) else "type_config_unavailable"
        if all(item is not None for item in nodes):
            root = nodes[0]["sections"]["core"]
            result.update(
                language_classification_root_code=chain[0],
                language_classification_root_name=root.get("name"),
            )
            if loaded["type_config_identity"]:
                pseudo = loaded["pseudo_roots"].get(chain[0])
                result["language_type"] = pseudo or "spoken_l1"
                state = (
                    "non_genealogical"
                    if pseudo
                    else "family"
                    if root.get("level") == "family"
                    else "isolate"
                    if root.get("level") == "language"
                    else "incomplete"
                )
                if state in {"family", "isolate"}:
                    result.update(
                        language_family_code=chain[0],
                        language_family_name=root.get("name"),
                        language_family_source="glottolog",
                        language_family_version=loaded["sources"]["glottolog"].version
                        or loaded["sources"]["glottolog"].snapshot,
                    )
    result["language_classification_state"] = state
    return result


def tree_summary(obj, loaded):
    result = dict.fromkeys(TREE_COLUMNS)
    candidates = loaded["tips"].get(obj["glottocode"], [])
    actual = loaded["actual_tip_ids"]
    tips = [tip for tip in candidates if actual is not None and str(tip["ID"]) in actual]
    state = (
        "source_unavailable"
        if "edge" not in loaded["available"]
        else "tree_unavailable"
        if actual is None
        else "not_matched"
        if not tips
        else "multiple"
        if len(tips) > 1
        else "matched"
    )
    result.update(
        language_edge_tip_id=str(tips[0]["ID"]) if len(tips) == 1 else None,
        language_edge_mapping_state=state,
        language_edge_tree_identity=loaded["tree_identity"],
        language_edge_translation_identity=loaded["translation_identity"],
    )
    return result
