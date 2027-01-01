"""Purpose-based navigation over the registered research tool contracts."""

import re
from dataclasses import dataclass

OBJECT_READERS = {
    "knowledge": {"knowledge.read", "knowledge.find","knowledge.rows"},
    "report": {"workspace.report.read", "evidence.sources"},
    "upload": {"research.files"},
    "project": {"research.files", "project.inspect"},
    "reduction": {"workspace.reduction.read"},
    "transform": {"workspace.transform.read"},
    "literature": {"literature.contents", "literature.read", "evidence.sources"},
    "material": {"measurement.read", "variables.read"},
    "variable": {"variables.read"},
    "exploration": {"exploration.read"},
    "common_sample": {"exploration.sample"},
    "processing_draft": {"exploration.read"},
    "code": {"code.read", "code.list", "code.workspace"},
    "research_path": {"workspace.path.read"},
    "activity": {"workspace.activity.read", "workspace.activity.source"},
    "visualization": {"workspace.visualization.read"},
}


@dataclass(frozen=True)
class Capability:
    name: str
    terms: str
    tools: tuple[str, ...]
    objects: tuple[str, ...]
    # A group can expose a subset of one contract. The function, authorization,
    # argument validation and implementation are always the registered ones.
    projection: tuple[str, str] | None = None


@dataclass(frozen=True)
class Domain:
    name: str
    description: str
    capabilities: tuple[Capability, ...]


def capability(name, terms, tools, objects="", *, projection=None):
    return Capability(name, terms, tuple(tools.split()), tuple(objects.split()), projection)


# Contextual offers use the same registered operations as explicit discovery.
# Selecting a group or naming the function can always open the full address types.
WORKSPACE_OVERVIEW = capability(
    "workspace overview", "", "workspace.read", projection=("workspace.read", "overview")
)
TABLE_BASIS = capability(
    "table basis", "", "workspace.read", projection=("workspace.read", "table")
)
SOURCE_NOTE = capability(
    "source note", "", "knowledge.save", projection=("knowledge.save", "source")
)
SOURCE_LOOKUP = capability(
    "source lookup", "", "knowledge.find", projection=("knowledge.find", "source")
)
REPORT_DRAFT = capability(
    "report", "write generate export document read",
    "workspace.report.generate workspace.report.read",
    projection=("workspace.report.generate", "draft"),
)
REPORT_EDITION = capability(
    "revise or publish report", "check edit citation text draft publish edition suggest suggestion",
    "workspace.report.read workspace.report.generate", "report",
    projection=("workspace.report.generate", "edition"),
)


