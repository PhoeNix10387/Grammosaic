"""Category eligibility without changing source values or their interpretation."""


def selected_code(code, included_codes):
    """Test category membership using the original JSON identity."""
    from grammosaic.data.measurements.semantics import code_key

    return included_codes is None or code_key(code) in {code_key(v) for v in included_codes}


def validate_included_codes(definition, codes):
    """Reject unknown or repeated codes at the adoption write boundary."""
    from grammosaic.data.measurements.semantics import code_key

    if codes is None:
        return
    declared = {code_key(category.code) for category in definition.value_domain.categories}
    keys = [code_key(code) for code in codes]
    if len(keys) != len(set(keys)):
        raise ValueError("Included category codes must be unique")
    if not set(keys) <= declared:
        raise ValueError("Included category codes must belong to the adopted measurement")
