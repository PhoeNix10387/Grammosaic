"""Native tool contracts bind issued scientific identities at the tool boundary."""

import json
from uuid import NAMESPACE_URL, uuid5

from grammosaic.app.evidence.references import resolve
from grammosaic.app.relationships.contracts import can_start_predictive
from grammosaic.assistant.tools.capability_routes import OBJECT_READERS
from grammosaic.assistant.tools.types import CODE_WORKSPACE_READ_ACTIONS
from grammosaic.assistant.workflows.advice import native_choice_schema
from grammosaic.errors import ConflictError, InvalidInputError, NotFoundError
from grammosaic.modeling.methods.relationship_types import ArtifactLocation
from grammosaic.research.materials import excluded
from grammosaic.research.transforms import product_sha256

RECEIPT_READERS = frozenset().union(
    *OBJECT_READERS.values(),
    {
        "analysis.contributions",
        "exploration.pairing",
        "exploration.missing_records",
        "exploration.pairing_compare",
        "exploration.masked_prediction",
        "exploration.imputation",
        "exploration.sensitivity",
        "analysis.job",
        "analysis.measurement",
        "analysis.plan",
        "code.artifact",
        "code.workspace",
        "data.availability",
        "data.wide_schema",
        "evidence.find_passages",
        "evidence.result",
        "literature.catalogue",
        "web.fetch",
        "research.history",
        "research.memory",
        "research.record.read",
        "research.worker.read",
        "variables.source",
        "workspace.plan.frozen_observations",
        "workspace.requirement.read",
    },
)


def opening_tools(permitted, references=()):
    """Expose operations with an identified input in the attached or current objects."""
    names = set()
    for reference in references:
        kind = reference["kind"]
        names.update(OBJECT_READERS.get(kind, ()))
        if kind == "common_sample":
            names.update(("exploration.sensitivity", "exploration.masked_prediction", "exploration.imputation"))
        if kind == "code" and (artifact := (reference.get("request") or reference).get("artifact_name")):
            names.add("code.artifact")
            run = reference.get("value") or {}
            if run.get("status") == "succeeded" and artifact.lower().endswith(".csv") and any(
                item.get("name") == artifact for item in run.get("artifacts", [])
            ):
                names.add("chart.save")
    return sorted(names & set(permitted))


def direct_readers(permitted, *projections):
    """Expose permitted native readers advertised by host-projected receipts."""
    remaining = set(permitted) & RECEIPT_READERS
    names = set()

    def add(name):
        if name in remaining:
            remaining.remove(name)
            names.add(name)

    pending = list(projections)
    while pending and remaining:
        value = pending.pop()
        if isinstance(value, (list, tuple)):
            pending.extend(item for item in value if isinstance(item, dict))
            continue
        if not isinstance(value, dict):
            continue
        if isinstance(value.get("sample_ref"), str):
            add("exploration.sample")
            add("exploration.masked_prediction")
            add("exploration.sensitivity")
            add("exploration.imputation")
            if value.get("matching") or value.get("view") in {"quality", "evidence"}:
                add("exploration.pairing")
                if value.get("view") in {"quality", "evidence"}:
                    add("exploration.pairing_compare")
        if value.get("scenario_ref"):
            add("exploration.pairing")
        tool = value.get("tool")
        if isinstance(tool, str) and isinstance(value.get("arguments"), dict):
            add(tool)
            continue
        if isinstance(tool, str) and isinstance(value.get("result_ref"), str):
            add("evidence.result")
            if tool == "evidence.find_passages":
                add(tool)
            if tool == "evidence.sources" and any(
                item.get("available_for_writing") and item.get("tool") in {
                    "literature.contents", "literature.read", "web.fetch", "research.files"
                }
                for item in (value.get("data") or {}).get("items", [])
            ):
                add("evidence.find_passages")
            if tool == "literature.web" and not value.get("available_for_writing"):
                add("web.fetch")
        if tool in ("literature.keyword", "literature.hybrid", "code.list"):
            data = value.get("data") or {}
            items = data.get("items") or []
            if data.get("view") == "passage_matches" and any(
                item.get("source_ref") for item in items
            ):
                add("literature.read")
            if tool == "code.list":
                if any(item.get("id") or item.get("run_id") for item in items):
                    add("code.read")
                if any(item.get("artifacts") or item.get("artifact_name") for item in items):
                    add("code.artifact")
        if value.get("version") == "owned-wide-relationship-job-v1" and value.get("id"):
            add("analysis.job")
            if value.get("input_id"):
                add("analysis.input")
            if value.get("result_handle"):
                add("analysis.result")
        if value.get("id") and {"phase", "analysis_requested"} <= value.keys():
            add("analysis.job")
        # Visit the projected navigation, skipping raw payload fields.
        for key, item in value.items():
            if key in {
                "arguments", "input", "content", "rows", "draws", "columns", "units", "passages",
            }:
                continue
            if isinstance(item, (dict, list, tuple)):
                pending.append(item)
    return sorted(names)


