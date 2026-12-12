"""Saved inclusion execution and one-operation shared scientific result reader."""

import csv
import json
import math
from collections import Counter
from pathlib import Path

from research_methods import execution as storage
from research_methods.models.binary.execution import RUNNER as BINARY_RUNNER

from grammosaic.data.samples.foundation_context import open_analysis_context
from grammosaic.data.samples.frozen_review_types import FrozenLocation
from grammosaic.data.samples.language_area import language_area_options, read_language_areas
from grammosaic.data.samples.readable_utils import key
from grammosaic.data.sources.frozen import FrozenFiles
from grammosaic.modeling.methods import relationship_runtime as source_binding

from .inclusion_types import (
    INPUT_VERSION,
    RESULT_VERSION,
    InclusionAreaGroup,
    InclusionEstimate,
    InclusionGroup,
    InclusionInputView,
    InclusionLocation,
    InclusionMember,
    InclusionMemberPage,
    InclusionMemberQuery,
    InclusionPosterior,
    InclusionResultView,
)
from .relationship_types import Interval, LocatedFact

RUNNER = BINARY_RUNNER.with_name("inclusion_runner.R")


def _open_files(directory, version, expected_id, *, result=False):
    directory = Path(directory)
    manifest = json.loads((directory / "manifest.json").read_text())
    if (
        manifest["version"] != version
        or manifest["id"] != expected_id
        or manifest["id"] != key(version, manifest["files"])
    ):
        raise ValueError("Inclusion artifact identity or format differs")
    if any(Path(n).name != n for n in manifest["files"]):
        raise ValueError("Unsafe inclusion artifact inventory")
    required = (
        {"result.json", "members.csv", "fit.rds", "request.json"}
        if result
        else {"input.json", "data.csv", "phylogeny_basis.mtx"}
    )
    if not required <= manifest["files"].keys():
        raise ValueError("Inclusion artifact is missing required files")
    extras = [directory / "manifest.json"]
    if result:
        extras.append(directory / "state.json")
    guard = FrozenFiles({directory / n: d for n, d in manifest["files"].items()}, extra=extras)
    return manifest, guard


def _read_csv(path):
    with path.open() as handle:
        return list(csv.DictReader(handle))


def _relationship(meta):
    """Current inputs carry their exact, self-contained relationship definition."""
    if (
        meta.get("version") != INPUT_VERSION
        or "relationship_definition" not in meta
        or "source_bindings" not in meta
        or meta.get("phylogeny") != "exact_normalized_global_root_branch_increments"
    ):
        raise ValueError(
            "Current inclusion input requires its relationship definition, "
            "source bindings and global-root BM"
        )
    return meta["relationship_definition"]


def _input_view(m, definition, input_id):
    bindings = m["source_bindings"]
    return InclusionInputView(
        input_id=input_id,
        relationship_input_id=m["original_input_id"],
        source_preparation_id=bindings["source_preparation_id"],
        catalog_context_id=bindings["catalog_context_id"],
        **definition,
        population_id=bindings.get("population_id"),
        matching_id=bindings.get("matching_id"),
        tree_sha256=bindings["tree_sha256"],
        reference=m["reference"],
        language_observations=m["languages"],
        included_languages=m["included"],
        model=m["model"],
        intercept_prior=m["priors"]["alpha"],
        y_prior=m["priors"]["Y"],
        dependence_parameters=m["parameters"],
        source=InclusionLocation(input_id=input_id, artifact="input", pointer="/"),
    )


