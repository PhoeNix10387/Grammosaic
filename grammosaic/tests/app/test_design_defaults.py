"""Published starting values carry the same domain meanings as saved plan reads."""

from grammosaic.app.relationships.defaults import ResearchDesignDefaults, design_defaults
from grammosaic.modeling.methods.method_reading import method_reading


def test_design_defaults_publish_explicit_starting_values_with_domain_method():
    defaults = design_defaults()
    value = defaults.model_dump(mode="json")
    assert value["method"] == method_reading(
        {
            key: value[key]
            for key in ("intercept_prior", "category_prior", "continuous_prior", "parameters")
        },
        values_source="starting_values",
    )
    assert value["method"]["values_source"] == "starting_values"
    assert [prior["adopted_statement"] for prior in value["method"]["pc_priors"]] == [
        "P(sigma_g > 1.0) = 0.05",
        "P(sigma_f > 1.0) = 0.05",
        "P(rho_km < 1000.0) = 0.5",
    ]
    assert ResearchDesignDefaults.model_validate_json(defaults.model_dump_json()) == defaults
