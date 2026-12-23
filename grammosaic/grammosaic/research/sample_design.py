"""Explicit, versioned sample formation without a downstream execution request."""

import hashlib
import json
from math import fsum
from typing import Literal

from pydantic import Field, model_validator
from sqlalchemy.dialects.sqlite import insert

from grammosaic.app.storage import SampleDesignRow
from grammosaic.data.exploration.formation import FORMATION_VERSION
from grammosaic.data.exploration.sampling import contribution_weights, select_population_sample
from grammosaic.data.exploration.types import MatchingLanguageSource
from grammosaic.data.observation_units import LANGUAGE, SOCIETY
from grammosaic.data.sources.frozen import FrozenAssetChangedError
from grammosaic.errors import AssetChangedError, ConflictError, InvalidInputError, NotFoundError
from grammosaic.platform.contracts import Model
from grammosaic.research.common_samples import prepared_sample, save_sample
from grammosaic.research.comparison_target import (
    CountingUnit,
    GroupContrast,
    Weighting,
    question_version,
)
from grammosaic.research.contribution_readings import contribution_summary
from grammosaic.research.material_description import read_material_population
from grammosaic.research.measurement_interpretations import exploration_inputs
from grammosaic.research.objects import ResearchExplorationQuery
from grammosaic.research.transforms import saved_products


class SampleUse(Model):
    label: str = Field(min_length=1)
    material_ids: list[str] = Field(
        min_length=1,
        description="All saved material IDs needed for this analysis, including any outcome.",
    )
    outcome_id: str | None = Field(
        default=None,
        description="Optional outcome among material_ids. Descriptions need no outcome.",
    )

    joint_exposure: str | None = Field(
        default=None,
        min_length=1,
        description="Only for a joint exposure hypothesis. State the evidence and how multiple "
        "societies jointly inform a single measured language outcome. Omit for counts and "
        "alternatives.",
    )
    unit: CountingUnit | None = Field(
        default=None,
        description="Whose quantity is described. Defaults to the outcome's original unit, "
        "otherwise the sample unit. A pair need not be an independent observation.",
    )
    category: str | None = Field(
        default=None, min_length=1, description="Exact outcome code for a proportion."
    )
    contrast: GroupContrast | None = Field(
        default=None, description="Group by another material ID. Comparison minus reference."
    )
    denominator: str | None = Field(
        default=None, min_length=1, description="Intended eligibility in words, not a data filter."
    )

    @model_validator(mode="after")
    def distinct_columns(self):
        if self.outcome_id is not None and self.outcome_id not in self.material_ids:
            raise ValueError("Include this outcome in the material IDs of its analysis.")
        if (self.category or self.contrast) and not self.outcome_id:
            raise ValueError("Name the outcome for a category or group comparison.")
        if self.contrast and (
            self.contrast.column not in self.material_ids or self.contrast.column == self.outcome_id
        ):
            raise ValueError("Group on a distinct material in this use.")
        if len(set(self.material_ids)) != len(self.material_ids):
            raise ValueError("Use each material once in an analysis.")
        return self


class SampleDesign(Model):
    mode: Literal["preview", "freeze", "read"] = "preview"
    uses: list[SampleUse] = Field(
        default_factory=list,
        description="One entry per use. Joint support requires all distinct materials.",
    )
    target_population: str | None = Field(
        default=None,
        min_length=1,
        description="Intended population in words, separate from observed coverage.",
    )
    question_id: str | None = Field(
        default=None, min_length=1, description="Optional study question for all these uses."
    )
    weighting: Weighting | None = Field(
        default=None,
        description="Optional explicit allocation. For language comparisons, "
        "the default divides one vote across each language's retained pairs.",
    )
    matching_language_source: MatchingLanguageSource | None = None
    society_collection_id: str | None = None
    preview_id: str | None = Field(
        default=None, description="If freezing a particular preview, bind its version."
    )
    design_ref: str | None = Field(
        default=None, description="For read only. Reopen the saved design unchanged."
    )

    @model_validator(mode="after")
    def distinct_uses(self):
        if self.mode == "read":
            if not self.design_ref or self.model_fields_set - {"mode", "design_ref"}:
                raise ValueError("Read with mode and saved design_ref only.")
        elif self.design_ref or not self.uses or self.preview_id and self.mode != "freeze":
            raise ValueError(
                "Provide uses for a preview or freeze, optionally binding a preview at freeze."
            )
        if len({u.label.strip() for u in self.uses if u.label.strip()}) != len(self.uses):
            raise ValueError("Give each use a distinct name.")
        return self


