"""Synthetic family support and paired draws; no fitting or model calls."""

import numpy as np

from grammosaic.modeling.methods import additive_contracts as c


def family():
    summary = dict(mean=1, sd=0.1, q025=0.8, median=1, q975=1.2)
    return c.FamilyResult(
        focal_variable_id="x",
        kind="categorical",
        codes=["a", "b", "absent"],
        intercept_sigma=summary,
        coefficient_sigma=summary,
        support=[
            dict(
                family_root=root,
                languages=n,
                contributions=n * 2,
                category_languages={"a": n, "b": n, "absent": 0},
                category_support={"a": 3, "b": support, "absent": 0},
            )
            for root, n, support in [
                ("nine", 9, 3),
                ("ten", 10, 3),
                ("below", 10, 2.99999),
                ("other", 12, 4),
            ]
        ],
    )



def material():
    x = np.array([-2.0, -1.0, 0.0, 1.0, 2.0])
    # Identical variation in all families cancels in their paired difference.
    coefficients = np.tile(np.column_stack([x, x]), (1, 4))
    coefficients[:, 6:8] += [1.0, 0.0]
    return dict(
        input_id="input",
        draws=5,
        family_coefficients={"coefficient": coefficients.tolist()},
        focal_global_coefficients={
            "category": {"u1": x.tolist(), "u2": (2 * x).tolist(), "u3": (3 * x).tolist()}
        },
    )

