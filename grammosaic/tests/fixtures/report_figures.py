"""Shared synthetic fixtures; no scientific recomputation."""

import pytest


def posterior(a, b, c):
    return dict(q025=a, median=b, q975=c)


@pytest.fixture
def result():
    return dict(
        id="handle",
        run_id="run",
        input_job_id="job",
        plan={},
        current_specification_matches=True,
        value=dict(
            result_id="content",
            input=dict(
                input_id="input",
                measurements=[dict(variable_id="x", name="变量<script>")],
                terms=[
                    dict(
                        variable_id="x",
                        levels=[dict(code_id="a", label="甲类"), dict(code_id="b", label="乙类")],
                    )
                ],
                outcome=dict(name="响应", event=dict(code_id="yes", label="事件")),
            ),
            contrasts=[],
            category_probabilities=dict(
                status="complete",
                result=dict(
                    input_id="input",
                    result_id="content",
                    limitations=["共同支持有限"],
                    continuous=[],
                    categories=[
                        dict(variable_id="x", code_id="a", posterior=posterior(0.1, 0.2, 0.3)),
                        dict(variable_id="other", code_id="a", posterior=posterior(0.8, 0.9, 1)),
                    ],
                    differences=[
                        dict(
                            variable_id="x",
                            from_code_id="a",
                            to_code_id="b",
                            posterior=posterior(-0.1, 0.1, 0.3),
                        ),
                        dict(
                            variable_id="x",
                            from_code_id="b",
                            to_code_id="a",
                            posterior=posterior(-0.3, -0.1, 0.1),
                        ),
                    ],
                ),
            ),
        ),
    )


def select(kind="probability", estimand="overall"):
    return dict(result_handle="handle", variable_id="x", kind=kind, estimand=estimand)
