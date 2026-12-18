"""Complete designs and joint simulation draws are normal, research-owned files."""

import hashlib
from uuid import uuid4

import pytest

from grammosaic.errors import ConflictError, NotFoundError
from grammosaic.research import code
from grammosaic.research.code_inputs import ArtifactInput, FrozenRunInput, resolve_files
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import create


@pytest.fixture
def posterior(clients):
    client, visitor, cfg = clients
    scope = (
        client.app.state.research,
        client.get("/api/auth/me").json()["id"],
        create(client)["id"],
    )

    def execute(script, files=(), language="python"):
        run = code.execute(
            *scope,
            code.CodeCommand(
                operation_id=uuid4().hex,
                title="No fixed model lifecycle",
                code=script,
                language=language,
                files=list(files),
            ),
        )
        assert run.status == "succeeded", (run.error, run.stderr)
        return run

    table = execute("open('outputs/design.csv','w').write('id,x,y\\na,0,1\\nb,1,3\\nc,2,2\\n')")
    # Unit residual variance and independent N(0,1) coefficient priors.
    run = execute(
        """
record <- jsonlite::read_json('files.json')[[1]]
d <- read.csv(record$path)
X <- model.matrix(~x,d)
V <- solve(crossprod(X) + diag(2))
mu <- drop(V %*% crossprod(X,d$y))
set.seed(83)
B <- sweep(matrix(rnorm(4000),ncol=2)%*%chol(V),2,mu,'+')
saveRDS(list(ids=d$id,beta=B,eta=B %*% t(X)), 'outputs/draws.rds')
""",
        [
            ArtifactInput(
                kind="artifact", name="design.csv", run_id=table.id, artifact_name="design.csv"
            )
        ],
        language="r",
    )
    files = [
        FrozenRunInput(kind="run_input", run_id=run.id, name="design.csv"),
        ArtifactInput(kind="artifact", name="draws.rds", run_id=run.id, artifact_name="draws.rds"),
    ]
    return scope, run, files, execute


def test_full_input_and_draws_preserve_native_shape_beyond_a_run(posterior, tmp_path):
    scope, run, files, execute = posterior
    mounted = resolve_files(*scope, files, tmp_path / "read")
    assert mounted[0].sha256 == run.resolved_files[0].sha256
    assert mounted[1].sha256 == run.artifacts[0].sha256
    for item in mounted:
        assert (
            item.sha256 == hashlib.sha256((tmp_path / "read" / item.name).read_bytes()).hexdigest()
        )
    replay = execute(
        """
inputs <- jsonlite::read_json('files.json')
data <- read.csv(inputs[[1]]$path)
posterior <- readRDS(inputs[[2]]$path)
X <- model.matrix(~x,data)
V <- solve(crossprod(X) + diag(2))
stopifnot(identical(posterior$ids,data$id), identical(dim(posterior$eta),c(2000L,3L)),
    max(abs(posterior$eta - posterior$beta %*% t(X))) < 1e-10,
    max(abs(cov(posterior$beta) - V)) < .06)
""",
        files,
        language="r",
    )
    assert [a.sha256 for a in replay.resolved_files] == [a.sha256 for a in mounted]


def test_input_and_posterior_remain_scoped_to_study_and_owner(posterior, clients, tmp_path):
    scope, _, files, _ = posterior
    service, owner, rid = scope
    client, visitor, _ = clients
    other = visitor.get("/api/auth/me").json()["id"]
    for owner_id, study in [(other, rid), (owner, create(client)["id"])]:
        for file in files:
            with pytest.raises(NotFoundError):
                resolve_files(service, owner_id, study, [file], tmp_path / uuid4().hex)


def test_saved_input_and_posterior_cannot_be_invented_or_changed(posterior, tmp_path):
    scope, run, files, _ = posterior
    design = code._root(scope[0], scope[2], run.id) / "files" / files[0].name
    draws, _ = code.read_artifact(*scope, run.id, "draws.rds")
    for path, request in zip((design, draws), files, strict=True):
        path.chmod(0o600)
        path.write_bytes(b"unrelated values")
        with pytest.raises(ConflictError, match="changed"):
            resolve_files(*scope, [request], tmp_path / uuid4().hex)
        path.parent.chmod(0o700)
        path.unlink()
        with pytest.raises(NotFoundError):
            resolve_files(*scope, [request], tmp_path / uuid4().hex)
        assert not path.exists()
