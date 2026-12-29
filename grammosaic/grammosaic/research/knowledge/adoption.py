"""Question uses share the judgment ledger. Trials and publications never move a use."""

from collections import defaultdict

from grammosaic.errors import ConflictError, InvalidInputError
from grammosaic.research.judgment_state import ChangedBasis, KnowledgeChoice, ReviewCause
from grammosaic.research.knowledge import store, tables
from grammosaic.research.objects import RecordTarget


def latest(events):
    return {
        (e.decision.question_id, e.decision.purpose): e
        for e in events
        if isinstance(e.decision, KnowledgeChoice)
    }


def _active(session, study):
    from sqlalchemy import select

    from grammosaic.research.judgment_state import QuestionChange
    from grammosaic.storage.workspace import JudgmentChangeRow as Change

    rows = session.scalars(
        select(Change.payload).where(
            Change.research_id == study,
            Change.payload["decision"]["kind"].as_string() == "knowledge",
        ).order_by(Change.sequence)
    )
    return latest(QuestionChange.model_validate(row) for row in rows)


def current_uses(session, study):
    """Only the live choice for each question and purpose, in the study being read."""
    from grammosaic.research import inquiry
    from grammosaic.research.knowledge.models import CurrentUse

    active = _active(session, study)
    if not active:
        return []
    questions = {
        q.id: q.content.text for q in inquiry.current_items(session, study)
        if q.content.kind == "question"
    }
    return [
        CurrentUse(edition_id=event.decision.edition_id, question_id=qid,
                   question=questions[qid], purpose=purpose)
        for (qid, purpose), event in active.items()
        if event.decision.edition_id and qid in questions
    ]


def compact(event):
    return event.model_copy(update={"affected": [], "expanded_from": []})


def describe(session, study, event):
    edition_id = event.decision.edition_id
    result = compact(event).model_dump(mode="json", exclude_none=True)
    if edition_id:
        row = store.local(session, study, edition_id)
        result["edition"] = store.summary(row).model_dump(mode="json", exclude_none=True)
        if row.payload.get("table"):
            from grammosaic.research.knowledge.assets import table_file

            result["complete_file"] = dict(table_file(edition_id), adoption_id=event.id)
    return result


def use_for_mount(session, study, identity, edition_id):
    """Resolve an adoption only at the point of a new, explicitly scoped computation."""
    from grammosaic.research import inquiry

    for (question, purpose), event in _active(session, study).items():
        if event.id != identity or event.decision.edition_id != edition_id:
            continue
        if any(
            q.id == question and q.content.kind == "question"
            for q in inquiry.current_items(session, study)
        ):
            return dict(adoption_id=identity, question_id=question, purpose=purpose)
    raise ConflictError("此问题和用途的采用与所选编码表不一致，请核对当前采用。")


def receipt(service, owner, study, event):
    with service.database.session() as session:
        service.require_owner(session, owner, study)
        return describe(session, study, event)


def choices(service, owner, study, question_id=None):
    from grammosaic.research import inquiry

    with service.database.session() as session:
        service.require_owner(session, owner, study)
        current = _active(session, study)
        return {
            "questions": [
                {
                    "id": q.id,
                    "question": q.content.text,
                    "version": q.version,
                    "uses": [
                        describe(session, study, e)
                        for (qid, _), e in current.items()
                        if qid == q.id
                    ],
                }
                for q in inquiry.current_items(session, study)
                if q.content.kind == "question" and (question_id is None or q.id == question_id)
            ]
        }


def key_index(info, records):
    return {tuple(r[k] for k in info["key"]): i for i, r in enumerate(records)}


