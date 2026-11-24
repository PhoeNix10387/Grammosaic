"""Independent frozen correspondences and installed object attributes.

Neither reader takes values, response variables or missingness criteria. Selection of
an analytical sample belongs to callers; these readers never rebuild source assets.
"""

from collections import Counter, defaultdict
from math import fsum, isfinite


def read_fixed_matching(read_assets, language_source, society_collection_id):
    """Read the entire installed profile, including candidates and unmatched objects."""
    population, matching = read_assets.matching_profile(language_source, society_collection_id)
    fixed_matching_links(population, matching)
    return population, matching


def fixed_matching_links(population, matching):
    """Index saved selections by language without filtering or rerunning matching.

    All languages are keys, including those with no selected society. The original
    matching object retains unmatched societies and full candidate decisions.
    """
    if matching.population_id != population.id:
        raise ValueError("Matching and population identity differ")
    languages = {o.object_key for o in population.languages}
    societies = {o.object_key for o in population.societies}
    links = defaultdict(list, {key: [] for key in languages})
    seen = set()
    for row in matching.societies:
        if row.society_object_key not in societies or row.society_object_key in seen:
            raise ValueError("Unknown or repeated society assignment")
        seen.add(row.society_object_key)
        if row.language_object_key is not None:
            if row.language_object_key not in languages:
                raise ValueError("Selected language is absent from matching population")
            links[row.language_object_key].append(row.society_object_key)
    if seen != societies:
        raise ValueError("Matching omits original societies")
    return links


def matching_edges(population, matching):
    """Project the installed decisions as candidate rows and unassigned endpoints."""
    selected_links = fixed_matching_links(population, matching)
    languages = {row.object_key: row.object_id for row in population.languages}
    societies = {row.object_key: row.object_id for row in population.societies}
    correspondences = {row.id: row for row in population.correspondences}
    scope = dict(
        population_id=population.id,
        matching_id=matching.id,
        language_source=population.language_source,
        society_collection_id=population.society_collection_id,
    )
    edges = []

    def append(language_key, society_key, *, row_kind, assignment=None, candidate=None):
        correspondence = correspondences[candidate.correspondence_id] if candidate else None
        if correspondence and (
            correspondence.language.object_id != languages[language_key]
            or correspondence.society.object_id != societies[society_key]
        ):
            raise ValueError("Candidate and original correspondence endpoints differ")
        eligible = candidate.qualification is not None if candidate else None
        selected = candidate.selected if candidate else False
        reason = candidate.reason if candidate else assignment.state if assignment else None
        if selected:
            decision = "selected"
        elif reason in {"coordinate_unresolved", "missing_society_code"}:
            decision = "unknown"
        elif eligible:
            decision = "eligible"
        else:
            decision = "candidate" if candidate else "unmatched"
        edges.append(
            dict(
                **scope,
                language_object_key=language_key,
                society_object_key=society_key,
                row_kind=row_kind,
                selected=selected,
                eligible=eligible,
                decision_state=decision,
                assignment_state=assignment.state if assignment else None,
                correspondence_id=correspondence.id if correspondence else None,
                correspondence_status=correspondence.status if correspondence else None,
                correspondence_method=correspondence.method if correspondence else None,
                correspondence_reason=correspondence.reason if correspondence else None,
                qualification=candidate.qualification if candidate else None,
                reason=reason,
                distance_km=candidate.distance_km if candidate else None,
                language_point_state=candidate.point_state if candidate else None,
                society_point_state=assignment.society_point_state if assignment else None,
            )
        )

    for assignment in matching.societies:
        society_key = assignment.society_object_key
        selected = [row.language_object_key for row in assignment.candidates if row.selected]
        expected = (
            [] if assignment.language_object_key is None else [assignment.language_object_key]
        )
        if selected != expected:
            raise ValueError("Selected candidate and original society assignment differ")
        for candidate in assignment.candidates:
            if (
                candidate.language_object_key not in languages
                or candidate.correspondence_id not in correspondences
            ):
                raise ValueError(
                    "Candidate references an unknown original endpoint or correspondence"
                )
            append(
                candidate.language_object_key,
                society_key,
                row_kind="candidate",
                assignment=assignment,
                candidate=candidate,
            )
        if not selected:
            append(None, society_key, row_kind="unmatched_society", assignment=assignment)
    for language_key in languages:
        if not selected_links[language_key]:
            append(language_key, None, row_kind="unmatched_language")
    return edges


def original_language_groups(partitions):
    """Index each supplied partition's (original object key, original Glottocode) pairs.

    Repeated observations of an object keep one identity. Different original keys
    at a code remain distinct, and each code-less object gets its own group.
    """
    groups = defaultdict(dict)
    originals = {}
    for partition, objects in partitions.items():
        for object_key, code in objects:
            _validate_object_key(object_key)
            if code is not None and not isinstance(code, str):
                raise ValueError("Original Glottocode must be a string or null")
            code = code or None
            if originals.setdefault(object_key, code) != code:
                raise ValueError("Original language object has conflicting Glottocodes")
            identity = (code, None) if code else (None, object_key)
            groups[identity].setdefault(partition, {}).setdefault(object_key, None)
    return groups