def read_inclusion_input_view(directory, *, expected_input_id, expected_relationship_input_id):
    directory = Path(directory)
    _, guard = _open_files(directory, INPUT_VERSION, expected_input_id)
    meta = json.loads((directory / "input.json").read_text())
    if meta["original_input_id"] != expected_relationship_input_id:
        raise ValueError("Inclusion input belongs to another relationship input")
    definition = _relationship(meta)
    view = _input_view(meta, definition, expected_input_id)
    rows = _read_csv(directory / "data.csv")
    if (
        len({r["language_object_key"] for r in rows}) != len(rows)
        or len(rows) != view.language_observations
    ):
        raise ValueError("Inclusion input language count differs")
    if sum(int(r["included"]) for r in rows) != view.included_languages:
        raise ValueError("Inclusion input selected count differs")
    for row in rows:
        if (
            row["included"] not in {"0", "1"}
            or row["y_code"] not in definition["y_codes"]
            or int(row["y"]) != definition["y_codes"][row["y_code"]]
        ):
            raise ValueError("Invalid original Y mapping or inclusion response")
        lat, lon = float(row["latitude"]), float(row["longitude"])
        if (
            not math.isfinite(lat)
            or not math.isfinite(lon)
            or not -90 <= lat <= 90
            or not -180 <= lon <= 180
        ):
            raise ValueError("Unavailable original language coordinates")
    guard.check()
    return view