def _digest(value):
    data = json.dumps(
        value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(data.encode()).hexdigest()


def _scope(population, columns):
    """Restrict the already resolved population. A missing, unused column cannot remove a member."""
    cards = [c for c in population.variables if c.column_id in columns]
    units = {card.unit for card in cards}
    if "external_record" in units:
        raise InvalidInputError(
            "Connect external rows to identified language or society objects first."
        )
    query = population.query.model_copy(
        update={
            "variables": list(dict.fromkeys(c.variable_id for c in cards)),
            "column_ids": list(columns),
            "sample_column_ids": list(columns),
            "matching_language_source": population.query.matching_language_source
            if len(units) > 1
            else None,
            "society_collection_id": (
                population.query.society_collection_id
                if "original_society_record" in units
                else None
            ),
        }
    )
    return population.model_copy(
        update={
            "query": query,
            "variables": cards,
            "observations": [r for r in population.observations if r.column_id in columns],
        }
    )


def _use_target(use, population, request, version):
    cards = {c.column_id: c for c in population.variables if c.column_id in use.material_ids}
    units = {c.unit for c in cards.values()}
    outcome = cards.get(use.outcome_id)
    inferred = outcome.unit if outcome else next(iter(units)) if len(units) == 1 else None
    unit = use.unit or {LANGUAGE: "language", SOCIETY: "society"}.get(inferred, "pair")
    if (unit == "pair" and len(units) < 2) or (
        unit != "pair" and {"language": LANGUAGE, "society": SOCIETY}[unit] not in units
    ):
        raise InvalidInputError("The requested counting unit is absent from this use.")
    for column, codes in (
        (use.outcome_id, [use.category] if use.category else []),
        (use.contrast.column, [use.contrast.reference, use.contrast.comparison])
        if use.contrast
        else (None, []),
    ):
        if not codes:
            continue
        card = cards[column]
        levels = (
            {str(c.code) for c in card.measurement.value_domain.categories}
            if card.measurement
            else set()
        )
        if not levels:
            levels = {
                str(r.value)
                for r in population.observations
                if r.column_id == column and r.value is not None
            }
        if card.distribution_kind == "continuous" or not set(codes) <= levels:
            raise InvalidInputError(f"Choose category codes defined for {column}.")
    if use.joint_exposure is not None and (
        not use.joint_exposure.strip()
        or unit != "language"
        or not outcome
        or outcome.unit != LANGUAGE
        or SOCIETY not in units
    ):
        raise InvalidInputError(
            "Joint exposure needs a language outcome, its societies and a basis."
        )
    target = {
        "joint_exposure": use.joint_exposure,
        "question_id": request.question_id,
        "question_version": version,
        "population": request.target_population,
        "unit": unit,
        "outcome_id": use.outcome_id,
        "quantity": "proportion"
        if use.category
        else "mean"
        if outcome and outcome.distribution_kind == "continuous"
        else "distribution",
        "category": use.category,
        "denominator": use.denominator,
        "contrast": use.contrast.model_dump() if use.contrast else None,
    }
    return {k: v for k, v in target.items() if v is not None}


def _index(sample, weighting):
    members = sample["members"]
    if weighting == "equal_language" and sample["basis"] == "society_equal":
        raise InvalidInputError(
            "An unpaired society set has no language weights. Use member counts."
        )
    weights = contribution_weights(members, weighting)
    return {
        (row["language_key"], row["society_key"]): weight
        for row, weight in zip(members, weights, strict=True)
    }


def _describe(sample, weights, weighting, pending):
    item = {
        "columns": sample["sample_column_ids"],
        "unit": {
            "language_equal": "original_language",
            "language_equal_paired": "language_society_pair",
            "society_equal": "original_society",
        }[sample["basis"]],
        "matching_source": (sample["matching"] or {}).get("language_source"),
        "members": len(weights),
        "languages": sample["counts"]["language_count"],
        "societies": sample["counts"]["society_count"],
        "weighting": weighting,
        "total_weight": fsum(weights.values()),
    }
    if pending is not None:
        item.update(
            sample_ref=pending.ref,
            mount={
                "kind": "common_sample",
                "name": "members",
                "sample_ref": pending.ref,
                "weighting": weighting,
            },
        )
    return item


def _overlap(one, joint, own_weights, shared_weights):
    # Counts are comparable only at the same level and on the same fixed anchor.
    if one["unit"] != joint["unit"] or one["matching_source"] != joint["matching_source"]:
        return {"comparison": "different_unit_or_anchor"}
    common = own_weights.keys() & shared_weights.keys()
    return {
        "comparison": "same_unit",
        "retained": len(common),
        "only_in_use": len(own_weights) - len(common),
        "only_in_joint": len(shared_weights) - len(common),
        "retained_reweighted": sum(own_weights[k] != shared_weights[k] for k in common),
    }


def form_sample(service, owner, research_id, request: SampleDesign):
    with service.database.session() as session:
        record = service.owned(session, owner, research_id)
        if request.mode == "read":
            row = session.get(SampleDesignRow, (research_id, request.design_ref))
            if row is None:
                raise NotFoundError("本研究中未找到这份样本形成方案。")
            return row.description["receipt"]
        version_number = question_version(session, research_id, request.question_id)
        groups = [tuple(sorted(u.material_ids)) for u in request.uses]
        joint = tuple(sorted(set().union(*groups)))
        query = ResearchExplorationQuery(
            variables=list(joint),
            matching_language_source=request.matching_language_source,
            society_collection_id=request.society_collection_id,
        )
        inputs = exploration_inputs(session, research_id, record.payload, query)
        products = saved_products(session, research_id)
    freeze = request.mode == "freeze"
    try:
        assets = service.exploration_assets()
        population = read_material_population(
            assets,
            service.evidence,
            query,
            inputs,
            products,
            include_formation_sources=freeze,
            joint_design=True,
        )
        version = {
            "formation": FORMATION_VERSION,
            "assets": population.read_assets_id,
            "question_version": version_number,
            "adoptions": {
                c.column_id: [c.adoption.model_dump(), c.scope, c.included_codes]
                for c in population.variables
            },
        }
        design = request.model_dump(mode="json", exclude={"mode", "design_ref", "preview_id"})
        for item, keys in zip(design["uses"], groups, strict=True):
            item["material_ids"] = list(keys)
        preview_id = "sample-preview:" + _digest([version, design])
        if request.preview_id and request.preview_id != preview_id:
            raise ConflictError("样本方案、材料采用版本或底本已变化，请先查看新的可用范围。")
        targets = [_use_target(use, population, request, version_number) for use in request.uses]
        rules = [
            request.weighting or ("equal_language" if t["unit"] == "language" else "members")
            for t in targets
        ]
        # Mixed questions share membership, never an implied common estimator.
        joint_rule = rules[0] if len(set(rules)) == 1 else "members"
        samples, pending = {}, {}
        for columns in dict.fromkeys([joint, *groups]):
            frame = _scope(population, columns)
            sample = select_population_sample(assets, frame, frame.observations, list(columns))
            samples[columns] = sample
            if freeze:
                pending[columns] = prepared_sample(frame, sample)

        def describe(columns, rule):
            weights = _index(samples[columns], rule)
            return _describe(samples[columns], weights, rule, pending.get(columns)), weights

        shared, _ = describe(joint, joint_rule)
        uses = []
        for use, columns, target, rule in zip(request.uses, groups, targets, rules, strict=True):
            scope, own = describe(columns, rule)
            overlap = _overlap(
                scope,
                shared,
                own,
                _index(samples[joint], rule) if scope["unit"] == shared["unit"] else {},
            )
            uses.append(
                dict(
                    label=use.label,
                    outcome_id=use.outcome_id,
                    target=target,
                    **(
                        {
                            "outcome_support": contribution_summary(
                                samples[columns]["members"], use.outcome_id
                            )
                        }
                        if use.outcome_id and scope["unit"] == "language_society_pair"
                        else {}
                    ),
                    **scope,
                    relative_to_joint=overlap,
                )
            )
    except FrozenAssetChangedError as error:
        raise AssetChangedError(str(error)) from error

    result = {
        "state": "frozen" if freeze else "preview",
        "preview_id": preview_id,
        "formation_version": FORMATION_VERSION,
        "target_population": request.target_population,
        "society_collection_id": population.query.society_collection_id,
        "society_collection_basis": (
            "specified"
            if request.society_collection_id
            else "only_shared_source_population"
            if population.query.society_collection_id
            else None
        ),
        "joint": shared,
        "uses": uses,
    }
    if not freeze:
        return result
    for index, use in enumerate(result["uses"], 1):
        use["mount"] = {**use["mount"], "name": f"use{index}"}
    ref = "design:" + _digest(result)
    result["design_ref"] = ref
    for use in uses:
        binding = {"design_ref": ref, "use": use["label"]}
        use["mount"]["design"] = binding
        if contrast := use["target"].get("contrast"):
            use["support_read"] = {
                "tool": "exploration.diagnose",
                "arguments": {
                    "sample_ref": use["sample_ref"],
                    "audit": {
                        "base": "joint",
                        "outcome": use["target"]["outcome_id"],
                        "contrast": {
                            "column_id": contrast["column"],
                            "codes": [contrast["reference"], contrast["comparison"]],
                        },
                    },
                },
            }
        use["selection"] = {"sample_ref": use["sample_ref"], "design": binding}
        if use["unit"] == shared["unit"] and use["sample_ref"] != shared["sample_ref"]:
            use["joint_selection"] = {"sample_ref": shared["sample_ref"], "design": binding}
    if len(uses) == 1:
        shared["mount"]["design"] = uses[0]["mount"]["design"]
    with service.database.session() as session:
        service.require_owner(session, owner, research_id)
        for prepared in pending.values():
            save_sample(session, research_id, prepared)
        session.execute(
            insert(SampleDesignRow)
            .values(
                research_id=research_id,
                ref=ref,
                joint_ref=pending[joint].ref,
                description={"rule": design, "version": version, "receipt": result},
            )
            .on_conflict_do_nothing()
        )
        session.commit()
    return result