DOMAINS = (
    Domain(
        "sources",
        "Find literature, public sources, or uploaded files and read original text.",
        (
            capability(
                "literature search",
                "scholarship sources search by terms or meaning",
                "literature.keyword literature.hybrid",
            ),
            capability(
                "library catalogue",
                "installed bibliography holdings text availability metadata",
                "literature.catalogue",
            ),
            capability(
                "literature reading",
                "paper article passage citation quote original text",
                "literature.contents literature.read literature.quote",
                "literature",
            ),
            capability(
                "public web",
                "website webpage url public page internet original html pdf "
                "download import dataset zip cldf",
                "web.fetch web.import_data",
            ),
            capability(
                "uploads",
                "uploaded file attachment private pdf csv spreadsheet "
                "project archive script directory",
                "research.files",
                "upload project",
            ),
            capability(
                "saved evidence",
                "citation passage original source previously read",
                "evidence.sources evidence.find_passages evidence.result",
            ),
            capability(
                "original page",
                "see a PDF scan, table, example, diagram or image region with permission",
                "evidence.page",
            ),
            capability(
                "literature shelf",
                "bookmark save article reference bibliography",
                "workspace.literature.add workspace.literature.remove",
            ),
        ),
    ),
    Domain(
        "measurements",
        "Find variables, verify definitions, reuse notes and compare research codings.",
        (
            capability(
                "variable definitions",
                "measurement feature dataset definition codes",
                "variables.read",
            ),
            capability(
                "variable search",
                "find measurement feature dataset concept",
                "variables.keyword variables.semantic",
            ),
            capability(
                "source documentation",
                "variable origin source definition documentation provenance",
                "variables.source.search variables.source",
            ),
            capability(
                "research knowledge",
                "find reuse saved readings notes annotations criteria coding table rows",
                "knowledge.find knowledge.read knowledge.rows",
                "knowledge",
            ),
            capability(
                "save readings",
                "annotate observations save criterion retain personal notes copy edition",
                "knowledge.save knowledge.retain knowledge.copy",
                "knowledge",
                projection=("knowledge.save", "notes"),
            ),
            capability(
                "save coding table",
                "keyed coding recoding table rows codes exceptions",
                "knowledge.save",
                "knowledge",
            ),
            capability(
                "compare codings",
                "recompute reuse recipe script compare editions "
                "classifications groups proportion sensitivity",
                "knowledge.compare knowledge.contrast knowledge.recipe",
                "knowledge",
            ),
            capability(
                "coding decisions",
                "accept review confirm checked records adopt "
                "choose question criterion coding version",
                "knowledge.choices knowledge.adopt knowledge.review",
                "knowledge",
            ),
            capability(
                "adopted measurement",
                "material definition interpretation coding meaning",
                "measurement.read measurement.interpret",
                "material",
            ),
        ),
    ),
    Domain(
        "samples",
        "Inspect original data, population coverage, matching, and joint samples.",
        (
            capability(
                "source data",
                "dataset source table raw columns schema missing",
                "data.assets data.source_schema",
            ),
            capability(
                "original observations",
                "read recorded values of a named language society or source object",
                "variables.read data.connections",
            ),
            capability(
                "source lookup table",
                "save a table of named languages or societies extract rows export csv",
                "variables.read data.source_schema code.execute",
                projection=("code.execute", "source_table"),
            ),
            capability(
                "language society matching",
                "pairing coverage attestation glottolog edge phylogeny geography",
                "data.connections",
            ),
            capability(
                "pairing quality and alternatives",
                "society language dialect matching sensitivity correction uncertainty temporal geographic candidate provenance",
                "exploration.pairing exploration.pairing_compare",
                "common_sample",
            ),
            capability(
                "sample exploration",
                "original observations sample distribution missing joint coverage",
                "exploration.read",
                "material variable exploration processing_draft",
            ),
            capability(
                "member lists",
                "reuse fixed selection original records pairs save filter conditions reapply",
                "exploration.lists exploration.lists.save",
            ),
            capability(
                "missing selection records",
                "original records for a selected missing pattern",
                "exploration.missing_records",
            ),
            capability(
                "form samples",
                "available shared support preview freeze common sample multiple outcomes baseline",
                "exploration.form",
                "material",
            ),
            capability(
                "sample diagnosis",
                "gap missing overlap eligibility applicability distribution family area within group contrast concentration",
                "exploration.diagnose",
                "common_sample",
            ),
            capability(
                "saved common sample",
                "fixed members subset exact match cross-tabulate frozen population",
                "exploration.sample",
                "common_sample",
            ),
            capability(
                "sensitivity of a fixed estimate",
                "alternative population sample pairing weights attribution uncertainty "
                "paired language bootstrap",
                "exploration.sensitivity",
                "common_sample",
            ),
            capability(
                "multiple imputation",
                "missing targets auxiliary coverage auxiliaries donors impute estimate "
                "sensitivity calibration missingness",
                "exploration.imputation",
                "common_sample",
            ),
            capability(
                "masked prediction",
                "hide known targets predict held out language family area generalization",
                "exploration.masked_prediction",
                "common_sample",
            ),
            capability(
                "compare samples",
                "comparison changes membership populations weights selections",
                "exploration.compare",
                "exploration processing_draft",
            ),
        ),
    ),
    Domain(
        "materials",
        "Manage study materials, scopes, transformations, and reductions.",
        (
            capability(
                "shelf management",
                "material adopt add remove rename bag",
                "workspace.bag.add workspace.bag.remove workspace.material.rename",
            ),
            capability(
                "sample exclusions",
                "material exclude restore",
                "workspace.material.exclude workspace.exclusion.restore",
            ),
            capability(
                "material scope",
                "category restrict population lineage area",
                "materials.scope materials.categories workspace.scope_options",
            ),
            capability(
                "material transformation",
                "recode formula combine reduction components",
                "materials.transform workspace.transform.read",
            ),
            capability(
                "reduction components",
                "pca principal component analysis axis select save",
                "workspace.reduction.read materials.reduction.select",
                "reduction",
            ),
        ),
    ),
    Domain(
        "planning",
        "Read or update study goals, requirements, proposals and authorizations.",
        (
            capability(
                "study overview",
                "context goal research question aim current workspace",
                "workspace.read research.context",
                projection=("workspace.read", "overview"),
            ),
            capability(
                "change study goal",
                "update goal aim",
                "workspace.goal.save",
            ),
            capability(
                "trace evidence",
                "provenance trace inputs uses members evidence source dependencies",
                "workspace.read",
            ),
            capability(
                "requirements",
                "condition requirement research design",
                "workspace.requirement.read workspace.requirement.save workspace.requirement.remove",
            ),
            capability(
                "proposals",
                "suggest option approve feedback",
                "workspace.proposals.read workspace.proposal.create workspace.proposal.resolve",
            ),
            capability(
                "authorization",
                "execution delegation approved permitted materials",
                "workspace.delegation.start workspace.delegation.materials",
            ),
            capability(
                "ask researcher",
                "clarify missing decision question researcher",
                "research.ask research.actions",
            ),
        ),
    ),
    Domain(
        "computation",
        "Reuse or run Python/R methods, from descriptive summaries through model fitting and validation.",
        (
            capability(
                "code execution",
                "python r script sandbox calculation compute statistics method fit model regression gaussian ordinal bernoulli prior posterior spatial phylogeny dependence predictive checks",
                "code.execute",
                projection=("code.execute", "general"),
            ),
            capability(
                "research project",
                "project directory zip search diff revision patch cwd command run entry "
                "dependencies software package environment scientific components",
                "project.inspect project.edit code.execute",
                "project",
                projection=("code.execute", "project"),
            ),
            capability(
                "reusable source files",
                "persistent python r script workspace reuse edit fork import revision helper source code",
                "code.workspace code.edit code.execute",
                projection=("code.execute", "script"),
            ),
            capability(
                "code jobs",
                "runs script input method logs environment stop status",
                "code.list code.read code.stop",
            ),
            capability(
                "code artifacts",
                "result prediction scientific reading diagnostic interval compare comparison fit plot table file artifact inspect replace output",
                "code.artifact code.artifact.replace",
                "code",
            ),
            capability(
                "computed measurements",
                "derived variable saved code material",
                "code.measurements code.save_measurement",
            ),
        ),
    ),
    Domain(
        "delivery",
        "Create charts, save analysis products, or generate and read reports.",
        (
            capability(
                "visualization",
                "plot graph association map phylogeny",
                "workspace.visualize workspace.visualization.read chart.save",
                "csv visualization",
                projection=("chart.save", "basic"),
            ),
            capability(
                "CSV chart",
                "draw chart from saved table figure comparison selections",
                "chart.save",
                "csv",
            ),
            capability(
                "saved analysis", "record analysis output product", "workspace.analysis.save"
            ),
            REPORT_DRAFT,
            REPORT_EDITION,
            capability(
                "progress snapshot",
                "save progress snapshot",
                "workspace.report.progress",
            ),
        ),
    ),
    Domain(
        "collaboration",
        "Read history and organize activities. Questions define scope. Save finding records "
        "a hypothesis, observation or interpretation independently.",
        (
            capability(
                "research questions",
                "inquiry graph concept measurement scope shared analysis purpose comparison "
                "design sensitivity target",
                "workspace.read",
                projection=("workspace.read", "overview"),
            ),
            capability(
                "judgments",
                "read current question history changes corrections evidence roles",
                "workspace.read",
                projection=("workspace.read", "overview"),
            ),
            capability(
                "study audit",
                "revisions unassigned findings failed runs failures withdrawals",
                "workspace.read",
                projection=("workspace.read", "overview"),
            ),
            capability(
                "edit inquiry",
                "link question analysis concept comparison design version",
                "workspace.inquiry.save",
            ),
            capability(
                "apply or reassess finding",
                "judgment decision adopt correct challenge basis scope assign evidence roles",
                "workspace.judgment.save",
            ),
            capability(
                "research records",
                "read memory finding guidance objection decision reasoning",
                "research.memory research.record.read",
            ),
            capability(
                "save finding",
                "write record judgment hypothesis observation interpretation comparison "
                "evidence scientific conclusion",
                "research.record.save",
                projection=("research.record.save", "finding"),
            ),
            capability(
                "save reason or review",
                "scientific concern closure judgment review reconsideration",
                "research.record.save",
            ),
            capability(
                "independent review",
                "second opinion challenge argument counterexample",
                "research.review",
            ),
            capability(
                "research history",
                "conversation previous turn message discussion path",
                "research.history workspace.path.read",
            ),
            capability(
                "activity",
                "organize activity history source grouping",
                "workspace.activity.read workspace.activity.source workspace.activity.update",
            ),
        ),
    ),
)