class SavedInclusionReader:
    """Reuse verified files within this read operation; no cross-request cache."""

    def __init__(
        self,
        input_directory,
        result_directory,
        *,
        expected_input_id,
        expected_result_id,
        expected_relationship_input_id,
        catalog=None,
    ):
        self.input_id, self.result_id = expected_input_id, expected_result_id
        inp, output = Path(input_directory), Path(result_directory)
        self.input_directory, self.result_directory = inp, output
        _, ig = _open_files(inp, INPUT_VERSION, expected_input_id)
        _, rg = _open_files(output, RESULT_VERSION, expected_result_id, result=True)
        self.guards = [ig, rg]
        self.meta = json.loads((inp / "input.json").read_text())
        self.result = json.loads((output / "result.json").read_text())
        state = json.loads((output / "state.json").read_text())
        request = json.loads((output / "request.json").read_text())
        if (
            self.meta["original_input_id"] != expected_relationship_input_id
            or self.result["input_id"] != expected_input_id
            or request["input_id"] != expected_input_id
            or state["input_id"] != expected_input_id
            or state["status"] != "complete"
            or self.result["mode_status"] != 0
        ):
            raise ValueError("Inclusion result is incomplete or bound to another research input")
        self.definition = _relationship(self.meta)
        self._input = _input_view(self.meta, self.definition, self.input_id)
        self.input_rows = _read_csv(inp / "data.csv")
        self.raw_members = _read_csv(output / "members.csv")
        catalog_id = self._input.catalog_context_id
        self.catalog = (
            open_analysis_context(
                Path(self.meta["source_paths"]["catalog"]), expected_id=catalog_id
            )
            if catalog is None
            else catalog
        )
        if self.catalog.id != catalog_id:
            raise ValueError("Language Area catalog differs from the saved input catalog")
        self.areas = read_language_areas(
            self.catalog, [r["language_object_key"] for r in self.raw_members]
        )
        self.area_options = language_area_options(self.catalog)
        self.source_preparation_id = self._input.source_preparation_id
        self.members = [self._member(row, index) for index, row in enumerate(self.raw_members)]
        if len({m.language_key for m in self.members}) != len(self.members):
            raise ValueError("Repeated language in inclusion results")
        original = {r["language_object_key"]: r for r in self.input_rows}
        if len(original) != len(self.input_rows) or set(original) != {
            m.language_key for m in self.members
        }:
            raise ValueError("Inclusion members differ from original language observations")
        for raw, m in zip(self.raw_members, self.members, strict=True):
            numeric = {
                "y",
                "included",
                "paired_societies",
                "usable_societies",
                "latitude",
                "longitude",
            }
            if any(
                not math.isclose(float(raw[k]), float(v), rel_tol=1e-12, abs_tol=1e-12)
                if k in numeric
                else raw.get(k) != v
                for k, v in original[m.language_key].items()
            ):
                raise ValueError("Inclusion member changed an original input value")
            if (
                m.y != self.definition["y_codes"][m.y_code]
                or m.included != (m.usable_societies > 0)
                or m.usable_societies > m.paired_societies
            ):
                raise ValueError("Inclusion state or source Y mapping differs")
        n, selected = len(self.members), sum(m.included for m in self.members)
        if any(
            n != value["languages"] or selected != value["included"]
            for value in (self.meta, self.result)
        ):
            raise ValueError("Inclusion counts differ from language observations")
        if not math.isclose(self.result["observed_rate"], selected / n, rel_tol=1e-12):
            raise ValueError("Inclusion rate has a different denominator")
        self.check()

    def check(self):
        for guard in self.guards:
            guard.check()
        if hasattr(self, "catalog"):
            self.catalog.check()

    def _location(self, artifact, pointer):
        return InclusionLocation(
            input_id=self.input_id,
            result_id=None if artifact == "input" else self.result_id,
            artifact=artifact,
            pointer=pointer,
        )

    def _member(self, row, index):
        if row["included"] not in {"0", "1"}:
            raise ValueError("Invalid language inclusion state")
        area = self.areas[row["language_object_key"]]
        if (
            area["latitude"] is None
            or area["longitude"] is None
            or not math.isclose(
                area["latitude"], float(row["latitude"]), abs_tol=1e-12, rel_tol=1e-12
            )
            or not math.isclose(
                area["longitude"], float(row["longitude"]), abs_tol=1e-12, rel_tol=1e-12
            )
        ):
            raise ValueError(
                "Language Area adopted coordinates differ from fitted language coordinates"
            )
        return InclusionMember(
            language_key=row["language_object_key"],
            language_id=row["language_id"],
            language_name=row["language_name"] or None,
            family_root=row["family_root"] or None,
            language_area=area["area"],
            language_area_state=area["state"],
            area_source=FrozenLocation(
                source_preparation_id=self.source_preparation_id,
                catalog_context_id=self.catalog.id,
                artifact="catalog",
                pointer="/objects/" + row["language_object_key"] + "/geography",
            ),
            phylogeny_reference_id=row["phylogeny_reference_id"],
            latitude=float(row["latitude"]),
            longitude=float(row["longitude"]),
            y_code=row["y_code"],
            y=int(row["y"]),
            included=row["included"] == "1",
            paired_societies=int(row["paired_societies"]),
            usable_societies=int(row["usable_societies"]),
            probability=InclusionPosterior(
                mean=float(row["probability_mean"]),
                median=float(row["probability_median"]),
                q025=float(row["probability_q025"]),
                q975=float(row["probability_q975"]),
            ),
            phylogeny_effect_mean=float(row["phylogeny_effect_mean"]),
            spatial_effect_mean=float(row["spatial_effect_mean"]),
            spatial_group="higher" if float(row["spatial_effect_mean"]) > 0 else "lower",
            source=self._location("members", f"/{index}"),
        )

    def input_view(self) -> InclusionInputView:
        self.check()
        view = self._input.model_copy(deep=True)
        self.check()
        return view

    def _estimate(self, value, unit, meaning, pointer):
        return InclusionEstimate(
            posterior=InclusionPosterior.model_validate(value),
            unit=unit,
            meaning=meaning,
            source=self._location("result", pointer),
        )

    def result_view(self) -> InclusionResultView:
        from .inclusion_predictive import read_predictive_checks

        self.check()
        r = self.result
        checks = read_predictive_checks(self)

        def groups(field):
            values = []
            for group, data in r[field].items():
                members = [
                    m
                    for m in self.members
                    if (m.y_code if field == "by_Y" else (m.family_root or "__unknown__")) == group
                ]
                if (
                    len(members) != data["languages"]
                    or sum(m.included for m in members) != data["included"]
                ):
                    raise ValueError("Inclusion group counts differ from saved language members")
                if not math.isclose(
                    data["observed_rate"], data["included"] / data["languages"], rel_tol=1e-12
                ):
                    raise ValueError("Group inclusion rate differs")
                values.append(InclusionGroup(key=group, **data))
            if sum(g.languages for g in values) != len(self.members):
                raise ValueError("Saved inclusion grouping omits language observations")
            return values

        area_groups = self._area_groups()
        result = InclusionResultView(
            result_id=self.result_id,
            input=self.input_view(),
            inclusion_rate=r["observed_rate"],
            intercept=self._estimate(
                r["alpha"], "log_odds", "Y取对照码、依赖效应为零时的纳入log-odds", "/alpha"
            ),
            y_log_odds=self._estimate(
                r["Y_log_odds"],
                "log_odds",
                "控制谱系与语言位置后，Y事件相对对照的纳入log-odds差",
                "/Y_log_odds",
            ),
            y_odds_ratio=self._estimate(
                r["Y_OR"], "odds_ratio", "Y事件相对对照的纳入优势比；不是Y与X的关系OR", "/Y_OR"
            ),
            y_probability_positive=r["Y_probability_positive"],
            phylogeny_sigma=self._estimate(
                r["dependence"]["phylogeny_sigma"],
                "log_odds",
                "固定 EDGE 原全局根、原枝长、逐叶单位方差 BM 条件尺度；不是语系因果效应或方差占比",
                "/dependence/phylogeny_sigma",
            ),
            spatial_sigma=self._estimate(
                r["dependence"]["spatial_sigma"],
                "log_odds",
                "语言位置空间场的nominal尺度；不是最终纳入概率",
                "/dependence/spatial_sigma",
            ),
            spatial_range=self._estimate(
                r["dependence"]["spatial_range_km"],
                "km",
                "空间变化范围参数；不是固定配对距离阈值",
                "/dependence/spatial_range_km",
            ),
            by_y=groups("by_Y"),
            by_family=groups("by_family"),
            area_catalog_id=self.catalog.id,
            area_options=list(self.area_options),
            area_unknown_languages=sum(m.language_area is None for m in self.members),
            by_area=area_groups,
            interval=Interval(kind="bayesian_posterior"),
            fit_seconds=r["fit_seconds"],
            mode_status=r["mode_status"],
            warnings=r["warnings"],
            prior_predictive=checks[0].status,
            posterior_predictive=checks[1].status,
            predictive_checks=checks,
            limitations=[
                *[
                    text.replace(
                        "effective GB059 population",
                        "source-usable " + self.definition["y_id"] + " population",
                    ).replace(
                        "Prior and posterior predictive checks and interval calibration "
                        "not performed in this fit",
                        "区间校准未实施；当前先验／后验预测检查状态见predictive_checks。",
                    )
                    for text in r["limits"]
                ],
                "纳入概率描述固定联立结果，不是已知抽样概率；不自动调整关系模型或插补。",
                "语系汇总与空间/谱系场均值不附联合区间，不能据尺度比例作方差分解。",
                "空间高/低组以保存后验均值>0/<=0划分，未传播分组不确定性。",
            ],
            facts=[
                LocatedFact(
                    key="inclusion_by_area",
                    label="按语言采用位置Area的纳入概览",
                    value=[g.model_dump(mode="json") for g in area_groups],
                    pointer="/by_area",
                ),
                LocatedFact(
                    key="inclusion_population",
                    label="有效Y语言总体",
                    value=r["languages"],
                    pointer="/input/language_observations",
                ),
                LocatedFact(
                    key="included_languages",
                    label="最大化纳入语言",
                    value=r["included"],
                    pointer="/input/included_languages",
                ),
                LocatedFact(
                    key="inclusion_y_or",
                    label="Y事件与纳入的条件OR",
                    value=r["Y_OR"],
                    pointer="/y_odds_ratio/posterior",
                ),
            ],
        )
        self.check()
        return result

    def _area_groups(self):
        by_area = {area: [] for area in self.area_options}
        for member in self.members:
            by_area.setdefault(member.language_area, []).append(member)
        groups = []
        for area, members in by_area.items():
            n = len(members)
            included = sum(m.included for m in members)
            groups.append(
                InclusionAreaGroup(
                    area=area,
                    languages=n,
                    included=included,
                    not_included=n - included,
                    observed_rate=included / n if n else None,
                    posterior_mean_probability=sum(m.probability.mean for m in members) / n
                    if n
                    else None,
                    mean_phylogeny_logit=sum(m.phylogeny_effect_mean for m in members) / n
                    if n
                    else None,
                    mean_spatial_logit=sum(m.spatial_effect_mean for m in members) / n
                    if n
                    else None,
                )
            )
        return groups

    def page(self, query=None, *, offset=0, limit=50) -> InclusionMemberPage:
        self.check()
        if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError("Member pagination requires offset>=0 and limit 1..500")
        query = (
            InclusionMemberQuery() if query is None else InclusionMemberQuery.model_validate(query)
        )
        if query.family_roots is not None:
            unknown = set(query.family_roots) - {m.family_root for m in self.members}
            if unknown:
                raise ValueError(f"Unknown inclusion family roots: {sorted(unknown)}")
        if query.language_areas is not None:
            unknown = set(query.language_areas) - set(self.area_options)
            if unknown:
                raise ValueError(f"Unknown language Areas: {sorted(unknown)}")
        selected = [
            m
            for m in self.members
            if (query.family_roots is None or m.family_root in query.family_roots)
            and (query.language_areas is None or m.language_area in query.language_areas)
            and (query.area_known is None or (m.language_area is not None) == query.area_known)
            and (query.included is None or m.included == query.included)
            and (query.spatial_group is None or m.spatial_group == query.spatial_group)
        ]
        end = offset + limit
        page = InclusionMemberPage(
            area_catalog_id=self.catalog.id,
            input_id=self.input_id,
            result_id=self.result_id,
            population_languages=len(self.members),
            filtered_languages=len(selected),
            offset=offset,
            limit=limit,
            next_offset=end if end < len(selected) else None,
            members=[m.model_copy(deep=True) for m in selected[offset:end]],
        )
        self.check()
        return page

    def read_location(self, location):
        self.check()
        if (isinstance(location, InclusionLocation) and location.artifact == "predictive") or (
            isinstance(location, dict) and location.get("artifact") == "predictive"
        ):
            from .inclusion_predictive import read_inclusion_predictive_location

            location = InclusionLocation.model_validate(location)
            if location.input_id != self.input_id or (
                location.kind == "posterior" and location.result_id != self.result_id
            ):
                raise ValueError("Predictive source belongs to another input/result")
            parent = self.input_directory if location.kind == "prior" else self.result_directory
            value = read_inclusion_predictive_location(
                parent / "predictive" / location.kind,
                location,
                expected_input_id=self.input_id,
                expected_result_id=location.result_id,
            )
            self.check()
            return value
        if isinstance(location, FrozenLocation) or (
            isinstance(location, dict) and location.get("artifact") == "catalog"
        ):
            location = FrozenLocation.model_validate(location)
            if (
                location.catalog_context_id != self.catalog.id
                or location.source_preparation_id != self.source_preparation_id
            ):
                raise ValueError("Language Area source belongs to another preparation/catalog")
            parts = location.pointer.lstrip("/").split("/")
            if (
                len(parts) != 3
                or parts[0] != "objects"
                or parts[2] != "geography"
                or parts[1] not in self.areas
            ):
                raise ValueError("Unsupported language Area source pointer")
            value = self.catalog.by_key(parts[1])["geography"]
            self.check()
            return json.loads(json.dumps(value))
        location = InclusionLocation.model_validate(location)
        if location.input_id != self.input_id or (
            location.artifact != "input" and location.result_id != self.result_id
        ):
            raise ValueError("Inclusion source belongs to another input/result")
        value = {"input": self.meta, "result": self.result, "members": self.raw_members}[
            location.artifact
        ]
        if location.pointer != "/":
            for part in location.pointer.lstrip("/").split("/"):
                part = part.replace("~1", "/").replace("~0", "~")
                if isinstance(value, list):
                    if not part.isdecimal():
                        raise ValueError("Invalid inclusion member source index")
                    value = value[int(part)]
                else:
                    value = value[part]
        self.check()
        return json.loads(json.dumps(value))


