from collections import Counter

import pytest

from research_methods.auxiliary_support import (
    Auxiliary,
    eligible_auxiliaries,
    profile_support,
    training_similarity,
)
from research_methods.holdouts import Holdout, split_records


def split(rows, **kw):
    return split_records(
        rows,
        unit="id",
        target="y",
        design=Holdout(name="test", **kw),
        audit=["language", "family", "area"],
        seed=9,
    )


def rows():
    return [
        dict(id=i, y=i % 2, language=i // 2, family=i // 4, area=i % 4, x=int(i % 3 > 0), z=2 * i)
        for i in range(32)
    ]


def test_block_and_overlap_identity_ignores_numpy_storage_types():
    import numpy as np

    frame = rows()
    native = [dict(r, area=f"g{r['area']}", book=[i // 5]) for i, r in enumerate(frame)]
    mixed = [
        dict(r, area=np.str_(r["area"]), book=[np.int32(r["book"][0])]) if i < 15 else r
        for i, r in enumerate(native)
    ]
    spec = dict(blocks=["area"], purge_links=["book"])
    trial = split(mixed, **spec)
    assert trial == split(native, **spec)
    assert len(trial.partitions) == 4
    for p in trial.partitions:
        for field in ("area", "book"):
            def check(i, key=field):
                return str(mixed[i][key]) if key == "area" else int(mixed[i][key][0])

            assert set(map(check, p.train)).isdisjoint(map(check, p.test))
    with pytest.raises(ValueError, match="unique"):
        split([*mixed, dict(native[0], id=np.int64(0))], **spec)
    unresolved = split([dict(native[0], area="   "), *mixed[1:]], **spec)
    assert unresolved.ineligible == {0: "unresolved_group:area"}
    assert all(0 not in p.train and 0 not in p.test for p in unresolved.partitions)


def test_different_prediction_targets_imply_different_train_support():
    f = rows()
    for options in [
        dict(within=["language"], folds=2),
        dict(within=["family"], folds=5),
        dict(blocks=["family"]),
        dict(blocks=["language"], folds=4),
        dict(blocks=["area"]),
        dict(blocks=["area", "family"]),
    ]:
        trial = split(f, **options)
        assert Counter(i for p in trial.partitions for i in p.test) == Counter(range(32))
        for p in trial.partitions:
            assert set(p.train).isdisjoint(p.test)
            assert set(p.train).isdisjoint(p.purged)
            assert all(not p.shared[k] for k in options.get("blocks", []))
            assert all(p.shared[k] == p.test for k in options.get("within", []))
            if options.get("blocks") == ["area"]:
                assert p.shared["language"] == p.test
    strict = split(f, blocks=["area", "language"])
    assert all(len(p.purged) == 8 and len(p.train) == 16 for p in strict.partitions)

    def ids(table):
        return sorted(
            sorted(table[i]["id"] for i in p.test)
            for p in split(table, blocks=["area"], folds=3).partitions
        )

    assert ids(f) == ids([dict(r, y=1 - r["y"]) for r in reversed(f)])


def test_unknown_group_and_singletons_never_masquerade_as_peers():
    f = rows()
    f[0]["y"] = None
    f[2]["language"] = None
    s = split(f, within=["language"])
    assert s.ineligible == {
        0: "target_unobserved",
        1: "no_training_peer",
        2: "unresolved_group:language",
        3: "no_training_peer",
    }
    with pytest.raises(ValueError, match="one row"):
        split(f + [f[0]], blocks=["area"])
    with pytest.raises(ValueError, match="partition"):
        split(f, blocks=["y"])
    with pytest.raises(ValueError, match="different"):
        split(f, blocks=["family"], within=["family"])


def test_provenance_does_not_need_target_values_and_can_follow_indirect_recoding():
    def field(**kw):
        return Auxiliary(
            **(
                dict(
                    kind="categorical",
                    rationale="Defined before elicitation",
                    available="at_prediction",
                    relation="distinct",
                )
                | kw
            )
        )

    names = {
        "a": field(),
        "b": field(sources=["a", "c"]),
        "c": field(sources=["y"]),
        "d": field(relation="same_record"),
        "u": field(relation="near_copy"),
        "f": field(available="later"),
        "g": field(relation="different_level"),
        "j": field(available="unknown"),
        "h": field(sources=["i"]),
        "i": field(sources=["h"]),
        "k": field(sources=["f"]),
    }
    x, bad = eligible_auxiliaries(names, "y")
    assert list(x) == ["a"] and bad["b"] == bad["c"] == ["target_lineage"]
    assert bad["h"] == ["circular_lineage"] and bad["k"] == ["unresolved_upstream"]
    assert len(bad) == 10


def test_unresolved_ancestors_block_all_descendants_in_either_nomination_order():
    def field(*sources):
        return Auxiliary(
            kind="numeric", rationale="Previous survey", available="at_prediction",
            relation="distinct", sources=list(sources),
        )

    candidates = {
        "a": field("b"), "b": field("a"), "c": field("a"), "d": field("x", "c"),
        "e": field("unlisted"), "f": field("e"), "self": field("self"),
        "x": field(), "l": field("x"), "r": field("x"), "joint": field("l", "r"),
    }
    for names in (candidates, dict(reversed(candidates.items()))):
        allowed, excluded = eligible_auxiliaries(names, "y")
        assert set(allowed) == {"x", "l", "r", "joint"}
        assert excluded == {
            "a": ["circular_lineage"], "b": ["circular_lineage"],
            "self": ["circular_lineage"], "c": ["unresolved_upstream"],
            "d": ["unresolved_upstream"], "e": ["unresolved_source"],
            "f": ["unresolved_upstream"],
        }


def test_nonfinite_labels_cannot_enter_a_training_partition():
    with pytest.raises(ValueError):
        split([dict(rows()[0], y=float("nan")), *rows()[1:]], blocks=["area"])


def test_distances_report_what_an_observed_only_auxiliary_cannot_do():
    f = [
        dict(id=i, y=i if i < 3 else None, x=x, z=z, only=y)
        for i, (x, z, y) in enumerate(
            [
                ("a", 0, 1),
                ("a", 10, 1),
                ("a", 0, 1),
                ("b", 30, None),
                ("a", 0, None),
                ("c", None, None),
            ]
        )
    ]
    support = profile_support(f, unit="id", target="y", kinds={"x": "categorical", "z": "numeric"})
    assert support["observed"]["exact_joint_match"] == 2
    assert support["missing"]["exact_joint_match"] == 1
    assert support["missing"]["complete"] == 2 and support["missing"]["outside_any"] == 2
    assert support["units"][3]["nearest"] == 1.5
    assert support["units"][3]["outside"] == ["x", "z"]
    assert support["units"][5]["nearest"] is None
    partial = profile_support(f, unit="id", target="y", kinds={"only": "categorical"})
    assert partial["missing"]["complete"] == 0 and partial["observed"]["complete"] == 3
    assert (
        profile_support([dict(id=1, y=None, x=0)], unit="id", target="y", kinds={"x": "numeric"})[
            "missing"
        ]["comparable"]
        == 0
    )


def test_similarity_is_computed_on_training_with_repeated_support():
    train = [dict(y=i % 2, exact=1 - i % 2, near=1 - i % 2 if i else 0, name=i) for i in range(20)]
    result = training_similarity(
        train,
        target="y",
        kind="categorical",
        kinds=dict.fromkeys(["exact", "name", "near"], "categorical"),
    )
    assert result["exact"]["minimum_recode_errors"] == 0
    assert result["near"]["minimum_recode_errors"] == 1
    assert result["name"]["repeated_rows"] == 0


def test_multi_source_overlap_uses_any_shared_identifier_and_preserves_id_types():
    frame = rows()[:10]
    for r, s in zip(
        frame,
        (["x", 1, 1], '[1, "y"]', ["1"], ["z", "x"], [], None, "", "[]", [None, "x"], ["   "]),
        strict=True,
    ):
        r.update(originals=s)
    trial = split(frame, purge_links=["originals"])
    assert trial.ineligible == {i: "unresolved_group:originals" for i in range(4, 10)}
    parts = {p.test: p for p in trial.partitions}
    assert parts[(0,)].train == (2,)
    assert parts[(0,)].purged == (1, 3)
    # Do not purge a training row connected only through another, already purged row.
    assert parts[(1,)].train == (2, 3)
    assert parts[(1,)].purged == (0,)
    assert parts[(2,)].train == (0, 1, 3)
    assert parts[(3,)].purged == (0,)
    assert "originals" not in parts[(0,)].shared
    masked = split(frame, purge_links=["originals"], within=["language"])
    assert masked.ineligible[0] == "no_training_peer"
    assert masked.ineligible[1] == "no_training_peer"


def test_link_purge_can_come_from_an_unscored_member_of_the_original_holdout():
    records = [
        dict(unit="A", y=1, block=0, region="r1", works=["book 1"]),
        dict(unit="B", y=0, block=0, region="r2", works=["book 2"]),
        dict(unit="C", y=0, block=1, region="r2", works=["book 1"]),
        dict(unit="D", y=1, block=1, region="r2", works=["book 3"]),
    ]
    design = Holdout(name="regional", blocks=["block"], within=["region"], purge_links=["works"])
    trial = split_records(records, unit="unit", target="y", design=design)
    part = next(p for p in trial.partitions if 1 in p.test)
    assert part.no_training_peer == (0,)
    assert part.test == (1,) and part.purged == (2,) and part.train == (3,)
    assert trial.ineligible[0] == "no_training_peer"


def test_several_links_are_independent_axes_and_are_not_available_for_stratifying():
    frame = rows()[:4]
    for i, r in enumerate(frame):
        r.update(book=[i // 2], fieldwork=[i % 2])
    plan = split(frame, purge_links=["book", "fieldwork"])
    assert all(p.train == (3 - p.test[0],) for p in plan.partitions)
    for key in ("language", "id", "y"):
        with pytest.raises(ValueError, match="separate"):
            split(frame, purge_links=[key])
    with pytest.raises(ValueError, match="Missing link column"):
        split(frame, purge_links=["absent"])
    for x in ("a,b", '"word"', {"key": 1}, [[2]], "[Infinity]"):
        with pytest.raises(ValueError):
            split([{**frame[0], "book": x}], purge_links=["book"])