_WORD = re.compile(r"[\w]+")
_DOMAIN_ALIASES = {"literature": "sources", "sample": "samples", "reporting": "delivery"}
_DOMAIN_STARTERS = {
    "literature": "literature search",
    "computation": "code execution",
    "samples": "sample exploration",
    "delivery": "report",
}
_COMMON_WORDS = {"a", "an", "and", "for", "from", "how", "i", "of", "or", "the", "to", "with"}


def _words(value):
    words = set(_WORD.findall(value.casefold().replace("_", " "))) - _COMMON_WORDS
    return {w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith(("ss", "is", "us"))
            else w for w in words}


def _domain_name(query):
    name = " ".join(query.casefold().split())
    return _DOMAIN_ALIASES.get(name, name)


def available_tools(group, permitted):
    """Concept search is an agent control, not its two private search engines."""
    if group.name == "variable search" and "search_variables" in permitted:
        return tuple(name for name in ("search_variables", "variables.read") if name in permitted)
    if group.name == "revise or publish report" and "workspace.report.generate" not in permitted:
        return ()
    return tuple(name for name in group.tools if name in permitted)


def matching_capabilities(query, permitted, objects=()):
    """Find exact groups or rank purpose terms within the discoverable surface."""
    query_words = _words(query)
    object_readers = {tool for kind in objects for tool in OBJECT_READERS.get(kind, ())}
    domain_name = _domain_name(query)
    exact_domain = any(domain.name == domain_name for domain in DOMAINS)
    exact_group = any(
        query_words == _words(group.name) for domain in DOMAINS for group in domain.capabilities
    )
    matches = []
    for domain in DOMAINS:
        if exact_domain and domain.name != domain_name:
            continue
        for group in domain.capabilities:
            available = available_tools(group, permitted)
            if not available:
                continue
            title = _words(group.name)
            if exact_domain:
                # "sources" spans the library, uploads, public text and saved
                # readings. Only an explicit library request prefers its search.
                starter = _DOMAIN_STARTERS.get(query.strip().casefold(), _DOMAIN_STARTERS.get(domain.name))
                score = 2 if group.name == starter else 1
                readers = tuple(name for name in available if name in object_readers)
                if readers and set(group.objects).intersection(objects):
                    available, score = readers, 3
            elif exact_group:
                score = int(query_words == title)
            else:
                terms = _words(group.terms) | set(group.objects)
                hits = query_words & (title | terms)
                # Distinct concepts come first. A concrete target distinguishes
                # comparing samples from comparing saved estimates.
                related = object_readers.intersection(available) or set(group.objects).intersection(objects)
                score = (2 * len(hits) + bool(related)) if hits else 0
            if score:
                matches.append((score, domain, group, available))
    matches.sort(key=lambda entry: entry[0], reverse=True)
    if exact_domain or len(matches) <= 4:
        return matches
    return [match for match in matches if match[0] >= matches[3][0]]