def open_inclusion(
    input_directory,
    result_directory,
    *,
    expected_input_id,
    expected_result_id,
    expected_relationship_input_id,
    catalog=None,
):
    return SavedInclusionReader(
        input_directory,
        result_directory,
        expected_input_id=expected_input_id,
        expected_result_id=expected_result_id,
        expected_relationship_input_id=expected_relationship_input_id,
        catalog=catalog,
    )


def read_inclusion_result_view(
    input_directory,
    result_directory,
    *,
    expected_input_id,
    expected_result_id,
    expected_relationship_input_id,
    catalog=None,
) -> InclusionResultView:
    return open_inclusion(
        input_directory,
        result_directory,
        expected_input_id=expected_input_id,
        expected_result_id=expected_result_id,
        expected_relationship_input_id=expected_relationship_input_id,
        catalog=catalog,
    ).result_view()


def read_inclusion_members(
    input_directory,
    result_directory,
    query=None,
    *,
    offset=0,
    limit=50,
    expected_input_id,
    expected_result_id,
    expected_relationship_input_id,
) -> InclusionMemberPage:
    return open_inclusion(
        input_directory,
        result_directory,
        expected_input_id=expected_input_id,
        expected_result_id=expected_result_id,
        expected_relationship_input_id=expected_relationship_input_id,
    ).page(query, offset=offset, limit=limit)


