"""Audit cross-source identity and contribution without selecting any measurement."""

from collections import Counter, defaultdict
from math import fsum, isfinite


def _validate_object_key(key):
    if not isinstance(key, str) or not key.strip():
        raise ValueError("Original object keys must be nonempty strings")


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
            code = code if code and code.strip() else None
            if originals.setdefault(object_key, code) != code:
                raise ValueError("Original language object has conflicting Glottocodes")
            identity = (code, None) if code else (None, object_key)
            groups[identity].setdefault(partition, {}).setdefault(object_key, None)
    return groups


def language_identity_edges(left, right):
    """Compare supplied two sets of original language records without using measurement values.

    Each iterable supplies observation or attribute mappings with `object_key` and
    original `glottocode`. A link requires exactly one object in each source at the
    same code. Ambiguous and one-sided groups retain every original key.
    """
    groups = original_language_groups(
        {
            source: ((row["object_key"], row["glottocode"]) for row in rows)
            for source, rows in (("left", left), ("right", right))
        }
    )
    edges = []
    for (code, _), group in groups.items():
        left, right = (sorted(group.get(source, ())) for source in ("left", "right"))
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
                left_object_keys=left,
                right_object_keys=right,
            )
        )
    return edges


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
