"""Domain readings retain actual choices and the distinctions needed to interpret them."""

import json
from copy import deepcopy

from grammosaic.modeling.methods.method_reading import method_reading
from grammosaic.research.objects import PlanDefinition


def test_saved_method_reads_actual_pc_tails_and_keeps_definition_unchanged():
    definition = PlanDefinition(
        y_id="grambank:Y",
        y_codes={"original_a": 1, "original_b": 0},
        intercept_prior={"center": -0.4, "sd": 0.8},
        parameters={
            "phylogeny": {"sigma":2,"probability":0.1},
            "spatial": {"sigma":0.7,"sigma_probability":0.2,"range_km":2500,
                        "range_probability":0.05,"mesh_globe":16},
        },
        terms=[
            {
                "variable_id": "dplace:X",
                "kind": "ordinal",
                "code_ids": ["a", "b"],
                "ordered_code_ids": ["b", "a"],
                "prior": {"pairwise_log_odds_sd": 0.4},
            }
        ],
    ).model_dump(mode="json")
    original = deepcopy(definition)
    reading = method_reading(definition)
    assert definition == original
    assert reading["values_source"] == "saved_definition"
    assert reading["observation"]["saved_y_codes"] == {"original_a": 1, "original_b": 0}
    assert reading["fixed_priors"]["saved_intercept_prior"]["sd"] == 0.8
    assert reading["fixed_priors"]["saved_terms"] == definition["terms"]
    assert reading["parameters"]["spatial"]["value"]["mesh_globe"] == 16
    assert [prior["adopted_statement"] for prior in reading["pc_priors"]] == [
        "P(sigma_g > 2.0) = 0.1",
        "P(sigma_f > 0.7) = 0.2",
        "P(rho_km < 2500.0) = 0.05",
    ]
    reading["fixed_priors"]["saved_terms"][0]["prior"]["pairwise_log_odds_sd"] = 99
    assert definition == original
    json.dumps(reading, ensure_ascii=False, allow_nan=False)


def test_incomplete_saved_choices_are_never_completed_from_starting_values():
    definition = {
        "intercept_prior":{"center":0.3,"sd":None},
        "parameters":{"phylogeny":None,"spatial":{"range_km":2300,"range_probability":None}},
        "terms":[{"variable_id":"dplace:X","kind":"continuous","prior":None}],
    }
    reading = method_reading(definition)
    assert reading["parameters"]["phylogeny"]["value"] is None
    assert reading["parameters"]["spatial"]["value"]["range_probability"] is None
    assert reading["fixed_priors"]["saved_intercept_prior"]["sd"] is None
    assert reading["fixed_priors"]["saved_terms"][0]["prior"] is None
    assert all(prior["adopted_statement"] is None for prior in reading["pc_priors"])


def test_method_only_has_no_adopted_values():
    reading = method_reading()
    assert reading["values_source"] == "method_only"
    assert all(parameter["value"] is None for parameter in reading["parameters"].values())
    assert reading["fixed_priors"]["saved_terms"] is None


def test_method_keeps_language_likelihood_and_joint_probability_estimands_explicit():
    reading = method_reading()
    observation = reading["observation"]
    assert observation["society_linear_predictor"] == (
        "eta_ls = alpha + sum_h u_h[X_h,ls] + sum_j beta_j*z_j,ls + g_l + f(q_s)"
    )
    assert observation["language_linear_predictor"] == "eta_l = sum_s eta_ls / n_l"
    assert observation["likelihood"] == "Y_l ~ Bernoulli(logistic(eta_l))"
    probabilities = reading["probability_outputs"]
    assert "每种语言等权" in probabilities["reference_population"]
    assert "保留其他X、实际谱系效应和各社会位置空间场" in probabilities["category_probability"]
    assert "P_to^(d) - P_from^(d)" in probabilities["category_difference"]
    assert "不是logistic(eta_to-eta_from)" in probabilities["category_difference"]
    assert reading["posterior_summary"]["point"] == "median"
    assert reading["posterior_summary"]["quantiles"] == [0.025, 0.5, 0.975]
    assert "实际观察最小值至最大值" in probabilities["continuous_curve"]
    assert "加权经验CDF逆函数" in probabilities["continuous_q25_q75"]
    assert "P(Q75)-P(Q25)" in probabilities["continuous_q25_q75"]
    assert "展示参照类别不改变模型或联合先验" in reading["fixed_priors"]["centered_index"]