def fit_inclusion_saved(
    input_directory,
    result_directory,
    *,
    expected_input_id,
    catalog=None,
    stop_requested=lambda: False,
    on_process_started=None,
):
    """Host supplies the explicit run intent; code changes do not block saved reads."""
    inp, output = Path(input_directory), Path(result_directory)
    storage.verify(inp, INPUT_VERSION, expected_input_id)
    meta = json.loads((inp / "input.json").read_text())
    read_inclusion_input_view(
        inp,
        expected_input_id=expected_input_id,
        expected_relationship_input_id=meta["original_input_id"],
    )
    from research_methods.models.binary.inclusion import fit_input

    fitted = fit_input(
        inp,
        output,
        expected_input_id=expected_input_id,
        run_r=storage.run_r,
        stop_requested=stop_requested,
        on_process_started=on_process_started,
        seal=False,
    )
    state = fitted["state"]
    try:
        if stop_requested():
            raise InterruptedError("Inclusion fit stopped before completion")
        manifest = storage.seal(output, RESULT_VERSION)
        if stop_requested():
            raise InterruptedError("Inclusion fit stopped before commit")
        state.update(status="complete", result_id=manifest["id"])
        storage.save(output / "state.json", state)
        view = read_inclusion_result_view(
            inp,
            output,
            catalog=catalog,
            expected_input_id=expected_input_id,
            expected_result_id=manifest["id"],
            expected_relationship_input_id=meta["original_input_id"],
        )
        if stop_requested():
            raise InterruptedError("Inclusion fit stopped during result read")
        return view
    except BaseException as error:
        state.update(
            status="stopped"
            if isinstance(error, (InterruptedError, KeyboardInterrupt))
            else "failed",
            reason=str(error),
        )
        storage.save(output / "state.json", state)
        raise


