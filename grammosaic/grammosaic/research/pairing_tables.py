"""Resolve a prior correspondence before a new measurement is considered."""

import json
import zlib

from sqlalchemy import select

from grammosaic.data.exploration.types import PairingReference, ResolvedPairing
from grammosaic.errors import ConflictError, InvalidInputError, NotFoundError
from grammosaic.research.pairing_sources import saved_dependencies
from grammosaic.storage.workspace import (
    CommonSampleRow,
    PairingScenarioPage,
    PairingScenarioRow,
    SampleFormationPage,
)


def decision_rows(session, study, sample_ref):
    """Read all frozen society decisions, including those without usable measurements."""
    pages = session.scalars(
        select(SampleFormationPage.rows)
        .where(
            SampleFormationPage.research_id == study,
            SampleFormationPage.sample_ref == sample_ref,
            SampleFormationPage.stage == "pairing_societies",
        )
        .order_by(SampleFormationPage.start)
    )
    for page in pages:
        yield from json.loads(zlib.decompress(page))


def _revise(session, study, origin, decisions):
    scenario = session.scalar(
        select(PairingScenarioRow.overview).where(
            PairingScenarioRow.research_id == study,
            PairingScenarioRow.sample_ref == origin.sample_ref,
            PairingScenarioRow.ref == origin.scenario_ref,
        )
    )
    if scenario is None:
        raise InvalidInputError("另选的配对方式须来自这份原表。")
    pages = session.scalars(
        select(PairingScenarioPage.rows)
        .where(
            PairingScenarioPage.research_id == study,
            PairingScenarioPage.scenario_ref == origin.scenario_ref,
            PairingScenarioPage.view == "changes",
        )
        .order_by(PairingScenarioPage.start)
    )
    changed = set()
    for page in pages:
        for row in json.loads(zlib.decompress(page)):
            key = row["society_key"]
            if key not in decisions or row["before_language_key"] != decisions[key]["language_key"]:
                raise ConflictError("配对变更与原表中的语言记录不符。")
            changed.add(key)
            picked = row["after_language_key"]
            evidence = row["candidate"] or {}
            decisions[key] = dict(
                language_key=picked,
                state="matched"
                if picked
                else "excluded_non_exact"
                if scenario["exact_only"]
                else "withheld_assignment",
                selected_candidate_id=evidence.get("candidate_id"),
                qualification=(evidence.get("relationship") or "research_assignment")
                if picked
                else None,
                basis=row["basis"],
            )
    if len(changed) != scenario["pages"]["changes"]:
        raise ConflictError("配对变更记录不完整，原表仍可查阅。")


def resolve_table(session, study, source: PairingReference) -> ResolvedPairing:
    basis = session.scalar(
        select(CommonSampleRow.basis).where(
            CommonSampleRow.research_id == study,
            CommonSampleRow.ref == source.sample_ref,
        )
    )
    if basis is None:
        raise NotFoundError("本研究中未找到这张配对表。")
    matching = basis["matching"]
    if not matching:
        raise InvalidInputError("请选择保留语言和社会对应关系的样本。")
    expected = next(
        s["society_count"] for s in basis["formation"]["stages"] if s["stage"] == "candidate_pairs"
    )
    decisions = {
        r["society_key"]: {"language_key": r["language_key"], **r["fixed_match"]}
        for r in decision_rows(session, study, source.sample_ref)
    }
    if len(decisions) != expected:
        raise ConflictError("配对记录不完整，无法确认原表中的对应关系。")
    if source.scenario_ref:
        _revise(session, study, source, decisions)
    return ResolvedPairing(
        origin=source,
        language_source=matching["language_source"],
        society_collection_id=matching["society_collection_id"],
        profile_id=matching["matching_id"],
        read_assets_id=basis["read_assets_id"],
        decisions=decisions,
        dependencies=saved_dependencies(session, study, source.sample_ref),
    )