def changes(session, before, after, mode):
    """Compare immutable inputs once, not on each reading of the history graph."""

    def scope(*, certain=True, **parts):
        return ChangedBasis(
            target=RecordTarget(kind="knowledge", id=before.id, **parts),
            extent="exact" if certain else "uncertain",
        )

    if after is None:
        return [scope()], False
    old = before.payload.get("table")
    new = after.payload.get("table")
    if not old or not new:
        return [scope()], False
    if old["key"] != new["key"] or old["unit"] != new["unit"]:
        return [scope(certain=False)], False
    # A new criterion or observation scope can affect an unchanged number too.
    if any(before.payload.get(k) != after.payload.get(k) for k in ("protocol", "scope")) or old.get(
        "criterion"
    ) != new.get("criterion"):
        return [scope()], False
    if mode in {"combined", "criterion"} and before.payload.get("statement") != after.payload.get(
        "statement"
    ):
        return [scope(certain=False)], False
    from grammosaic.research.knowledge.identity import read_pair

    sides, match = read_pair(session, (before, after), None)
    (_, left, a), (_, right, b) = sides
    if match["identity"]["status"] != "same_source":
        # Independent sources can reuse the same codes for different units. A hand-entered
        # coverage extension needs the complete earlier observations, including their meanings.
        manual = (
            old["origin"] == new["origin"] == "manual"
            and not before.payload["sources"]
            and not after.payload["sources"]
            and before.payload.get("statement") == after.payload.get("statement")
            and old["fields"] == new["fields"]
            and old.get("links") == new.get("links")
        )
        if not manual:
            return [scope(certain=False)], False
        same_rules = all(old.get(k) == new.get(k) for k in ("unknown", "labels"))
        if mode == "coverage" and same_rules and len(right) > len(left):
            originals = {tuple(row[k] for k in old["fields"]) for row in left}
            additions = {tuple(row[k] for k in old["fields"]) for row in right}
            if originals < additions:
                return [], True
        if left != right or same_rules or mode == "source":
            return [scope(certain=False)], False
        # Identical original text can be relabelled without claiming a key correspondence.
        a = b = {i: i for i in range(len(left))}
    dropped = sorted(a[k] for k in a.keys() - b.keys())
    affected = [scope(row_indices=dropped)] if dropped else []

    # Group positions by true column. A change to B in row 1 and to C in row 2
    # must not silently mark B in row 2 as affected.
    def labels(table):
        return {(x["column"], x["code"]): x["label"] for x in table.get("labels", [])}

    old_labels, new_labels = labels(old), labels(new)
    old_unknown, new_unknown = tables.undetermined_codes(old), tables.undetermined_codes(new)
    for field, meaning in old["fields"].items():
        semantic = meaning != new["fields"].get(field)
        rows = [
            i
            for key, i in a.items()
            if key in b
            and (
                semantic
                or left[i][field] != right[b[key]][field]
                or old_unknown(field, left[i][field]) != new_unknown(field, right[b[key]][field])
            )
        ]
        if rows:
            affected.append(scope(row_indices=rows, column=field, certain=not semantic))
        # A relabelled category may change how unchanged codes are interpreted.
        # Do not infer a value change, or invalidate observations of other codes.
        if old_labels != new_labels and not semantic:
            changed = set(rows)
            relabelled = [
                i
                for key, i in a.items()
                if key in b
                and i not in changed
                and old_labels.get((field, left[i][field]))
                != new_labels.get((field, left[i][field]))
            ]
            if relabelled:
                affected.append(scope(row_indices=relabelled, column=field, certain=False))
    if (
        not affected
        and mode == "source"
        and not (b.keys() - a.keys())
        and (
            {s["key"] for s in before.payload["sources"]}
            != {s["key"] for s in after.payload["sources"]}
        )
    ):
        # A source replacement alone is relevant to attribution, not evidence
        # of a change to every value.
        return [], True
    return affected, bool(b.keys() - a.keys())


def check_choice(session, study, event, events):
    c = event.decision
    if c.expected_question_version != event.question_version:
        raise ConflictError("研究问题已有修订，请在当前问题下选择采用。")
    history = [
        e
        for e in events
        if isinstance(e.decision, KnowledgeChoice)
        and e.decision.question_id == c.question_id
        and e.decision.purpose == c.purpose
    ]
    last = history[-1] if history else None
    if (last.id if last else None) != c.previous_id:
        raise ConflictError("这一用途的采用已经改变。请核对最新的版本。")
    if (last.decision.edition_id if last else None) == c.edition_id:
        raise InvalidInputError("这次操作没有改变当前采用。")
    current = store.local(session, study, c.edition_id) if c.edition_id else None
    if current and current.payload.get("retention") == "locations":
        raise InvalidInputError("此条仅保存出处。可直接引用出处，或补充判读后再按问题采用。")
    old_ids = dict.fromkeys(e.decision.edition_id for e in history)
    for identity in old_ids:
        if identity and identity != c.edition_id:
            effects, expanded = changes(
                session, store.local(session, study, identity), current, c.change
            )
            event.affected.extend(effects)
            if expanded:
                event.expanded_from.append(identity)


def check_uses(session, study, events, uses, records, dependencies):
    """Only actually cited inputs and declared products within this question."""
    from grammosaic.research.judgment_evolution import _products, calculation_scope, expansion_scope

    active = defaultdict(list)
    for (qid, _), event in latest(events).items():
        if event.affected or event.expanded_from:
            active[qid].append(event)
    if not active:
        return
    products = _products(session, study)
    projected = {}
    for key, use in uses.items():
        qid, identity = key
        if (
            qid not in active
            or use.position.scope_basis == "frozen"
            or use.position.status == "history"
        ):
            continue
        support = [identity] + [rid for rid in dependencies[key] if (qid, rid) not in uses]
        citations = [t for rid in support for t in records[rid].evidence_objects]
        for event in active[qid]:
            if event.id not in projected:
                scopes = []
                for change in event.affected:
                    for target, precise in calculation_scope(
                        session, study, change.target, products=products,
                        purpose=(qid, event.decision.purpose),
                    ):
                        scopes.append((target, precise and change.extent == "exact", False))
                for eid in event.expanded_from:
                    for target, fixed_rows in expansion_scope(
                        session, study, RecordTarget(kind="knowledge", id=eid), products=products,
                        purpose=(qid, event.decision.purpose),
                    ):
                        scopes.append((target, False, fixed_rows))
                projected[event.id] = scopes
            matches = [
                (bool(exact and ref.evidence_for(t)), t)
                for t, exact, whole_only in projected[event.id]
                for ref in citations
                if ref.overlaps(t) and not (whole_only and (ref.row_indices or ref.selection_ids))
            ]
            if not matches:
                continue
            precise, source = max(matches, key=lambda pair: pair[0])
            explanation = (
                "所用记录或判据已变。"
                if precise
                else "采用依据有变化，现有引用不能确定影响到哪些记录。"
            )
            use.require(
                ReviewCause(
                    id=event.id,
                    kind="condition" if precise else "uncertain",
                    reason=event.decision.purpose + "。" + explanation + event.reason,
                    source=source,
                )
            )
