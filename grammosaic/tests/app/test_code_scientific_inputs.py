"""Exact saved scientific files, using isolated synthetic sealed inputs and joint draws."""
# ruff: noqa: F401,F811

import base64
import hashlib
import io
import json

import numpy as np
import pytest
from scipy.io import mmread

from grammosaic.errors import NotFoundError
from grammosaic.modeling.methods import additive_service
from grammosaic.research.code_inputs import ModelInput, PosteriorInput, resolve_files
from tests.fixtures.relationships import owned, saved
from tests.fixtures.workspace import clients, create


def export(owned, request, directory):
    files = resolve_files(
        owned.service.research, owned.owner, owned.research["id"], [request], directory
    )
    return files[0], json.loads((directory / request.name).read_text())


def test_model_input_exports_full_original_design_basis_mappings_and_native_files(owned, tmp_path):
    receipt, payload = export(
        owned,
        ModelInput(kind="model_input", name="model.json", input_job_id="input-job"),
        tmp_path / "files",
    )
    assert receipt.kind == "model_input" and receipt.format == "json"
    assert payload["identity"]["input_id"] == owned.input_id
    assert payload["identity"]["plan_id"] == owned.plan["id"]
    original = additive_service.read_input(owned.input_dir, expected_input_id=owned.input_id)
    assert payload["input"] == original
    artifacts = payload["artifacts"]
    manifest = json.loads((owned.input_dir / "manifest.json").read_text())
    assert set(artifacts) == set(manifest["files"])
    for name, artifact in artifacts.items():
        raw = (owned.input_dir / name).read_bytes()
        assert artifact["sha256"] == hashlib.sha256(raw).hexdigest()
        if artifact["format"] == "json":
            assert artifact["value"] == json.loads(raw)
        elif artifact["format"] == "base64":
            assert base64.b64decode(artifact["bytes"]) == raw
        else:
            assert artifact["text"].encode() == raw
    matrix = mmread(io.StringIO(artifacts["design.mtx"]["text"]), spmatrix=False)
    assert np.allclose(matrix.toarray(), original["design"]["matrix"])
    assert "phylogeny_basis.mtx" in artifacts and "phylogeny.json" in artifacts
    assert artifacts["contributions.json"]["value"]
    assert "artifacts" not in receipt.provenance and "input" not in receipt.provenance
    assert (tmp_path / "files" / "model.json").stat().st_mode & 0o222 == 0


def test_posterior_exports_original_joint_draws_and_describes_them_in_receipt(owned, tmp_path):
    receipt, payload = export(
        owned,
        PosteriorInput(kind="posterior", name="posterior.json", result_id="saved-result"),
        tmp_path / "files",
    )
    original = json.loads((owned.run_dir / "joint-posterior.json").read_text())
    assert payload["posterior"] == original
    assert payload["conditioning"]["contributions"] == json.loads(
        (owned.run_dir / "input-contributions.json").read_text()
    )
    assert payload["identity"]["result_id"] == "saved-result"
    assert payload["identity"]["content_result_id"] == owned.result_id
    assert payload["identity"]["input_id"] == owned.input_id
    assert payload["identity"]["run_id"] == "saved-run"
    assert payload["axes"]["linear_predictors"] == ["saved_joint_draw", "language_keys"]
    assert receipt.rows == 2000
    assert receipt.provenance["sampling_seed"] == original["sampling_seed"]
    assert all(not isinstance(value, (dict, list)) for value in receipt.provenance.values())
    assert receipt.layout["fields"]["posterior"] == "object"
    objects = receipt.preview["structure"]["objects"]
    assert objects["axes"]["example_fields"]["linear_predictors"] == {"type": "array", "count": 2}
    assert "linear_predictors" in objects["posterior"]["fields"]
    posterior_examples = objects["posterior"]["example_fields"]
    assert posterior_examples["language_keys"] == {
        "type": "array",
        "count": len(original["language_keys"]),
    }
    assert all(
        example == {"type": "array", "count": len(original[key])}
        for key, example in posterior_examples.items()
        if isinstance(original[key], list)
    )
    assert '"first_item"' not in json.dumps(objects["posterior"])
    assert json.dumps(original["linear_predictors"], separators=(",", ":")) not in (
        receipt.model_dump_json()
    )