def prepare_inclusion_saved(
    reader,
    relationship_input_directory,
    output_directory,
    *,
    expected_relationship_input_id,
    resources,
    intercept_prior=None,
    y_prior=None,
    stop_requested=lambda: False,
):
    """Maximum inclusion for an existing ordinary v3 relationship input; no R preparation.

    Derived research inputs are consumed by the same saved reader, but their eligibility
    must be prepared by their explicit feature definition (e.g. frozen richness PCA).
    """
    from types import SimpleNamespace

    from research_methods.models.binary.inclusion import prepare_input

    from .additive_contracts import parse_specification
    from .additive_service import read_input
    from .additive_support import collect_support
    from .inclusion_core import language_states
    from .model_construction import GaussianPrior

    if stop_requested():
        raise InterruptedError("Inclusion preparation stopped before reading")
    alpha = (
        GaussianPrior(center=0, sd=1.5)
        if intercept_prior is None
        else GaussianPrior.model_validate(intercept_prior)
    )
    beta = (
        GaussianPrior(center=0, sd=1) if y_prior is None else GaussianPrior.model_validate(y_prior)
    )
    directory = Path(relationship_input_directory)
    original = read_input(directory, expected_input_id=expected_relationship_input_id)
    specification = parse_specification(original["specification"])
    if any(value is not None for value in specification.scope.model_dump().values()):
        raise ValueError("Maximum inclusion requires an unrestricted relationship scope")
    if (
        reader.source.id != original["bindings"]["source_preparation_id"]
        or reader.catalog.id != original["bindings"]["catalog_context_id"]
    ):
        raise ValueError("Inclusion source/catalog differs from the relationship input")
    facts = collect_support(reader, specification)
    contributions = json.loads((directory / "contributions.json").read_text())
    retained = {r["language_object_key"] for r in contributions}
    if retained != {r["language_object_key"] for r in facts["rows"]}:
        raise ValueError("Saved relationship sample differs from the common support core")
    x_ids = [term.variable_id for term in specification.terms]
    args = dict(y_id=specification.y_id, y_codes=specification.y_codes, x_ids=x_ids)
    if any(reader.header.multiple_observations.get(v) for v in [specification.y_id, *x_ids]):
        raise ValueError("Multiple original observations require resolution before inclusion")
    y_records = {}
    available = set()
    for row in reader.table.rows:
        code = row[specification.y_id]
        record = y_records.setdefault(row["language_id"], SimpleNamespace(code=code))
        if record.code != code:
            raise ValueError("Conflicting original language Y values")
        if row["society_id"] is not None and all(
            row[v + "__status"] == "usable" and row[v] is not None for v in x_ids
        ):
            available.add(row["society_id"])
    args.update(y_records=y_records, usable_society_ids=available)
    rows = language_states(reader.source, reader.catalog, retained, **args)
    common_counts = Counter(r["language_object_key"] for r in contributions)
    if any(r["usable_societies"] != common_counts[r["language_object_key"]] for r in rows):
        raise ValueError(
            "Relationship analysis excludes source-usable contributions; maximum inclusion differs"
        )
    if stop_requested():
        raise InterruptedError("Inclusion preparation stopped before numerical construction")
    bm, _ = source_binding.build_phylogeny(reader.catalog, rows)
    reader.check()
    output = Path(output_directory)
    definition = dict(
        y_id=specification.y_id,
        y_codes=specification.y_codes,
        x_ids=x_ids,
        society_collection_id=specification.society_collection_id,
    )
    resource = directory / "prepared.rds"
    prepare_input(
        output,
        rows=rows,
        bm=bm,
        parameters=original["specification"]["parameters"],
        priors=dict(alpha=alpha.model_dump(mode="json"), Y=beta.model_dump(mode="json")),
        numerical_resource_path=resource,
        metadata=dict(
            relationship_definition=definition,
            original_input_id=expected_relationship_input_id,
            source_bindings=original["bindings"],
            source_paths=original["source_paths"],
            reference=(
                "all source-usable Y original language records; "
                "fixed social assignment; maximum common availability"
            ),
        ),
        stop_requested=stop_requested,
        seal=False,
    )
    if stop_requested():
        raise InterruptedError("Inclusion preparation stopped before saving")
    reader.check()
    manifest = storage.seal(output, INPUT_VERSION)
    return read_inclusion_input_view(
        output,
        expected_input_id=manifest["id"],
        expected_relationship_input_id=expected_relationship_input_id,
    )


def read_inclusion_location(
    input_directory,
    result_directory,
    location,
    *,
    expected_input_id,
    expected_result_id,
    expected_relationship_input_id,
):
    return open_inclusion(
        input_directory,
        result_directory,
        expected_input_id=expected_input_id,
        expected_result_id=expected_result_id,
        expected_relationship_input_id=expected_relationship_input_id,
    ).read_location(location)
