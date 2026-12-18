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
from grammosaic.data.sources.frozen import FrozenAssetChangedError
from grammosaic.errors import AssetChangedError, ConflictError, InvalidInputError, NotFoundError
from grammosaic.platform.contracts import Model
from grammosaic.research.common_samples import prepared_sample, save_sample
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

    @model_validator(mode="after")
    def distinct_columns(self):
        if self.outcome_id is not None and self.outcome_id not in self.material_ids:
            raise ValueError("Include this outcome in the material IDs of its analysis.")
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
    weighting: Literal["members", "equal_language"] = "members"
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
        scopes, weights, pending = {}, {}, {}
        for columns in dict.fromkeys([joint, *groups]):
            frame = _scope(population, columns)
            sample = select_population_sample(assets, frame, frame.observations, list(columns))
            weights[columns] = _index(sample, request.weighting)
            if freeze:
                pending[columns] = prepared_sample(frame, sample)
            scopes[columns] = _describe(
                sample, weights[columns], request.weighting, pending.get(columns)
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
        "joint": scopes[joint],
        "uses": [
            {
                "label": use.label,
                "outcome_id": use.outcome_id,
                **scopes[columns],
                "relative_to_joint": _overlap(
                    scopes[columns], scopes[joint], weights[columns], weights[joint]
                ),
            }
            for use, columns in zip(request.uses, groups, strict=True)
        ],
    }
    if not freeze:
        return result
    for index, use in enumerate(result["uses"], 1):
        use["mount"] = {**use["mount"], "name": f"use{index}"}
    ref = "design:" + _digest(result)
    result["design_ref"] = ref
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
