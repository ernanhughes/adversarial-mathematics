"""P4 orchestration: verified P3 input to an executable notebook bundle."""

from __future__ import annotations

import tempfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from math_engine.notebook_execution import ExecutedNotebook, execute_notebook
from math_engine.notebook_plans import (
    NotebookPlan,
    load_validated_plan,
)
from math_engine.notebook_projection import (
    NotebookProjection,
    VerifiedP3Bundle,
    build_projection,
    load_verified_p3_bundle,
)
from math_engine.notebook_rendering import RenderedNotebook, render_notebook
from math_engine.notebook_reporting import (
    DETERMINISM_CHECKS,
    NotebookIndex,
    verify_notebook_bundle,
    write_notebook_bundle,
)


class NotebookPipelineError(ValueError):
    """Raised when the P4 build pipeline cannot proceed safely."""


@dataclass(frozen=True)
class NotebookBuild:
    plan: NotebookPlan
    p3: VerifiedP3Bundle
    projection: NotebookProjection
    rendered: RenderedNotebook
    execution: ExecutedNotebook
    index: NotebookIndex
    determinism_checks: tuple[str, ...]


def build_notebook(
    repo_root: Path,
    plan_path: Path,
    dossier_bundle: Path,
    output_dir: Path,
    *,
    clean: bool = False,
    clock=datetime.now,
) -> NotebookBuild:
    """Build, execute, verify, and publish a P4 bundle with staged publication."""

    repo_root = repo_root.resolve()
    plan = load_validated_plan(repo_root, plan_path)
    p3 = load_verified_p3_bundle(repo_root, dossier_bundle)
    projection = build_projection(plan, p3)
    rendered = render_notebook(plan, projection)
    second = render_notebook(plan, projection)
    if rendered.source_bytes != second.source_bytes:
        raise NotebookPipelineError("source notebook rendering is not deterministic")
    if rendered.data_bytes != second.data_bytes:
        raise NotebookPipelineError("notebook data rendering is not deterministic")
    determinism_checks = DETERMINISM_CHECKS
    with tempfile.TemporaryDirectory(prefix="math-p4-exec-") as directory:
        workdir = Path(directory)
        (workdir / "notebook-data.json").write_bytes(rendered.data_bytes)
        execution = execute_notebook(plan, rendered.source_bytes, workdir)
    index = write_notebook_bundle(
        repo_root,
        dossier_bundle,
        output_dir,
        plan,
        projection,
        rendered,
        execution,
        plan_path=plan_path,
        clean=clean,
        clock=clock,
    )
    verify_notebook_bundle(
        repo_root,
        output_dir,
        dossier_bundle=dossier_bundle,
        plan_path=plan_path,
        reexecute=False,
    )
    return NotebookBuild(
        plan=plan,
        p3=p3,
        projection=projection,
        rendered=rendered,
        execution=execution,
        index=index,
        determinism_checks=determinism_checks,
    )