def language_identity_edges(grambank, wals):
    """Compare supplied Grambank and WALS originals without using measurement values.

    Each iterable supplies observation or attribute mappings with `object_key` and
    original `glottocode`. A link requires exactly one object in each source at the
    same code. Ambiguous and one-sided groups retain every original key.
    """
    groups = original_language_groups(
        {
            source: ((row["object_key"], row["glottocode"]) for row in rows)
            for source, rows in (("grambank", grambank), ("wals", wals))
        }
    )
    edges = []
    for (code, _), group in groups.items():
        left, right = (sorted(group.get(source, ())) for source in ("grambank", "wals"))
        if set(left).intersection(right):
            raise ValueError("Original object key occurs in both language sources")
        if code is None:
            state = "missing_glottocode"
        elif len(left) > 1 or len(right) > 1:
            state = "ambiguous"
        elif left and right:
            state = "matched"
        else:
            state = "unmatched"
        edges.append(
            dict(
                glottocode=code,
                identity_state=state,
                grambank_object_keys=left,
                wals_object_keys=right,
            )
        )
    return edges


def _validate_object_key(key):
    if not isinstance(key, str) or not key:
        raise ValueError("Original object keys must be nonempty strings")


def audit_join(
    rows,
    *,
    language_key="language_object_key",
    society_key="society_object_key",
    language_population=None,
    society_population=None,
    support_key=None,
    weight_key=None,
):
    """Summarize the caller's rows without dropping, expanding or weighting them.

    Both endpoint columns are required and allow explicit nulls. A common row has
    both original keys. Supply separate iterables of original keys for unmatched
    counts, a true/false/null column for support, or a number/null column for weights.
    Duplicate contributions remain in row, support and weight totals.
    """
    row_count = 0
    languages, societies = set(), set()
    pairs = Counter()
    support = Counter()
    weights = []
    for row in rows:
        row_count += 1
        language, society = row[language_key], row[society_key]
        for key, observed in ((language, languages), (society, societies)):
            if key is not None:
                _validate_object_key(key)
                observed.add(key)
        paired = language is not None and society is not None
        if paired:
            pairs[language, society] += 1
        if support_key is not None:
            state = row[support_key]
            if state is not None and type(state) is not bool:
                raise ValueError("Support values must be true, false or null")
            support[state, paired] += 1
        if weight_key is not None:
            weight = row[weight_key]
            if weight is not None:
                if type(weight) not in (int, float) or not isfinite(weight):
                    raise ValueError("Weights must be finite numbers or null")
                weights.append(weight)
    linked_societies = defaultdict(list)
    for language, society in pairs:
        linked_societies[language].append(society)
    common_languages = linked_societies.keys()
    common_societies = {society for _, society in pairs}
    common_rows = pairs.total()
    result = dict(
        row_count=row_count,
        language_count=len(languages),
        society_count=len(societies),
        common_rows=common_rows,
        unpaired_rows=row_count - common_rows,
        common_language_count=len(common_languages),
        common_society_count=len(common_societies),
        distinct_pair_count=len(pairs),
        duplicate_pairs=[
            dict(language_object_key=language, society_object_key=society, row_count=count)
            for (language, society), count in sorted(pairs.items())
            if count > 1
        ],
        multiple_society_languages=[
            dict(language_object_key=language, society_object_keys=sorted(linked))
            for language, linked in sorted(linked_societies.items())
            if len(linked) > 1
        ],
    )
    for side, population, observed, linked in (
        ("language", language_population, languages, common_languages),
        ("society", society_population, societies, common_societies),
    ):
        if population is not None:
            originals = set(population)
            for key in originals:
                _validate_object_key(key)
            result[f"{side}_population"] = dict(
                count=len(originals),
                unmatched_object_keys=sorted(originals - linked),
                outside_population_object_keys=sorted(observed - originals),
            )
    if support_key is not None:
        result["support"] = {
            label: dict(
                row_count=support[state, False] + support[state, True],
                common_rows=support[state, True],
            )
            for state, label in ((True, "supported"), (False, "unsupported"), (None, "unknown"))
        }
    if weight_key is not None:
        result["weights"] = dict(
            provided_count=len(weights),
            missing_count=row_count - len(weights),
            sum=fsum(weights),
            minimum=min(weights, default=None),
            maximum=max(weights, default=None),
        )
    return result


def read_object_attributes(catalog, object_keys, *, read_assets=None):
    """Read native and adopted evidence from an existing installed catalog context.

    Original classification, exact tree evidence, adopted phylogeny, native/adopted
    coordinates and Area are retained together with their states and provenance.
    Missing keys raise; no completion, matching or source reconstruction occurs.
    """
    if catalog is None:
        raise ValueError("Existing adopted full catalog required")
    if read_assets is not None:
        from grammosaic.data.samples.preparation import _identity

        read_assets.check()
        reports = read_assets.metadata("reports")
        for source, identity in catalog.header["sources"].items():
            if (
                source not in reports
                or _identity(reports[source]).model_dump(mode="json") != identity
            ):
                raise ValueError("Catalog context and read assets source identities differ")
    rows = catalog.select(object_keys)
    if read_assets is not None:
        read_assets.check()
    return rows