class NativeBindings:
    """Domain bindings shared by schema publication and validated host invocation."""

    def source_location(self, reference):
        reference = self.handles.decode(reference)
        if reference not in self.handles.locations.values():
            raise ValueError("Select an issued source evidence reference")
        value = resolve(self.ctx.results, reference)
        if isinstance(value, dict) and value.get("status") == "ok":
            value = (value.get("data") or {}).get("value")
        if isinstance(value, dict):
            value = value.get("source", value.get("location", value))
        location = ArtifactLocation.model_validate(value, strict=True).model_dump()
        return location

    def model_arguments(self, name, schema):
        if name == "workspace.plan.save":
            schema["properties"]["variables"] = {
                "type": "array",
                "items": {"type": "string"},
                "description": (
                    "Select saved material IDs or measurement IDs with a single saved material. "
                    "Use the material ID to choose between multiple adopted readings."
                ),
            }
        if name in {"analysis.stop_job", "analysis.predictive.retry"}:
            schema["properties"].pop("expected_generation", None)
            schema["required"] = [
                f for f in schema.get("required", []) if f != "expected_generation"
            ]
        if "operation_id" in schema.get("properties", {}) and self.tools.tools[name].effect in {
            "research_action",
            "workspace_write",
        }:
            schema["properties"].pop("operation_id")
            schema["required"] = [f for f in schema.get("required", []) if f != "operation_id"]
        if name == "analysis.location":
            return {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "input_job_id": {"type": "string"},
                    "result_id": {"anyOf": [{"type": "string"}, {"type": "null"}]},
                    "evidence_ref": {
                        "type": "string",
                        "description": (
                            "Select already-read source evidence. "
                            "The host copies its original location and frozen IDs."
                        ),
                    },
                },
                "required": ["evidence_ref", "input_job_id", "result_id"],
            }
        return schema

    def trusted_arguments(self, name, arguments):
        args = dict(arguments)
        if name == "research.worker.start" and "references" in args:
            references = [dict(reference) for reference in args["references"]]
            for reference in references:
                pattern = reference.get("missing_pattern")
                if isinstance(pattern, list):
                    reasons = {item["column_id"]: item["reason"] for item in pattern}
                    if len(reasons) != len(pattern):
                        raise ValueError(
                            "Each selected column must have a single missingness reason"
                        )
                    reference["missing_pattern"] = reasons
            args["references"] = references
        if name == "workspace.plan.save" and "variables" in args:
            args["variables"] = self.material_values(args["variables"])
        if name.startswith("inclusion.") and name not in {"inclusion.list", "inclusion.source"}:
            jobs = {}
            for result in self.ctx.results.values():
                if result.get("status") != "ok":
                    continue
                value = result.get("data", {}).get("value", {})
                if result["tool"] == "inclusion.list":
                    jobs.update((job["id"], job) for job in value["jobs"])
                elif result["tool"] == "inclusion.result":
                    jobs[value["job"]["id"]] = value["job"]
                elif result["tool"] == "analysis.job" and value.get("kind") == "inclusion":
                    jobs[value["id"]] = value
            job_id = args.get("job_id")
            attached = any(
                reference["kind"] == "inclusion" and reference["request"]["job_id"] == job_id
                for reference in self.ctx.references
            )
            if not attached and jobs.get(job_id, {}).get("status") != "succeeded":
                raise ValueError("Select an attached or read, succeeded inclusion job")
        if name == "workspace.plan.save":
            materials = args.get("variables", [])
            if isinstance(args.get("objective"), dict):
                args["objective"] = self.plan_objective(args["objective"], materials)
            if isinstance(args.get("definition"), dict):
                args["definition"] = self.plan_definition(args["definition"], materials)
        if name == "workspace.proposal.create":
            target = dict(args["target"])
            args["target"] = target
            if target["kind"] == "measurements":
                known = self.measurement_references()
                if any(
                    not isinstance(identity, str) or identity not in known
                    for identity in target["measurements"]
                ):
                    raise ValueError(
                        "Choose measurement IDs from read definitions or saved choices"
                    )
                target["measurements"] = [known[identity] for identity in target["measurements"]]
            updates = [dict(update) for update in target.get("updates", [])]
            for update in updates:
                if update["field"] == "variables":
                    update["value"] = self.material_values(update["value"])
            if target["kind"] == "plan":
                target["updates"] = self.plan_updates(target["plan_id"], updates)
        if name in {"analysis.stop_job", "analysis.predictive.retry"}:
            job = self.read_jobs().get(args.get("job_id"))
            if job is None or "expected_generation" in args:
                raise ValueError(
                    "Select an owned job whose actual status was read; host supplies generation"
                )
            args["expected_generation"] = job["generation"]
            if name == "analysis.predictive.retry" and (
                job.get("status") != "succeeded"
                or not can_start_predictive(args.get("kind"), (job.get("predictive") or {}).get(args.get("kind")))
            ):
                raise ValueError("Select an uncomputed prior check or an original failed or stopped predictive check")
        if (
            self.tools.tools[name].effect in {"research_action", "workspace_write"}
            and "operation_id" in self.tools.tools[name].input.model_fields
        ):
            if "operation_id" in args:
                raise ValueError("operation_id is supplied by the host, not model arguments")
            nonce = json.dumps(
                [
                    self.ctx.owner,
                    self.ctx.research_id,
                    self.ctx.task_id,
                    self.ctx.task_generation,
                    name,
                    args,
                ],
                sort_keys=True,
                ensure_ascii=False,
            )
            args.setdefault("operation_id", str(uuid5(NAMESPACE_URL, nonce)))
        if name == "analysis.location" and "evidence_ref" in args:
            if set(args) != {"evidence_ref", "input_job_id", "result_id"}:
                raise ValueError(
                    "Source selection requires evidence_ref and explicit owned reader IDs"
                )
            location = self.source_location(args.pop("evidence_ref"))
            args.update(location=location)
        return args

    @staticmethod
    def term_code_ids(term):
        return [*term.get("code_ids", []), *(term.get("ordered_code_ids") or [])]

    @staticmethod
    def plan_measurement(identity, materials):
        if identity is None:
            return None
        for material in materials:
            if identity == material["id"]:
                return material["measurement"]["id"]
        if any(identity == material["measurement"]["id"] for material in materials):
            return identity
        raise ValueError(
            f"Plan variable {identity!r} must identify a selected material or its measurement"
        )

    def plan_objective(self, objective, materials):
        if "focus_variable_ids" not in objective:
            return objective
        return {
            **objective,
            "focus_variable_ids": [
                self.plan_measurement(identity, materials)
                for identity in objective["focus_variable_ids"]
            ],
        }

    def plan_term(self, term, materials, known):
        identity = self.plan_measurement(term["variable_id"], materials)
        allowed = known.get(identity, set())
        for code in self.term_code_ids(term):
            if not isinstance(code, str) or code not in allowed:
                raise ValueError(self.plan_code_error(code, allowed, materials, identity))
        return {**term, "variable_id": identity}

    def plan_definition(self, definition, materials):
        definition = dict(definition)
        terms = definition.get("terms", [])
        known = (
            self.source_codes(materials)
            if definition.get("y_codes") or any(self.term_code_ids(term) for term in terms)
            else {}
        )
        if "y_id" in definition:
            definition["y_id"] = self.plan_measurement(definition["y_id"], materials)
        if "y_codes" in definition:
            definition["y_codes"] = self.code_mapping(
                definition["y_codes"],
                known.get(definition.get("y_id"), set()),
                materials=materials,
                identity=definition.get("y_id"),
            )
        if "terms" in definition:
            definition["terms"] = [self.plan_term(term, materials, known) for term in terms]
        for field in ("family_heterogeneity", "family_decomposition"):
            value = definition.get(field)
            if value is None:
                continue
            focal = value.get("coefficient") if field == "family_heterogeneity" else value
            if focal is None:
                continue
            focal = {
                **focal,
                "focal_variable_id": self.plan_measurement(focal["focal_variable_id"], materials),
            }
            definition[field] = (
                {**value, "coefficient": focal} if field == "family_heterogeneity" else focal
            )
        return definition

    def plan_updates(self, plan_id, updates):
        plan = next(
            (plan for plan in self.ctx.research.get("plans", []) if plan["id"] == plan_id), None
        )
        if plan is None:
            raise ValueError("Select a current owned plan")
        values = {update["field"]: update["value"] for update in updates}
        materials = values.get("variables", plan["variables"])
        known = (
            self.source_codes(materials)
            if values.get("definition.y_codes")
            or any(
                update["field"] == "definition.terms"
                and update["value"]
                and self.term_code_ids(update["value"])
                for update in updates
            )
            else {}
        )
        for update in updates:
            field, value = update["field"], update["value"]
            if field == "definition.y_id":
                update["value"] = self.plan_measurement(value, materials)
            elif field == "definition.y_codes":
                y_id = values.get("definition.y_id", plan["definition"].get("y_id"))
                identity = self.plan_measurement(y_id, materials) if value else None
                update["value"] = self.code_mapping(
                    value, known.get(identity, set()), materials=materials, identity=identity
                )
            elif field == "definition.terms":
                update["variable_id"] = self.plan_measurement(
                    update["variable_id"], materials if value is not None else plan["variables"]
                )
                if value is not None:
                    update["value"] = self.plan_term(value, materials, known)
            elif field == "objective":
                update["value"] = self.plan_objective(value, materials)
        return updates

    def source_results(self):
        """Follow host-authored evidence readers to the owned original result."""
        from grammosaic.assistant.tasks.session import saved_evidence

        seen = set()
        for root in self.ctx.results:
            while root not in seen:
                seen.add(root)
                result = self.ctx.results.get(root)
                if result is None:
                    try:
                        result = saved_evidence(
                            self.tools.service, self.ctx.owner, self.ctx.research_id, root
                        )
                    except NotFoundError:
                        break
                if result["status"] != "ok":
                    break
                if result["tool"] != "evidence.result":
                    yield result
                    break
                root = result["input"]["result_ref"].partition("#")[0]

    def source_codes(self, materials):
        exclusions = self.ctx.research.get("exclusions", [])
        selected_materials = {
            item["measurement"]["id"]: item
            for item in materials
            if not any(excluded(entry, item) for entry in exclusions)
        }
        selected = {
            identity: item["measurement"]
            for identity, item in selected_materials.items()
            if not item.get("adoption")
        }
        adopted = {
            identity: item for identity, item in selected_materials.items() if item.get("adoption")
        }
        codes = {identity: set() for identity in selected_materials}
        if adopted:
            from grammosaic.research.measurement_interpretations import saved_reading, store_for
            from grammosaic.research.plan_defaults import substantive_codes

            service = self.tools.service
            try:
                with service.database.session() as session:
                    service.owned(session, self.ctx.owner, self.ctx.research_id)
                    store = store_for(session)
                    for identity, material in adopted.items():
                        reading = saved_reading(store, self.ctx.research_id, material)
                        codes[identity] = {
                            str(category.code)
                            for category in substantive_codes(
                                reading, material.get("included_codes")
                            )
                        }
            except (ConflictError, InvalidInputError, NotFoundError, KeyError) as exc:
                raise ValueError(
                    f"Cannot read the selected material's saved adoption: {exc}"
                ) from exc
        if not selected:
            return codes
        products = {
            item["measurement"]["id"]: item["measurement"]
            for item in self.ctx.research.get("products", [])
        }
        plans = list(self.ctx.research.get("plans", []))
        preparations = {}
        for plan in plans:
            bound = {
                m["measurement"]["id"]
                for m in plan["variables"]
                if selected.get(m["measurement"]["id"]) == m["measurement"]
            }
            definition = plan["definition"]
            y_id = definition.get("y_id")
            if y_id in bound:
                codes[y_id].update(definition.get("y_codes", {}))
            for term in definition.get("terms", []):
                identity = term["variable_id"]
                if identity in bound:
                    codes[identity].update(self.term_code_ids(term))
            if plan.get("preparation_job_id"):
                preparations.setdefault(plan["preparation_job_id"], set()).update(bound)

        for result in self.source_results():
            if result["tool"] == "variables.read":
                for item in result["data"]["items"]:
                    measurement = item["measurement"]
                    identity = measurement["id"]
                    if identity not in products and selected.get(identity) == measurement:
                        codes[identity].update(
                            str(category["code"])
                            for category in item["definition"]["value_domain"]["categories"]
                        )
            elif result["tool"] == "exploration.read":
                exploration = result["data"]["value"]
                if exploration.get("version") != "source-exploration-v1":
                    continue
                for variable in exploration["variables"]:
                    identity = variable["variable_id"]
                    if identity not in selected:
                        continue
                    definition = variable.get("measurement")
                    if definition is None or definition["id"] != identity:
                        continue
                    # Only use codes from this exact bound measurement read.
                    if variable.get("source_measurement") != selected[identity]:
                        continue
                    codes[identity].update(
                        str(category["code"])
                        for category in definition["value_domain"]["categories"]
                    )
            elif (
                result["tool"] == "workspace.transform.read"
                and result["input"].get("reading") != "comparison"
            ):
                product = result["data"]["value"]
                identity = product["variable_id"]
                if (
                    identity in selected
                    and selected[identity] == products.get(identity)
                    and (
                        product["measurement"] == selected[identity]
                        if "measurement" in product
                        else product_sha256(product) == selected[identity]["sha256"]
                    )
                ):
                    codes[identity].update(
                        str(category["code"])
                        for category in product["definition"]["value_domain"]["categories"]
                    )
            elif result["tool"] == "data.wide_measurement":
                owned = result["data"]["value"]
                bound = preparations.get(owned["preparation_job_id"], set())
                variable = owned["value"]["variable"]
                if variable["id"] in bound:
                    codes[variable["id"]].update(
                        str(category["code"]) for category in variable["value_domain"]["categories"]
                    )
            elif result["tool"] == "data.availability":
                owned = result["data"]["value"]
                bound = preparations.get(owned["preparation_job_id"], set())
                for variable in owned["value"]["variables"]:
                    identity = variable["variable_id"]
                    if identity in bound:
                        codes[identity].update(variable["code_availability"])
        return codes

    @staticmethod
    def plan_code_error(code, allowed, materials, identity):
        material = next((item for item in materials if item["measurement"]["id"] == identity), None)
        selected = (
            f"material {material['id']!r} (measurement {identity!r})" if material else "the plan"
        )
        reader = (
            f"Read the adopted definition with measurement.read using {material['id']!r}."
            if material and material.get("adoption")
            else "Read the source definition with variables.read."
        )
        valid_codes = ", ".join(repr(code_id) for code_id in sorted(allowed)[:20])
        if len(allowed) > 20:
            valid_codes += ", …"
        return (
            f"{code!r} is not an eligible original source code ID for {selected}. "
            f"Eligible codes: {valid_codes or 'none'}. {reader}"
        )

    def code_mapping(self, entries, allowed, *, materials=(), identity=None):
        if not isinstance(entries, list):
            raise ValueError("Provide source code selections as a list")
        mapping = {}
        for entry in entries:
            if (
                not isinstance(entry, dict)
                or set(entry) != {"code_id", "value"}
                or not isinstance(entry["code_id"], str)
                or type(entry["value"]) is not int
                or entry["value"] not in {0, 1}
                or entry["code_id"] in mapping
            ):
                raise ValueError("Select each original source code ID once with value 0 or 1")
            if entry["code_id"] not in allowed:
                raise ValueError(
                    self.plan_code_error(entry["code_id"], allowed, materials, identity)
                )
            mapping[entry["code_id"]] = entry["value"]
        return mapping

    def material_references(self):
        # Updated by shared writes and at each loop iteration. Old receipts are
        # evidence about past operations, not another editable material registry.
        return {item["id"]: item for item in self.ctx.research.get("materials", [])}

    def material_values(self, identities):
        known = self.material_references()
        values = []
        selected = set()
        for identity in identities:
            if not isinstance(identity, str):
                raise ValueError("Choose IDs from the saved material registry")
            if identity in known:
                item = known[identity]
            else:
                matches = [item for item in known.values() if item["measurement"]["id"] == identity]
                if not matches:
                    raise ValueError(f"Save or select a material for {identity!r} first")
                if len(matches) > 1:
                    raise ValueError(
                        f"Measurement {identity!r} has multiple saved materials. "
                        "Choose one material ID: "
                        + ", ".join(sorted(item["id"] for item in matches))
                    )
                item = matches[0]
            measurement = item["measurement"]["id"]
            if measurement in selected:
                raise ValueError(
                    f"A plan can use only one saved material for measurement {measurement!r}"
                )
            selected.add(measurement)
            values.append(item)
        return values

    def measurement_references(self):
        """Original source hashes belong to the host, not model transcription."""
        known = {
            m["measurement"]["id"]: m["measurement"] for m in self.material_references().values()
        }
        known.update(
            {
                m["measurement"]["id"]: m["measurement"]
                for plan in self.ctx.research.get("plans", [])
                for m in plan["variables"]
            }
        )
        if self.ctx.research.get("trial"):
            known.update(
                (item["measurement"]["id"], item["measurement"])
                for item in self.ctx.research["trial"]["variables"]
            )
        known.update(
            (item["measurement"]["id"], item["measurement"])
            for item in self.ctx.research.get("products", [])
        )
        for result in self.ctx.results.values():
            if result.get("status") != "ok":
                continue
            if result["tool"] in {
                "workspace.plan.read",
                "workspace.plan.save",
            }:
                for material in result["data"]["value"]["variables"]:
                    known.setdefault(material["measurement"]["id"], material["measurement"])
                continue
            if result["tool"] == "variables.read":
                cards = result["data"]["items"]
            else:
                continue
            for card in cards:
                reference = card["measurement"]
                known.setdefault(reference["id"], reference)
        return known

    def read_jobs(self):
        return {
            result["data"]["value"]["id"]: result["data"]["value"]
            for result in self.ctx.results.values()
            if result.get("status") == "ok" and result["tool"] == "analysis.job"
        }

    def tool_schema(self, name):
        tool = self.tools.tools[name]
        from grammosaic.assistant.tools.native_schema import model_parameters

        arguments = model_parameters(tool.input)
        if name == "code.workspace" and (self.requirements.background_delivery or self.ctx.worker_scope is not None):
            arguments["properties"]["action"]["enum"] = list(CODE_WORKSPACE_READ_ACTIONS)
            for field in ("text", "from_run_id", "from_name", "from_revision"):
                arguments["properties"].pop(field)
        if name == "research.ask":
            arguments["required"] = list(
                dict.fromkeys([*arguments["required"], "options", "evidence_refs", "gaps"])
            )
        definitions = arguments.pop("$defs", {})
        if name in {"workspace.plan.save", "workspace.proposal.create"}:
            role = "Use a selected material ID or its measurement ID."
            for term in ("IndexPlanTerm", "ContinuousPlanTerm"):
                definitions[term]["properties"]["variable_id"]["description"] = role
            definitions["PlanObjective"]["properties"]["focus_variable_ids"]["description"] = (
                "Use selected material IDs or their measurement IDs."
            )
            mapping = {
                "type": "array",
                "description": (
                    "Use eligible original code IDs from measurement.read. "
                    "Omit unselected codes; [] clears the mapping."
                ),
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "code_id": {"type": "string"},
                        "value": {"type": "integer", "minimum": 0, "maximum": 1},
                    },
                    "required": ["code_id", "value"],
                },
            }
            if name == "workspace.plan.save":
                definitions["PlanDefinition"]["properties"]["y_codes"] = mapping
                definitions["PlanDefinition"]["properties"]["y_id"]["description"] = role
                for component in ("FamilyCoefficient", "FamilyDecomposition"):
                    focal = definitions[component]["properties"]["focal_variable_id"]
                    focal["description"] = role
            else:
                definitions["CodesUpdate"]["properties"]["value"] = mapping
                definitions["IdentityUpdate"]["properties"]["value"]["description"] = (
                    "For definition.y_id, use a selected material ID or its measurement ID."
                )
                definitions["TermUpdate"]["properties"]["variable_id"]["description"] = role
                definitions["VariablesUpdate"]["properties"]["value"] = {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": (
                        "Use saved material IDs or measurement IDs with one saved material."
                    ),
                }
                definitions["MeasurementsProposalTarget"]["properties"]["measurements"] = {
                    "type": "array",
                    "minItems": 1,
                    "items": {"type": "string"},
                    "description": "Select measurement IDs from read definitions or saved choices.",
                }
        if name == "research.worker.start":
            for reference in ("ExplorationReference", "VisualizationReference"):
                properties = definitions[reference]["properties"]
                properties["missing_pattern"] = {
                    "description": "Exact missingness reasons by column for the selected group.",
                    "anyOf": [
                        {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "additionalProperties": False,
                                "properties": {
                                    "column_id": {"type": "string"},
                                    "reason": {"type": "string"},
                                },
                            },
                        },
                        {"type": "null"},
                    ],
                }
        arguments = self.model_arguments(name, arguments)
        job = arguments["properties"].get("preparation_job_id")
        ids = getattr(self.tools, "overview_job_ids", ())
        if job is not None and isinstance(ids, tuple) and ids:
            for variant in job.get("anyOf", [job]):
                if variant.get("type") == "string":
                    variant["enum"] = list(ids)
        if name == "analysis.location":
            definitions = {}
        if "ResearchChoiceOption" in definitions:
            choice = definitions["ResearchChoiceOption"]
            choice["required"] = list(
                dict.fromkeys([*choice["required"], "target", "evidence_refs", "gaps"])
            )
            definitions["ResearchChoiceOption"] = native_choice_schema(
                choice, definitions["ActionTarget"]
            )
        if definitions:
            arguments["$defs"] = definitions
        return arguments
