"""Intentional, immutable lists of originals and optional reproducible selection rules."""

import hashlib
import json
import zlib
from typing import Annotated

from pydantic import Field, model_validator
from sqlalchemy import select, text
from sqlalchemy.dialects.sqlite import insert

from grammosaic.data.exploration.list_membership import original_member
from grammosaic.data.exploration.selected_sites import ambiguous_site
from grammosaic.data.exploration.types import ListMember
from grammosaic.data.observation_units import SOCIETY
from grammosaic.errors import ConflictError, InvalidInputError, NotFoundError
from grammosaic.platform.contracts import Model
from grammosaic.platform.time import utc_now
from grammosaic.research.common_samples import materialize
from grammosaic.research.objects import CodeReference, ExplorationReference, Material
from grammosaic.research.sample_diagnosis import diagnose_sample
from grammosaic.research.sample_filters import AuditPosition, AuditQuery
from grammosaic.storage.workspace import MemberListRow

Source = Annotated[ExplorationReference | CodeReference, Field(discriminator="kind")]


class SelectionRule(Model):
    sample_ref: str = Field(min_length=1)
    audit: AuditPosition

    @model_validator(mode="after")
    def reusable(self):
        a = self.audit
        if a.members is not None or a.site_indices is not None or "language_key" in a.by:
            raise ValueError("名单或原表位置不能用作重新筛选的条件。")
        if not (
            a.codes
            or a.base_codes
            or a.pattern
            or a.group
            or a.lineage
            or a.condition_state
            or a.contrast
            or a.base != "candidates"
        ):
            raise ValueError("请指定可以在新数据上重新核对的条件。")
        return self


class KeepMemberList(Model):
    title: str = Field(min_length=1, max_length=160)
    source: Source | None = None
    alongside: CodeReference | None = None
    rule: SelectionRule | None = None

    @model_validator(mode="after")
    def explicit_basis(self):
        if not self.title.strip() or (self.source is None and self.rule is None):
            raise ValueError("请提供名单名称及其原始选区或筛选条件。")
        if self.alongside and not isinstance(self.source, CodeReference):
            raise ValueError("跨图交集需要两处原图读数。")
        return self


class ReapplyMemberList(Model):
    ref: str = Field(min_length=1)
    sample_ref: str = Field(min_length=1)


class MemberListSummary(Model):
    ref: str
    title: str
    count: int
    parent_ref: str | None
    edition: int
    created_at: str
    added_count: int
    removed_count: int
    rule: SelectionRule | None

    @property
    def display_title(self):
        return list_title(self.title, self.edition)


def list_title(title, edition):
    return title if edition == 1 else f"{title}（第 {edition} 版）"


class RuleColumn(Model):
    id: str
    title: str
    levels: dict[str, str]


class MemberListPage(Model):
    summary: MemberListSummary
    members: list[ListMember]
    source: Source | None
    alongside: CodeReference | None
    added: list[ListMember]
    removed: list[ListMember]
    rule_columns: list[RuleColumn] = Field(default_factory=list, exclude_if=lambda v: not v)


class RuleFields(Model):
    columns: list[RuleColumn]
    groups: dict[str, list[str]]


def rule_fields(service, owner, study, sample_ref):
    """Expose only the levels of an explicitly chosen table, without sending its rows."""
    result = diagnose_sample(service, owner, study, AuditQuery(sample_ref=sample_ref), mount=True)
    groups = {}
    for name in (
        "wals_family",
        "wals_genus",
        "wals_parent_id",
        "wals_macroarea",
        "family_root",
        "language_area",
        "society_area",
        "dplace_xd_id",
        "dplace_focal_year",
    ):
        values = {row["groups"].get(name) for row in result["rows"]} - {None}
        if values:
            groups[name] = sorted(values)
    return RuleFields(
        columns=[
            RuleColumn(
                id=k,
                title=col["name"],
                levels={code: label or code for code, label in col.get("categories", {}).items()}
                if col["kind"] != "continuous"
                else {},
            )
            for k, col in result["columns"].items()
        ],
        groups=groups,
    )