def route_requests(names, permitted, objects=(), unavailable=(), *, selected=None):
    """Resolve navigation requests while preserving exact contract dispatch."""
    permitted = set(permitted)
    exact = []
    discover = []
    for name in names:
        # Preserve both exact spellings for the agent's registry and scope check.
        # Word matching would turn exploration__sample into "sample exploration".
        if name in permitted or (":" not in name and ("." in name or "__" in name)):
            exact.append(name)
            continue
        instruction, separator, query = name.partition(":")
        if separator and instruction not in {"discover", "open"}:
            exact.append(name)
            continue
        query = query.strip() if separator else name
        is_discovery = instruction == "discover" and bool(separator)
        if is_discovery:
            discover.append(query)
            if query.casefold() in {"all", "functions"}:
                continue
        if query.casefold() == "sources" and not is_discovery and not any(
            kind in objects for kind in ("literature", "upload", "project")
        ):
            # Open entry points together, not every reader and shelf action.
            exact.extend(
                tool for tool in ("evidence.sources", "research.files", "literature.keyword",
                                  "literature.hybrid", "web.fetch", "web.import_data")
                if tool in permitted and tool not in unavailable
            )
            continue
        matches = matching_capabilities(query, permitted, objects)
        if matches:
            _, domain, group, available = matches[0]
            named_group = _words(query) == _words(group.name)
            named_domain = _domain_name(query) == domain.name
            clear_match = len(matches) == 1 or matches[0][0] > matches[1][0]
            if named_group or ((is_discovery or named_domain) and clear_match):
                if selected is not None:
                    selected.append(group)
                exact.extend(tool for tool in available if tool not in unavailable)
                continue
            if not is_discovery and (named_domain or instruction == "open"):
                discover.append(query)
                continue
        if not is_discovery:
            exact.append(name)
    return list(dict.fromkeys(exact)), {"queries": discover} if discover else None
