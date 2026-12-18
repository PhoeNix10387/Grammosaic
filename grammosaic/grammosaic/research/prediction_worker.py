"""Optional interface for a Python script in an isolated assessment sandbox."""

import json
from pathlib import Path


def run_worker(fit, predict):
    """Fit returns (JSON model, selected field names, decisions). Predict returns id -> value.

    A script needing a native fitted object can instead implement the two phases
    directly using the same filenames. The host never deserializes a fitted model.
    """
    request = json.loads(Path("input.json").read_bytes())
    rows = request["rows"]
    task = dict(request["task"], seed=request["seed"])
    if request["phase"] == "fit":
        model, selected, decisions = fit(rows, task)
        Path("outputs/model").write_text(json.dumps(model, allow_nan=False), encoding="utf8")
        Path("outputs/training.json").write_text(
            json.dumps(dict(selected=selected, decisions=decisions), allow_nan=False),
            encoding="utf8",
        )
    elif request["phase"] == "predict":
        model = json.loads(Path("files/model").read_bytes())
        predictions = predict(model, rows, task)
        Path("outputs/predictions.json").write_text(
            json.dumps(predictions, allow_nan=False), encoding="utf8"
        )
    else:
        raise ValueError("Use code.execute with assessment for this script")