@pytest.mark.parametrize("kind", ["model_input", "posterior"])
def test_scientific_exports_reject_foreign_research_and_owner(owned, tmp_path, kind):
    request = (
        ModelInput(kind=kind, name="input.json", input_job_id="input-job")
        if kind == "model_input"
        else PosteriorInput(kind=kind, name="posterior.json", result_id="saved-result")
    )
    other_research = create(owned.a)["id"]
    foreign_owner = owned.b.get("/api/auth/me").json()["id"]
    for index, (owner, research_id) in enumerate(
        [
            (owned.owner, other_research),
            (foreign_owner, owned.research["id"]),
        ]
    ):
        with pytest.raises(NotFoundError):
            resolve_files(
                owned.service.research, owner, research_id, [request], tmp_path / f"foreign-{index}"
            )


def test_missing_posterior_is_explicit_and_never_regenerated(owned, tmp_path, monkeypatch):
    original_reader = additive_service.read_result

    def absent(*args, **kwargs):
        return original_reader(*args, **kwargs).model_copy(update={"joint_posterior": None})

    monkeypatch.setattr(additive_service, "read_result", absent)
    with pytest.raises(ValueError, match="joint_posterior_material_unavailable"):
        export(
            owned,
            PosteriorInput(kind="posterior", name="missing.json", result_id="saved-result"),
            tmp_path / "files",
        )


def test_saved_scientific_files_are_readable_in_isolated_open_code(owned):
    from uuid import uuid4

    from grammosaic.research import code

    result = code.execute(
        owned.service.research,
        owned.owner,
        owned.research["id"],
        code.CodeCommand(
            operation_id=uuid4().hex,
            title="Synthetic saved scientific reads",
            language="python",
            files=[
                ModelInput(kind="model_input", name="model.json", input_job_id="input-job"),
                PosteriorInput(kind="posterior", name="posterior.json", result_id="saved-result"),
            ],
            code="""import json
from pathlib import Path
files=json.loads(Path('files.json').read_text())
materials={f['kind']:json.loads(Path(f['path']).read_text()) for f in files}
model=materials['model_input']
posterior=materials['posterior']
assert model['identity']['input_id']==posterior['identity']['input_id']
assert 'phylogeny_basis.mtx' in model['artifacts']
p=posterior['posterior']
assert len(p['linear_predictors'])==p['draws']==2000
assert len(p['linear_predictors'][0])==len(p['language_keys'])
assert len(p['hyperparameter_draws']['values'])==p['draws']
from research_methods.models.binary.posterior import validate_shared_posterior
from research_methods.models.binary.probabilities import posterior_summary
from scipy.special import expit
import numpy as np
validate_shared_posterior(p, input_id=model['identity']['input_id'],
    contributions=posterior['conditioning']['contributions'],
    specification=posterior['conditioning']['specification'])
probabilities=expit(np.asarray(p['linear_predictors']))
summary=posterior_summary(probabilities[:, 0]).model_dump(mode='json')
assert 0 <= summary['q025'] <= summary['median'] <= summary['q975'] <= 1
Path('outputs/read.json').write_text(json.dumps({'draws':p['draws'], 'probability':summary}))
""",
        ),
    )
    assert result.status == "succeeded", (result.error, result.stderr)
    assert {item.kind for item in result.resolved_files} == {"model_input", "posterior"}
    assert result.artifacts[0].name == "read.json"


@pytest.mark.parametrize("kind", ["model_input", "posterior"])
def test_scientific_export_rejects_changed_sealed_numerical_bytes(owned, tmp_path, kind):
    from grammosaic.errors import AssetChangedError

    if kind == "model_input":
        (owned.input_dir / "phylogeny_basis.mtx").write_text("changed synthetic basis")
        request = ModelInput(kind=kind, name="model.json", input_job_id="input-job")
    else:
        (owned.run_dir / "joint-posterior.json").write_text("changed synthetic draws")
        request = PosteriorInput(kind=kind, name="posterior.json", result_id="saved-result")
    with pytest.raises(AssetChangedError):
        export(owned, request, tmp_path / "files")