def get_list(session, study, ref):
    row = session.get(MemberListRow, (study, ref))
    if row is None:
        raise NotFoundError("本研究中没有这份名单。")
    return MemberListPage(summary=row.summary, **json.loads(zlib.decompress(row.content)))


def read_list(service, owner, study, ref):
    with service.database.session() as session:
        service.require_owner(session, owner, study)
        return get_list(session, study, ref)


def directory(service, owner, study):
    with service.database.session() as session:
        service.require_owner(session, owner, study)
        rows = session.scalars(
            select(MemberListRow.summary).where(MemberListRow.research_id == study)
        )
        return sorted(
            (MemberListSummary.model_validate(row) for row in rows),
            key=lambda r: (r.created_at, r.ref),
            reverse=True,
        )


def _chart_members(service, owner, study, source, alongside):
    from grammosaic.research.code_views import read_member_records

    records = read_member_records(service, owner, study, source)
    if alongside is not None:
        focus = source.member_focus
        if focus is None or focus.role != "records" or not focus.reference_rows:
            raise InvalidInputError("请保留交集所在的原组和另一张图的参照。")
        other = read_member_records(service, owner, study, alongside)
        if not records or not other:
            raise InvalidInputError("两张图没有可核实的共同记录。")
        identities = {
            (r.table_key(), r.sha256, r.member_unit) for r in [*records, *other]
        }
        if len(identities) != 1 or set(focus.row_indices) != (
            set(focus.reference_rows) & {r.row_index for r in other}
        ):
            raise ConflictError("所选记录与两张图在同一原表上的交集不符。")
        lookup = {r.row_index: (r.language_key, r.society_key) for r in other}
        if any(lookup[r.row_index] != (r.language_key, r.society_key) for r in records):
            raise ConflictError("两张图对同一行的对象标记不一致。")
    members = []
    for r in records:
        keys = [k for k in (r.language_key, r.society_key) if k]
        if not keys or any(not all(k.partition(":")) or k != k.strip() for k in keys):
            raise InvalidInputError(
                "图中没有明确标明原库条目。可查看原行，不能据语言名称或通用代码换列。"
            )
        values = dict(zip(r.columns, r.values, strict=True))
        labels = [
            values.get(name) or key
            for name, key in (("language_name", r.language_key), ("society_name", r.society_key))
            if key
        ]
        members.append(original_member(" → ".join(labels), keys, r.society_key))
    return members


def _source_members(service, owner, study, source, alongside):
    if isinstance(source, CodeReference):
        return source, _chart_members(service, owner, study, source, alongside)
    if not source.common_sample_ref or not source.object_keys:
        raise InvalidInputError("请从原表中选择要保留的记录。")
    from grammosaic.research.exploration_selection import resolve_frame, selection_positions

    population, sample, inputs = resolve_frame(
        service, owner, study, source.query, include_sources=True
    )
    positions = selection_positions(population, sample, source)
    # A rejected cross-library candidate can contain different entries with the
    # same Glottocode. Preserve the chosen originals, not the candidate label.
    remaining = set(source.object_keys)
    members = []
    for i in sorted(positions):
        site = sample["sample_sites"][i]
        if ambiguous_site(site):
            continue
        members.append(original_member(site["name"], site["object_keys"], site["society_key"]))
        remaining.difference_update(site["object_keys"])
    if remaining:
        lookup = {o.object_key: o for o in population.observations if o.object_key in remaining}
        for key in sorted(remaining):
            row = lookup[key]
            members.append(
                original_member(
                    row.name or row.object_id, [key], key if row.unit == SOCIETY else None
                )
            )
    # Resolve once. Reopening a saved selection must not silently use the latest
    # scope, codes or reading of a material that has since been edited in place.
    materials = [
        Material.model_validate({k: v for k, v in column.items() if k != "working_copy_changes"})
        for column, _ in inputs
    ]
    query = source.query.model_copy(update={"input_materials": materials})
    return source.model_copy(update={"query": query}), members


