"""Resolve record identity before comparing observations or their contributions."""

from pydantic import Field, StrictStr

from grammosaic.errors import InvalidInputError
from grammosaic.platform.contracts import Model
from grammosaic.research.knowledge import tables
from grammosaic.research.knowledge.adoption import key_index
from grammosaic.research.knowledge.models import Text
from grammosaic.research.knowledge.sources import fingerprint
from grammosaic.storage.workspace import StudyKnowledgeRow


class KeyPair(Model):
    """Two exact saved keys in their respective column orders. Preserve leading zeros."""

    left: list[StrictStr] = Field(min_length=1)
    right: list[StrictStr] = Field(min_length=1)


class KeyAlignment(Model):
    """A trial correspondence for these two editions, independent of language assignment."""

    basis: Text = Field(
        description=(
            "Explain why these keys identify the same units at the intended level, including "
            "source, variety, community and time where relevant. "
            "Equal codes alone are insufficient."
        )
    )
    pairs: list[KeyPair] | None = Field(
        default=None,
        min_length=1,
        description=(
            "Exhaustive one-to-one links for this trial. Other keys stay separate, even if equal. "
            "Omit only to declare exact key equality in column order across both editions."
        ),
    )


def _namespace(session, row):
    """Use verified projections and key-preserving edits, never a title or matching CSV bytes."""
    seen = set()
    while row.id not in seen:
        seen.add(row.id)
        table = row.payload["table"]
        origin = row.payload.get("table_origin")
        source = ("edition", row.id)
        if not origin:
            break
        if table["origin"] != "edition":
            source = (origin, table["original_sha256"])
            break
        # Only a local adjustment preserves every surviving row key. A free
        # revision of the same series may replace the table and its population.
        parent = session.get(StudyKnowledgeRow, origin["id"])
        if not parent or parent.research_id != row.research_id:
            break
        row = parent
    return fingerprint([source, table["unit"], table["key"]])


def _links(left, right, alignment):
    """An explicit crosswalk is exhaustive, including when an unlinked key also occurs opposite."""
    used = set()
    links = {}
    for pair in alignment.pairs:
        a, b = tuple(pair.left), tuple(pair.right)
        if a not in left or b not in right:
            raise InvalidInputError(
                "对应关系须使用两版原表实际存在的完整记录键，请保留原顺序和前导零。"
            )
        if a in used or b in links:
            raise InvalidInputError("每套对应中一条记录只能使用一次。请将不同的可能对应分别试算。")
        used.add(a)
        links[b] = a
    return links


def _resolve(sides, alignment):
    (a, _, left), (b, _, right) = sides
    for info, records, index in sides:
        if len(index) != len(records):
            raise InvalidInputError("编码表记录键重复，无法确定每条记录的身份。")
        unknown = tables.undetermined_codes(info)
        if any(unknown(k, v) for key in index for k, v in zip(info["key"], key, strict=True)):
            return "unresolved", "记录键含未定值，无法确认对应关系。", {}
    if a["unit"] != b["unit"]:
        return "unresolved", "两表标注的分析单位不同。请先核对对象层级。", {}
    if alignment and alignment.pairs:
        return "mapped", "只按本次给出的一对一关系对应记录。", _links(left, right, alignment)
    if len(a["key"]) != len(b["key"]):
        return "unresolved", "两表记录键的组成不同，需逐条说明对应关系。", {}
    if alignment:
        return "declared", "按本次声明，依次核对完整键值。", None
    if a["key_namespace"] == b["key_namespace"]:
        return "same_source", "两表沿用同一版原表的记录键。", None
    return "unresolved", "两表的记录键来自不同来源，尚未确认是否指向同一对象。", {}


def read_pair(session, rows, alignment):
    """Give the two readers exactly the same local keys, row indexes and matching conditions."""
    sides = []
    for row in rows:
        table, records = tables.table_data(session, row)
        info = dict(
            table,
            key_namespace=_namespace(session, row),
            key_meanings={k: table["fields"][k] for k in table["key"]},
        )
        sides.append((info, records, key_index(info, records)))
    status, reason, links = _resolve(sides, alignment)
    if alignment and status == "unresolved":
        raise InvalidInputError(reason)
    # Prefix both sides before any set operations. None means matching by
    # exact tuple, {} means no established correspondence, not zero overlap.
    result = []
    for side, (info, records, index) in zip(("left", "right"), sides, strict=True):
        resolved = {}
        for key, position in index.items():
            if side == "left" or links is None:
                identity = ("left", *key)
            elif key in links:
                identity = ("left", *links[key])
            else:
                identity = ("right", *key)
            resolved[identity] = position
        result.append((info, records, resolved))
    return result, dict(
        identity=dict(status=status, reason=reason),
        key_alignment=alignment.model_dump(exclude_none=True) if alignment else None,
    )