def _by_rule(service, owner, study, rule):
    result = diagnose_sample(
        service, owner, study, AuditQuery(sample_ref=rule.sample_ref, audit=rule.audit), mount=True
    )
    members = []
    for row in result["rows"]:
        keys = {k for col in row["original"]["materials"].values() for k in col["object_keys"]}
        if any(cause["reason"] == "ambiguous_language_identity" for cause in row["causes"]):
            # Keep separate originals in a group selected by missingness or
            # geography. Never infer a link or borrow the first entry's name.
            for key in sorted(keys):
                members.append(
                    original_member(key, [key], key if key == row["society_key"] else None)
                )
        else:
            members.append(original_member(row["label"], keys, row["society_key"]))
    # Only the chosen categories belong on a saved reading. Resolve their names
    # from the same snapshot that selected the members, never the current shelf.
    labels = {}
    for choice in [*rule.audit.base_codes, *rule.audit.codes]:
        col = result["columns"][choice.column_id]
        field = labels.setdefault(
            choice.column_id, RuleColumn(id=choice.column_id, title=col["name"], levels={})
        )
        for code in choice.codes:
            field.levels[code] = (col.get("categories") or {}).get(code) or code
    return members, list(labels.values())


def _indexed(members):
    rows = {m.identity: m for m in members}
    if len(rows) != len(members):
        raise InvalidInputError("原行含重复对象，无法据此区分多次观察。请核对配对或观察单位。")
    return rows


def keep(service, owner, study, command, *, parent=None, task_context=None):
    members = None
    labels = []
    source = command.source
    if source:
        source, members = _source_members(service, owner, study, source, command.alongside)
    if command.rule:
        filtered, labels = _by_rule(service, owner, study, command.rule)
        if members is not None and _indexed(members).keys() != _indexed(filtered).keys():
            raise ConflictError("这些条件与所选名单不完全一致。请核对条件，或只保存固定名单。")
        members = filtered
    if not members and not parent:
        raise InvalidInputError("本次没有选中可保存的原始记录。")
    current = _indexed(members)
    previous = _indexed(parent.members) if parent else {}
    added = [item for k, item in current.items() if k not in previous] if parent else []
    removed = [item for k, item in previous.items() if k not in current]
    parent_ref = parent.summary.ref if parent else None
    payload = {
        "title": command.title.strip(),
        "parent_ref": parent_ref,
        "rule": command.rule,
        "source": source,
        "alongside": command.alongside,
        "members": members,
    }

    def encode(data):
        return json.dumps(
            data,
            default=lambda v: v.model_dump(mode="json"),
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode()

    ref = "list:" + hashlib.sha256(encode(payload)).hexdigest()
    summary = MemberListSummary(
        ref=ref,
        title=command.title.strip(),
        count=len(members),
        parent_ref=parent_ref,
        edition=parent.summary.edition + 1 if parent else 1,
        created_at=utc_now().isoformat(),
        added_count=len(added),
        removed_count=len(removed),
        rule=command.rule,
    )
    content = zlib.compress(
        encode(
            {
                "members": members,
                "source": source,
                "alongside": command.alongside,
                "added": added,
                "removed": removed,
                "rule_columns": labels,
            }
        )
    )
    with service.database.session() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        service.require_owner(session, owner, study)
        service.check_task(session, study, task_context)
        session.execute(
            insert(MemberListRow)
            .values(
                research_id=study,
                ref=ref,
                summary=summary.model_dump(mode="json"),
                content=content,
            )
            .on_conflict_do_nothing()
        )
        saved = get_list(session, study, ref)
        session.commit()
    return saved


def reapply(service, owner, study, command, *, task_context=None):
    old = read_list(service, owner, study, command.ref)
    rule = old.summary.rule
    if not rule:
        raise InvalidInputError("这份名单只有固定记录，没有可重新执行的筛选条件。")
    if rule.sample_ref == command.sample_ref:
        return old

    def definition(ref):
        sample = materialize(service, owner, study, ref, include_members=False)
        return {k: (v["measurement_id"], v["unit"]) for k, v in sample["columns"].items()}

    if definition(rule.sample_ref) != definition(command.sample_ref):
        raise ConflictError("重筛需要同一组测量的新样本。换用其他变量时，请使用固定名单。")
    return keep(
        service,
        owner,
        study,
        KeepMemberList(
            title=old.summary.title, rule=rule.model_copy(update={"sample_ref": command.sample_ref})
        ),
        parent=old,
        task_context=task_context,
    )
