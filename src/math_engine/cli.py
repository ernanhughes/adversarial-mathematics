"""Command-line entry point for deterministic investigations."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

from math_engine.adapters.builtins import build_default_registry
from math_engine.adapters.protocol import AdapterError
from math_engine.case_reporting import CaseOutputError
from math_engine.case_runner import CaseRunError, compile_case_manifest, run_case
from math_engine.cases import CaseManifestError, load_case_manifest
from math_engine.cross_kernel import P9Error, P9ValidationVector
from math_engine.dossier_pipeline import build_dossiers, load_plan_context
from math_engine.dossier_plans import DossierPlanError, load_dossier_plan
from math_engine.dossier_reporting import (
    DossierOutputError,
    verify_dossier_bundle,
    write_dossier_bundle,
)
from math_engine.evidence_identity import (
    EvidenceIdentityError,
    build_evidence_identity,
    compare_evidence_identities,
    evidence_identity_bytes,
    load_evidence_identity,
    verify_evidence_identity,
)
from math_engine.experiments.lorentz import claims_as_json, run_math01
from math_engine.external_notebook import ExternalNotebookError
from math_engine.external_qualification import (
    ExternalQualificationError,
    load_validated_external_pilot,
)
from math_engine.external_reporting import (
    ExternalOutputError,
    build_external_bundle,
    verify_external_bundle,
)
from math_engine.findings_cli import add_finding_parser, run_finding_command
from math_engine.notebook_execution import (
    NotebookDependencyError,
    NotebookExecutionError,
)
from math_engine.notebook_pipeline import (
    NotebookPipelineError,
    build_notebook,
    load_validated_plan,
)
from math_engine.notebook_plans import NotebookPlanError
from math_engine.notebook_projection import NotebookProjectionError
from math_engine.notebook_rendering import NotebookRenderError
from math_engine.notebook_reporting import (
    NotebookOutputError,
    verify_notebook_bundle,
)
from math_engine.p8_bundle import (
    P8BundleError,
    build_p8_bundle,
    verify_p8_bundle,
)
from math_engine.p8_pipeline import (
    P8PipelineError,
    acquire_p8_sources,
    qualify_p8,
    validate_p8_plan,
)
from math_engine.p9_pipeline import (
    build_bundle as build_p9_bundle,
)
from math_engine.p9_pipeline import (
    validate_plan as validate_p9_plan,
)
from math_engine.p9_pipeline import (
    verify_bundle as verify_p9_bundle,
)
from math_engine.p10a import P10AError, P10AValidationVector
from math_engine.p10a_pipeline import (
    build_bundle as build_p10a_bundle,
)
from math_engine.p10a_pipeline import (
    validate_plan as validate_p10a_plan,
)
from math_engine.p10a_pipeline import (
    verify_bundle as verify_p10a_bundle,
)
from math_engine.p10b import P10BError, P10BValidationVector
from math_engine.p10b_pipeline import (
    build_bundle as build_p10b_bundle,
)
from math_engine.p10b_pipeline import (
    validate_plan as validate_p10b_plan,
)
from math_engine.p10b_pipeline import (
    verify_bundle as verify_p10b_bundle,
)
from math_engine.proofs.cli import add_parser as add_proof_parser
from math_engine.proofs.cli import run_proof_command
from math_engine.publication import (
    PublicationError,
    build_publication,
    load_publication,
    publication_summary,
    verify_publication,
)
from math_engine.publication_release import (
    ReleaseError,
    build_release_candidate,
    verify_release_candidate,
)
from math_engine.reconstruction import ReconstructionError
from math_engine.reconstruction_reporting import (
    ReconstructionOutputError,
    build_reconstruction_bundle,
    validate_reconstruction_plan,
    verify_reconstruction_bundle,
)
from math_engine.repair_reporting import (
    RepairOutputError,
    build_repair_bundle,
    validate_repair_plan,
    verify_repair_bundle,
)
from math_engine.validation_profiles import (
    DEFAULT_EXTERNAL_TIMEOUT_SECONDS,
    MAX_EXTERNAL_TIMEOUT_SECONDS,
)


def _bounded_timeout(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("timeout must be an integer") from exc
    if parsed <= 0 or parsed > MAX_EXTERNAL_TIMEOUT_SECONDS:
        raise argparse.ArgumentTypeError(
            f"timeout must be between 1 and {MAX_EXTERNAL_TIMEOUT_SECONDS} seconds"
        )
    return parsed


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="math-engine")
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=Path.cwd(),
        help="repository root (default: current working directory)",
    )
    command = parser.add_subparsers(dest="command", required=True)
    math01 = command.add_parser("math01", help="MATH01 Lorentz qualification")
    action = math01.add_subparsers(dest="action", required=True)
    run = action.add_parser("run", help="execute installed paths and write evidence")
    run.add_argument("--output", type=Path, default=Path("artifacts/math01"))
    run.add_argument(
        "--external-timeout",
        type=_bounded_timeout,
        default=DEFAULT_EXTERNAL_TIMEOUT_SECONDS,
        help="external proof timeout in seconds (default: 120; maximum: 600)",
    )
    run.add_argument(
        "--clean",
        action="store_true",
        help="remove stale report/claim/result JSON before writing the new bundle",
    )
    action.add_parser("validate", help="validate and fingerprint claim contracts")

    adapters = command.add_parser("adapters", help="inspect the trusted adapter registry")
    adapters_action = adapters.add_subparsers(dest="action", required=True)
    adapters_action.add_parser("list", help="list registered adapter descriptors")

    case = command.add_parser("case", help="validate or run a declarative case manifest")
    case_action = case.add_subparsers(dest="action", required=True)
    validate = case_action.add_parser("validate", help="validate a case manifest")
    validate.add_argument("manifest", type=Path)
    execute = case_action.add_parser("run", help="execute a validated case manifest")
    execute.add_argument("manifest", type=Path)
    execute.add_argument(
        "--output",
        type=Path,
        default=Path(".ci/math-val01-p2"),
        help="P2 output bundle (default: .ci/math-val01-p2)",
    )
    execute.add_argument(
        "--clean",
        action="store_true",
        help="remove only files owned by a previous P2 run before writing",
    )

    dossier = command.add_parser(
        "dossier", help="validate, build, or verify P3 validation dossiers"
    )
    dossier_action = dossier.add_subparsers(dest="action", required=True)
    validate_plan = dossier_action.add_parser(
        "validate", help="validate a declarative dossier plan"
    )
    validate_plan.add_argument("plan", type=Path)
    build = dossier_action.add_parser("build", help="build dossiers from a fresh P2 bundle")
    build.add_argument("plan", type=Path)
    build.add_argument(
        "--case-bundle",
        type=Path,
        default=Path(".ci/math-val01-p2"),
        help="P2 execution bundle (default: .ci/math-val01-p2)",
    )
    build.add_argument(
        "--output",
        type=Path,
        default=Path(".ci/math-val01-p3"),
        help="P3 dossier bundle (default: .ci/math-val01-p3)",
    )
    build.add_argument(
        "--clean",
        action="store_true",
        help="remove only files owned by a previous P3 build",
    )
    verify = dossier_action.add_parser("verify", help="verify an existing P3 dossier bundle")
    verify.add_argument("bundle", type=Path)

    notebook = command.add_parser(
        "notebook", help="validate, build, or verify P4 investigation notebooks"
    )
    notebook_action = notebook.add_subparsers(dest="action", required=True)
    validate_notebook_plan = notebook_action.add_parser(
        "validate", help="validate a declarative notebook plan"
    )
    validate_notebook_plan.add_argument("plan", type=Path)
    build_notebook_command = notebook_action.add_parser(
        "build", help="build and execute a notebook from a verified P3 bundle"
    )
    build_notebook_command.add_argument("plan", type=Path)
    build_notebook_command.add_argument(
        "--dossier-bundle",
        type=Path,
        default=Path(".ci/math-val01-p3"),
        help="verified P3 dossier bundle (default: .ci/math-val01-p3)",
    )
    build_notebook_command.add_argument(
        "--output",
        type=Path,
        default=Path(".ci/math-val01-p4"),
        help="P4 notebook bundle (default: .ci/math-val01-p4)",
    )
    build_notebook_command.add_argument(
        "--clean",
        action="store_true",
        help="remove only files owned by a previous P4 build",
    )
    verify_notebook_command = notebook_action.add_parser(
        "verify", help="independently verify an existing P4 notebook bundle"
    )
    verify_notebook_command.add_argument("bundle", type=Path)
    verify_notebook_command.add_argument(
        "--dossier-bundle",
        type=Path,
        default=Path(".ci/math-val01-p3"),
        help="verified P3 dossier bundle (default: .ci/math-val01-p3)",
    )
    verify_notebook_command.add_argument(
        "--plan",
        type=Path,
        default=Path("experiments/relativity/notebooks/math01.notebook-plan.json"),
        help="committed notebook plan used as the verification authority",
    )

    publication = command.add_parser(
        "publication",
        help="validate, build, or verify the static evidence explorer",
    )
    publication_action = publication.add_subparsers(dest="action", required=True)
    validate_publication = publication_action.add_parser(
        "validate", help="validate a publication plan and its pinned sources"
    )
    validate_publication.add_argument("plan", type=Path)
    build_publication_command = publication_action.add_parser(
        "build", help="build the deterministic static HTML/CSS publication"
    )
    build_publication_command.add_argument("plan", type=Path)
    build_publication_command.add_argument(
        "--output",
        type=Path,
        default=Path(".ci/chapter20-explorer"),
        help="static publication output (default: .ci/chapter20-explorer)",
    )
    build_publication_command.add_argument(
        "--clean",
        action="store_true",
        help="replace a previous publication output owned by this exporter",
    )
    verify_publication_command = publication_action.add_parser(
        "verify", help="verify a static publication against rebuilt sources"
    )
    verify_publication_command.add_argument("bundle", type=Path)
    verify_publication_command.add_argument(
        "--plan",
        type=Path,
        default=Path(
            "experiments/relativity/publications/"
            "chapter20-explorer.publication.json"
        ),
        help="publication plan used as the verification authority",
    )
    package_release_command = publication_action.add_parser(
        "package-release", help="package a verified publication release candidate"
    )
    package_release_command.add_argument("plan", type=Path)
    package_release_command.add_argument(
        "--publication",
        type=Path,
        default=Path(".ci/chapter20-explorer"),
        help="verified publication directory",
    )
    package_release_command.add_argument(
        "--output",
        type=Path,
        default=Path(".ci/chapter20-release-candidate"),
        help="release candidate package directory",
    )
    package_release_command.add_argument(
        "--manifest",
        type=Path,
        default=Path(".ci/chapter20-release-candidate.release.json"),
        help="release manifest path outside the package",
    )
    package_release_command.add_argument(
        "--source-commit", required=True, help="40-character source commit"
    )
    package_release_command.add_argument(
        "--reproduction-method",
        choices=("fresh_source_reproduction", "accepted_evidence_bundle"),
        default="accepted_evidence_bundle",
    )
    package_release_command.add_argument(
        "--fresh-mathematical-execution",
        action="store_true",
        help="record that the chain ran mathematical tools in this run",
    )
    package_release_command.add_argument("--ci-run-id")
    package_release_command.add_argument(
        "--engineering-status",
        choices=(
            "implementation_complete",
            "locally_verified",
            "ci_reproduced",
            "release_candidate_qualified",
            "pending",
            "failed",
        ),
        default="locally_verified",
    )
    package_release_command.add_argument(
        "--mathematical-approval",
        choices=("pending", "approved", "rejected"),
        default="pending",
    )
    package_release_command.add_argument(
        "--publication-authorization",
        choices=("not_authorized", "authorized"),
        default="not_authorized",
    )
    package_release_command.add_argument(
        "--toolchain", action="append", default=[], help="recorded toolchain string"
    )
    package_release_command.add_argument(
        "--note", action="append", default=[], help="release note"
    )
    verify_release_command = publication_action.add_parser(
        "verify-release", help="verify a packaged publication release candidate"
    )
    verify_release_command.add_argument("bundle", type=Path)
    verify_release_command.add_argument(
        "--manifest",
        type=Path,
        default=Path(".ci/chapter20-release-candidate.release.json"),
    )
    verify_release_command.add_argument(
        "--plan",
        type=Path,
        default=Path(
            "experiments/relativity/publications/"
            "chapter20-explorer.publication.json"
        ),
    )
    verify_release_command.add_argument(
        "--policy",
        type=Path,
        default=Path(
            "experiments/relativity/publications/"
            "chapter20-explorer.release-policy.json"
        ),
    )

    identity = command.add_parser(
        "identity", help="build, verify, or compare stable evidence identities"
    )
    identity_action = identity.add_subparsers(dest="action", required=True)
    build_identity = identity_action.add_parser(
        "build", help="build a stable evidence-identity sidecar"
    )
    build_identity.add_argument("--p2", type=Path, default=Path(".ci/math-val01-p2"))
    build_identity.add_argument("--p3", type=Path, default=Path(".ci/math-val01-p3"))
    build_identity.add_argument("--p4", type=Path, default=Path(".ci/math-val01-p4"))
    build_identity.add_argument(
        "--notebook-plan",
        type=Path,
        default=Path("experiments/relativity/notebooks/math01.notebook-plan.json"),
    )
    build_identity.add_argument("--output", type=Path, required=True)
    verify_identity = identity_action.add_parser(
        "verify", help="verify a sidecar against its source bundles"
    )
    verify_identity.add_argument("bundle", type=Path)
    verify_identity.add_argument("--p2", type=Path, default=Path(".ci/math-val01-p2"))
    verify_identity.add_argument("--p3", type=Path, default=Path(".ci/math-val01-p3"))
    verify_identity.add_argument("--p4", type=Path, default=Path(".ci/math-val01-p4"))
    verify_identity.add_argument(
        "--notebook-plan",
        type=Path,
        default=Path("experiments/relativity/notebooks/math01.notebook-plan.json"),
    )
    compare_identity = identity_action.add_parser(
        "compare", help="compare accepted and fresh stable evidence identities"
    )
    compare_identity.add_argument("accepted", type=Path)
    compare_identity.add_argument("fresh", type=Path)
    compare_identity.add_argument("--output", type=Path, required=True)
    compare_identity.add_argument(
        "--require-distinct-execution",
        action="store_true",
        help="fail unless the execution identities differ",
    )

    external = command.add_parser(
        "external", help="validate, build, or verify P5 external-source pilots"
    )
    external_action = external.add_subparsers(dest="action", required=True)
    validate_external = external_action.add_parser(
        "validate", help="validate an external-source pilot plan and its records"
    )
    validate_external.add_argument("plan", type=Path)
    build_external = external_action.add_parser(
        "build", help="build and execute the P5 qualification bundle"
    )
    build_external.add_argument("plan", type=Path)
    build_external.add_argument(
        "--output",
        type=Path,
        default=Path(".ci/math-val01-p5"),
        help="P5 bundle (default: .ci/math-val01-p5)",
    )
    build_external.add_argument(
        "--clean", action="store_true", help="remove only P5-owned files first"
    )
    verify_external = external_action.add_parser(
        "verify", help="independently verify a P5 qualification bundle"
    )
    verify_external.add_argument("bundle", type=Path)
    verify_external.add_argument(
        "--plan",
        type=Path,
        default=Path("experiments/external/euclid-i47/pilot-plan.json"),
        help="committed external pilot plan",
    )

    reconstruction = command.add_parser(
        "reconstruction",
        help="validate, build, or verify P6 external theorem reconstruction",
    )
    reconstruction_action = reconstruction.add_subparsers(dest="action", required=True)
    validate_reconstruction = reconstruction_action.add_parser(
        "validate", help="validate the P6 reconstruction plan and committed inputs"
    )
    validate_reconstruction.add_argument("plan", type=Path)
    build_reconstruction = reconstruction_action.add_parser(
        "build", help="execute and stage a fresh P6 qualification bundle"
    )
    build_reconstruction.add_argument("plan", type=Path)
    build_reconstruction.add_argument(
        "--output",
        type=Path,
        default=Path(".ci/math-val01-p6"),
        help="P6 bundle (default: .ci/math-val01-p6)",
    )
    build_reconstruction.add_argument(
        "--clean", action="store_true", help="remove only P6-owned files first"
    )
    verify_reconstruction = reconstruction_action.add_parser(
        "verify", help="independently verify and replay a P6 qualification bundle"
    )
    verify_reconstruction.add_argument("bundle", type=Path)
    verify_reconstruction.add_argument(
        "--plan",
        type=Path,
        default=Path("experiments/external/euclid-i47/reconstruction/qualification-plan.json"),
        help="committed P6 reconstruction plan",
    )
    repair = command.add_parser(
        "repair",
        help="validate, build, or verify P7 counterexample-guided repairs",
    )
    repair_action = repair.add_subparsers(dest="action", required=True)
    validate_repair = repair_action.add_parser(
        "validate", help="validate the P7 repair plan and committed inputs"
    )
    validate_repair.add_argument("plan", type=Path)
    build_repair = repair_action.add_parser(
        "build", help="execute and stage a fresh P7 qualification bundle"
    )
    build_repair.add_argument("plan", type=Path)
    build_repair.add_argument(
        "--p6-bundle",
        type=Path,
        default=Path(".ci/math-val01-p6"),
        help="verified P6 bundle (default: .ci/math-val01-p6)",
    )
    build_repair.add_argument(
        "--output",
        type=Path,
        default=Path(".ci/math-val01-p7"),
        help="P7 bundle (default: .ci/math-val01-p7)",
    )
    build_repair.add_argument(
        "--clean", action="store_true", help="remove only P7-owned files first"
    )
    verify_repair = repair_action.add_parser(
        "verify", help="independently verify a P7 qualification bundle"
    )
    verify_repair.add_argument("bundle", type=Path)
    verify_repair.add_argument(
        "--plan",
        type=Path,
        default=Path("experiments/repairs/pythagorean-negative-control/qualification-plan.json"),
        help="committed P7 repair plan",
    )
    verify_repair.add_argument(
        "--p6-bundle",
        type=Path,
        default=Path(".ci/math-val01-p6"),
        help="verified P6 bundle input",
    )
    p8 = command.add_parser(
        "p8",
        help="validate, acquire, qualify, assemble, or verify P8 external formalization",
    )
    p8_action = p8.add_subparsers(dest="action", required=True)
    validate_p8 = p8_action.add_parser(
        "validate", help="validate the P8 plan, pins, snapshots, and protected hashes"
    )
    validate_p8.add_argument("plan", type=Path)
    acquire_p8 = p8_action.add_parser(
        "acquire", help="acquire and verify the pinned external source cache"
    )
    acquire_p8.add_argument("plan", type=Path)
    acquire_p8.add_argument(
        "--output",
        type=Path,
        default=Path(".ci/math-val01-p8/acquisition"),
        help="acquisition directory",
    )
    acquire_p8.add_argument(
        "--source-cache",
        type=Path,
        default=None,
        help="offline cache root containing <source_id> checkouts",
    )
    acquire_p8.add_argument("--clean", action="store_true")
    qualify_p8_parser = p8_action.add_parser(
        "qualify", help="execute the pinned Lean solution and comparator"
    )
    qualify_p8_parser.add_argument("plan", type=Path)
    qualify_p8_parser.add_argument(
        "--sources",
        type=Path,
        default=Path(".ci/math-val01-p8/acquisition"),
    )
    qualify_p8_parser.add_argument(
        "--output",
        type=Path,
        default=Path(".ci/math-val01-p8/execution"),
    )
    qualify_p8_parser.add_argument(
        "--lean-root", type=Path, required=True, help="pinned external repository root"
    )
    qualify_p8_parser.add_argument("--comparator", type=Path, required=True)
    qualify_p8_parser.add_argument("--lean4export", type=Path, required=True)
    qualify_p8_parser.add_argument("--landrun", type=Path, required=True)
    qualify_p8_parser.add_argument("--lake", type=Path, default=None)
    qualify_p8_parser.add_argument("--lean", type=Path, default=None)
    qualify_p8_parser.add_argument("--clean", action="store_true")
    dossier_p8 = p8_action.add_parser(
        "dossier", help="reconcile evidence and assemble the P8 bundle"
    )
    dossier_p8.add_argument("plan", type=Path)
    dossier_p8.add_argument(
        "--sources",
        type=Path,
        default=Path(".ci/math-val01-p8/acquisition"),
    )
    dossier_p8.add_argument(
        "--execution",
        type=Path,
        default=Path(".ci/math-val01-p8/execution"),
    )
    dossier_p8.add_argument(
        "--output",
        type=Path,
        default=Path(".ci/math-val01-p8/bundle"),
    )
    dossier_p8.add_argument("--clean", action="store_true")
    verify_p8_parser = p8_action.add_parser(
        "verify", help="independently verify and replay a P8 bundle"
    )
    verify_p8_parser.add_argument("bundle", type=Path)
    verify_p8_parser.add_argument(
        "--plan",
        type=Path,
        default=Path("experiments/external/oai-cannon/p8.plan.json"),
    )
    vector_p8 = p8_action.add_parser("vector", help="print the recorded P8 validation vector")
    vector_p8.add_argument("bundle", type=Path)
    graph_p8 = p8_action.add_parser(
        "graph", help="print the recorded P8 dependency and invalidation records"
    )
    graph_p8.add_argument("bundle", type=Path)
    p9 = command.add_parser(
        "p9",
        help="validate, build, or verify cross-kernel proof correspondence",
    )
    p9_action = p9.add_subparsers(dest="action", required=True)
    validate_p9 = p9_action.add_parser(
        "validate", help="validate the P9 claim, frozen corpus, sources, and protected hashes"
    )
    validate_p9.add_argument("plan", type=Path)
    build_p9 = p9_action.add_parser(
        "build", help="run the pinned kernels, compare declarations, and archive the bundle"
    )
    build_p9.add_argument("plan", type=Path)
    build_p9.add_argument(
        "--output",
        type=Path,
        default=Path(".ci/math-val01-p9"),
        help="P9 evidence bundle directory",
    )
    build_p9.add_argument("--lean", type=Path, default=None)
    build_p9.add_argument("--lake", type=Path, default=None)
    build_p9.add_argument("--rocq", type=Path, default=None)
    build_p9.add_argument(
        "--timeout-seconds", type=_bounded_build_timeout, default=1800
    )
    build_p9.add_argument("--clean", action="store_true")
    verify_p9 = p9_action.add_parser(
        "verify", help="independently verify and replay a P9 bundle"
    )
    verify_p9.add_argument("bundle", type=Path)
    verify_p9.add_argument(
        "--plan",
        type=Path,
        default=Path("experiments/cross-kernel/p9/p9.plan.json"),
    )
    verify_p9.add_argument(
        "--no-reexecute-notebook",
        action="store_true",
        help="verify recorded notebook identities without replaying Python",
    )
    verify_p9.add_argument(
        "--transcript",
        type=Path,
        default=None,
        help="optional path for the verification transcript JSON",
    )
    vector_p9 = p9_action.add_parser(
        "vector", help="print the recorded P9 validation vector"
    )
    vector_p9.add_argument("bundle", type=Path)
    p10a = command.add_parser(
        "p10a",
        help="validate, build, or verify P10-A checked translation certificates",
    )
    p10a_action = p10a.add_subparsers(dest="action", required=True)
    validate_p10a = p10a_action.add_parser(
        "validate", help="validate the P10-A spec, corpus, sources, and protected hashes"
    )
    validate_p10a.add_argument("plan", type=Path)
    build_p10a = p10a_action.add_parser(
        "build", help="run both kernels, reconstruct the certificate, and archive the bundle"
    )
    build_p10a.add_argument("plan", type=Path)
    build_p10a.add_argument(
        "--output", type=Path, default=Path(".ci/math-val01-p10a")
    )
    build_p10a.add_argument("--lean", type=Path, default=None)
    build_p10a.add_argument("--lake", type=Path, default=None)
    build_p10a.add_argument("--rocq", type=Path, default=None)
    build_p10a.add_argument("--timeout-seconds", type=_bounded_build_timeout, default=1800)
    build_p10a.add_argument("--clean", action="store_true")
    verify_p10a = p10a_action.add_parser(
        "verify", help="independently verify and replay a P10-A bundle"
    )
    verify_p10a.add_argument("bundle", type=Path)
    verify_p10a.add_argument(
        "--plan",
        type=Path,
        default=Path("experiments/cross-kernel/p10a/p10a.plan.json"),
    )
    verify_p10a.add_argument("--no-replay-notebook", action="store_true")
    verify_p10a.add_argument("--transcript", type=Path, default=None)
    vector_p10a = p10a_action.add_parser(
        "vector", help="print the recorded P10-A validation vector"
    )
    vector_p10a.add_argument("bundle", type=Path)
    p10b = command.add_parser(
        "p10b",
        help="validate, build, or verify P10-B checked translation certificates",
    )
    p10b_action = p10b.add_subparsers(dest="action", required=True)
    validate_p10b = p10b_action.add_parser(
        "validate", help="validate the P10-B spec, corpus, sources, and protected hashes"
    )
    validate_p10b.add_argument("plan", type=Path)
    build_p10b = p10b_action.add_parser(
        "build", help="run both kernels, reconstruct the certificate, and archive the bundle"
    )
    build_p10b.add_argument("plan", type=Path)
    build_p10b.add_argument(
        "--output", type=Path, default=Path(".ci/math-val01-p10b")
    )
    build_p10b.add_argument("--lean", type=Path, default=None)
    build_p10b.add_argument("--lake", type=Path, default=None)
    build_p10b.add_argument("--rocq", type=Path, default=None)
    build_p10b.add_argument("--timeout-seconds", type=_bounded_build_timeout, default=1800)
    build_p10b.add_argument("--clean", action="store_true")
    verify_p10b = p10b_action.add_parser(
        "verify", help="independently verify and replay a P10-B bundle"
    )
    verify_p10b.add_argument("bundle", type=Path)
    verify_p10b.add_argument(
        "--plan",
        type=Path,
        default=Path("experiments/cross-kernel/p10b/p10b.plan.json"),
    )
    verify_p10b.add_argument("--no-replay-notebook", action="store_true")
    verify_p10b.add_argument("--transcript", type=Path, default=None)
    vector_p10b = p10b_action.add_parser(
        "vector", help="print the recorded P10-B validation vector"
    )
    vector_p10b.add_argument("bundle", type=Path)
    add_finding_parser(command)
    add_proof_parser(command)
    return parser


def _p2_error(message: str) -> int:
    print(f"error: {message}", file=sys.stderr)
    return 1


def _validate_case(repo_root: Path, manifest_path: Path) -> int:
    manifest_file = manifest_path if manifest_path.is_absolute() else repo_root / manifest_path
    manifest = load_case_manifest(manifest_file)
    registry = build_default_registry()
    registry.freeze()
    compile_case_manifest(repo_root, manifest, registry)
    print(
        json.dumps(
            {
                **manifest.summary(),
                "content_hash": manifest.content_hash,
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


def _run_case(repo_root: Path, manifest_path: Path, output: Path, clean: bool) -> int:
    result = run_case(
        repo_root,
        manifest_path,
        output,
        clean=clean,
    )
    assert result.output_dir is not None
    print(
        json.dumps(
            {
                "manifest_id": result.manifest.manifest_id,
                "report": str(result.output_dir / "report.json"),
                "execution_map": str(result.output_dir / "execution-map.json"),
                "results": len(result.report.results),
                "capabilities": {item.system: item.available for item in result.capabilities},
                "assessments": {
                    item.claim_id: item.overall_status.value for item in result.report.assessments
                },
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


def _load_plan(repo_root: Path, plan_path: Path):
    path = plan_path if plan_path.is_absolute() else repo_root / plan_path
    return load_dossier_plan(path)


def _validate_dossier(repo_root: Path, plan_path: Path) -> int:
    plan = _load_plan(repo_root, plan_path)
    context = load_plan_context(repo_root, plan)
    print(
        json.dumps(
            {
                **plan.summary(),
                "plan_id": plan.plan_id,
                "content_hash": plan.content_hash,
                "compiled_cases": len(context.cases),
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


def _build_dossier(
    repo_root: Path, plan_path: Path, case_bundle: Path, output: Path, clean: bool
) -> int:
    plan = _load_plan(repo_root, plan_path)
    build = build_dossiers(repo_root, plan, case_bundle)
    index = write_dossier_bundle(
        build,
        repo_root,
        output,
        clean=clean,
    )
    print(
        json.dumps(
            {
                "plan_id": plan.plan_id,
                "index_id": index.index_id,
                "output": str(output if output.is_absolute() else repo_root / output),
                "conclusions": {
                    entry.case_id: entry.conclusion_status.value for entry in index.entries
                },
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


def _verify_dossier(repo_root: Path, bundle_path: Path) -> int:
    index = verify_dossier_bundle(repo_root, bundle_path)
    print(
        json.dumps(
            {
                "index_id": index.index_id,
                "conclusions": {
                    entry.case_id: entry.conclusion_status.value for entry in index.entries
                },
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


def _validate_notebook(repo_root: Path, plan_path: Path) -> int:
    plan = load_validated_plan(repo_root, plan_path)
    print(json.dumps(plan.summary(), indent=2, sort_keys=True))
    return 0


def _build_notebook(
    repo_root: Path,
    plan_path: Path,
    dossier_bundle: Path,
    output: Path,
    clean: bool,
) -> int:
    build = build_notebook(
        repo_root,
        plan_path,
        dossier_bundle,
        output,
        clean=clean,
    )
    print(
        json.dumps(
            {
                "plan_id": build.plan.plan_id,
                "projection_id": build.projection.projection_id,
                "index_id": build.index.index_id,
                "output": str(output if output.is_absolute() else repo_root / output),
                "conclusions": {
                    case.case_id: case.conclusion.status.value for case in build.projection.cases
                },
                "source_notebook_sha256": build.index.source_notebook_sha256,
                "executed_notebook_sha256": build.index.executed_notebook_sha256,
                "canonical_executed_sha256": (build.index.canonical_executed_sha256),
                "execution_record_id": build.index.execution_record_id,
                "kernel": build.index.kernel_name,
                "cells": build.index.cell_counts.model_dump(mode="json"),
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


def _verify_notebook(
    repo_root: Path,
    bundle_path: Path,
    dossier_bundle: Path,
    plan_path: Path,
) -> int:
    index = verify_notebook_bundle(
        repo_root,
        bundle_path,
        dossier_bundle=dossier_bundle,
        plan_path=plan_path,
        reexecute=True,
    )
    print(
        json.dumps(
            {
                "index_id": index.index_id,
                "projection_id": index.projection_id,
                "conclusions": {case.case_id: case.conclusion_status.value for case in index.cases},
                "source_notebook_sha256": index.source_notebook_sha256,
                "executed_notebook_sha256": index.executed_notebook_sha256,
                "canonical_executed_sha256": index.canonical_executed_sha256,
                "execution_record_id": index.execution_record_id,
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


def _validate_publication(repo_root: Path, plan_path: Path) -> int:
    loaded = load_publication(repo_root, plan_path)
    print(json.dumps(publication_summary(loaded), indent=2, sort_keys=True))
    return 0


def _build_publication(
    repo_root: Path, plan_path: Path, output: Path, clean: bool
) -> int:
    result = build_publication(repo_root, plan_path, output, clean=clean)
    print(
        json.dumps(
            {
                **publication_summary(result.loaded),
                "output": str(result.output),
                "manifest_id": result.manifest.manifest_id,
                "manifest": str(result.output / "publication-manifest.json"),
                "files": [
                    {"path": item.path, "sha256": item.sha256, "role": item.role}
                    for item in result.manifest.files
                ],
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


def _verify_publication(
    repo_root: Path, bundle_path: Path, plan_path: Path
) -> int:
    manifest = verify_publication(repo_root, bundle_path, plan_path)
    print(
        json.dumps(
            {
                "manifest_id": manifest.manifest_id,
                "publication_id": manifest.publication_id,
                "plan_id": manifest.plan_id,
                "model_id": manifest.model_id,
                "claim_id": manifest.source.claim_id,
                "claim_version": manifest.source.claim_version,
                "claim_fingerprint": manifest.source.claim_fingerprint,
                "p3_index_id": manifest.source.p3_index_id,
                "p4_index_id": manifest.source.p4_index_id,
                "projection_id": manifest.source.projection_id,
                "freshness": manifest.freshness.status,
                "mathematical_execution": manifest.mathematical_execution,
                "notebook_execution": manifest.notebook_execution,
                "files": [item.path for item in manifest.files],
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


def _package_publication_release(
    repo_root: Path,
    plan_path: Path,
    publication: Path,
    output: Path,
    manifest_path: Path,
    source_commit: str,
    reproduction_method: str,
    fresh_mathematical_execution: bool,
    ci_run_id: str | None,
    engineering_status: str,
    mathematical_approval: str,
    publication_authorization: str,
    toolchains: tuple[str, ...],
    notes: tuple[str, ...],
) -> int:
    manifest = build_release_candidate(
        repo_root,
        plan_path,
        publication,
        output,
        manifest_path,
        source_commit=source_commit,
        reproduction_method=reproduction_method,
        fresh_mathematical_execution=fresh_mathematical_execution,
        ci_run_id=ci_run_id,
        engineering_qualification=engineering_status,
        mathematical_approval=mathematical_approval,
        publication_authorization=publication_authorization,
        toolchains=toolchains,
        notes=notes,
    )
    print(
        json.dumps(
            {
                "release_id": manifest.release_id,
                "package": str(output),
                "manifest": str(manifest_path),
                "reproduction_method": manifest.reproduction_method,
                "fresh_mathematical_execution": (
                    manifest.fresh_mathematical_execution
                ),
                "engineering_qualification": manifest.engineering_qualification,
                "mathematical_approval": manifest.mathematical_approval,
                "publication_authorization": (
                    manifest.publication_authorization
                ),
                "files": [
                    {"path": item.path, "sha256": item.sha256}
                    for item in manifest.files
                ],
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


def _verify_publication_release(
    repo_root: Path,
    bundle: Path,
    manifest_path: Path,
    plan_path: Path,
    policy_path: Path,
) -> int:
    manifest = verify_release_candidate(
        repo_root,
        bundle,
        manifest_path,
        plan_path,
        policy_path=policy_path,
    )
    print(
        json.dumps(
            {
                "release_id": manifest.release_id,
                "publication_manifest_id": manifest.publication_manifest_id,
                "source_commit": manifest.source_commit,
                "reproduction_method": manifest.reproduction_method,
                "fresh_mathematical_execution": (
                    manifest.fresh_mathematical_execution
                ),
                "engineering_qualification": manifest.engineering_qualification,
                "mathematical_approval": manifest.mathematical_approval,
                "publication_authorization": manifest.publication_authorization,
                "files": [item.path for item in manifest.files],
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


def _identity_output(repo_root: Path, path: Path) -> Path:
    root = repo_root.resolve()
    target = path if path.is_absolute() else root / path
    target = target.resolve()
    if target == root or root not in target.parents:
        raise EvidenceIdentityError("identity output must be inside the repository")
    target.parent.mkdir(parents=True, exist_ok=True)
    return target


def _build_identity(
    repo_root: Path,
    p2: Path,
    p3: Path,
    p4: Path,
    notebook_plan: Path,
    output: Path,
) -> int:
    bundle = build_evidence_identity(
        repo_root,
        p2,
        p3,
        p4,
        notebook_plan_path=notebook_plan,
    )
    target = _identity_output(repo_root, output)
    target.write_bytes(evidence_identity_bytes(bundle))
    print(
        json.dumps(
            {
                "identity_id": bundle.identity_id,
                "publication_contract_id": bundle.publication_contract_id,
                "execution_id": bundle.execution.execution_id,
                "cases": [
                    {
                        "case_id": item.case_id,
                        "contract_id": item.contract.contract_id,
                        "result_id": item.result.result_id,
                    }
                    for item in bundle.cases
                ],
                "output": str(target),
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


def _verify_identity(
    repo_root: Path,
    bundle_path: Path,
    p2: Path,
    p3: Path,
    p4: Path,
    notebook_plan: Path,
) -> int:
    bundle = verify_evidence_identity(
        repo_root,
        bundle_path,
        p2,
        p3,
        p4,
        notebook_plan_path=notebook_plan,
    )
    print(
        json.dumps(
            {
                "verified": True,
                "identity_id": bundle.identity_id,
                "publication_contract_id": bundle.publication_contract_id,
                "execution_id": bundle.execution.execution_id,
                "cases": [item.case_id for item in bundle.cases],
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


def _compare_identity(
    repo_root: Path,
    accepted_path: Path,
    fresh_path: Path,
    output: Path,
    require_distinct_execution: bool,
) -> int:
    accepted = load_evidence_identity(
        accepted_path if accepted_path.is_absolute() else repo_root / accepted_path
    )
    fresh = load_evidence_identity(
        fresh_path if fresh_path.is_absolute() else repo_root / fresh_path
    )
    report = compare_evidence_identities(accepted, fresh)
    target = _identity_output(repo_root, output)
    target.write_text(
        json.dumps(report.model_dump(mode="json"), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(report.model_dump(mode="json"), indent=2, sort_keys=True))
    if not report.reconciled:
        return 1
    if require_distinct_execution and not report.execution_distinct:
        return 1
    return 0


def _validate_external(repo_root: Path, plan_path: Path) -> int:
    pilot = load_validated_external_pilot(repo_root, plan_path)
    print(
        json.dumps(
            {
                "plan_id": pilot.plan.plan_id,
                "pilot_id": pilot.plan.pilot_id,
                "source_manifest_id": pilot.source.source_manifest_id,
                "span_id": pilot.span.external_span_id,
                "claim_id": pilot.claim.claim_id,
                "claim_fingerprint": pilot.claim.fingerprint,
                "dossier_id": pilot.dossier.dossier_id,
                "mathematical_conclusion": pilot.dossier.conclusion.status.value,
                "source_processing_status": pilot.source_processing_status.value,
                "parent_file_sha256": pilot.source.upstream.file_sha256,
                "page_capture_sha256": pilot.source.capture.page_capture_sha256,
                "transcription_sha256": (pilot.source.transcription.transcription_sha256),
                "integrity": pilot.integrity.model_dump(mode="json"),
                "revision_status": pilot.revision_ledger.current_status,
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


def _build_external(repo_root: Path, plan_path: Path, output: Path, clean: bool) -> int:
    build = build_external_bundle(repo_root, plan_path, output, clean=clean)
    print(
        json.dumps(
            {
                "plan_id": build.pilot.plan.plan_id,
                "index_id": build.index.index_id,
                "dossier_id": build.pilot.dossier.dossier_id,
                "mathematical_conclusion": build.pilot.dossier.conclusion.status.value,
                "source_processing_status": build.pilot.source_processing_status.value,
                "parent_file_sha256": build.pilot.source.upstream.file_sha256,
                "page_capture_sha256": (build.pilot.source.capture.page_capture_sha256),
                "transcription_sha256": (build.pilot.source.transcription.transcription_sha256),
                "integrity": build.pilot.integrity.model_dump(mode="json"),
                "bundle_integrity": build.index.bundle_integrity,
                "notebook_data_sha256": build.index.notebook_data_sha256,
                "source_notebook_sha256": build.index.source_notebook_sha256,
                "executed_notebook_sha256": build.index.executed_notebook_sha256,
                "canonical_executed_sha256": build.index.canonical_executed_sha256,
                "execution_record_id": build.index.execution_record_id,
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


def _verify_external(repo_root: Path, bundle: Path, plan_path: Path) -> int:
    index = verify_external_bundle(repo_root, bundle, plan_path=plan_path, reexecute=True)
    print(
        json.dumps(
            {
                "index_id": index.index_id,
                "plan_id": index.plan_id,
                "dossier_id": index.dossier_id,
                "mathematical_conclusion": index.mathematical_conclusion.value,
                "source_processing_status": index.source_processing_status.value,
                "parent_file_sha256": index.parent_file_sha256,
                "page_capture_sha256": index.page_capture_sha256,
                "transcription_sha256": index.transcription_sha256,
                "integrity": index.integrity.model_dump(mode="json"),
                "bundle_integrity": index.bundle_integrity,
                "canonical_executed_sha256": index.canonical_executed_sha256,
                "execution_record_id": index.execution_record_id,
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


def _validate_reconstruction(repo_root: Path, plan_path: Path) -> int:
    plan = validate_reconstruction_plan(repo_root, plan_path)
    print(
        json.dumps(
            {
                "plan_id": plan.plan_id,
                "content_hash": plan.content_hash,
                "investigation_id": plan.investigation_id,
                "pilot_id": plan.pilot_id,
                "source_reference": plan.expected_source_reference_id,
                "reconstruction": plan.expected_reconstruction_id,
                "modern_claim": plan.expected_modern_claim_id,
                "false_claim": plan.expected_false_claim_id,
                "required_formal_systems": list(plan.required_formal_systems),
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


def _build_reconstruction(repo_root: Path, plan_path: Path, output: Path, clean: bool) -> int:
    build = build_reconstruction_bundle(
        repo_root,
        plan_path,
        output,
        clean=clean,
    )
    print(
        json.dumps(
            {
                "plan_id": build.plan.plan_id,
                "index_id": build.index.index_id,
                "output": str(output if output.is_absolute() else repo_root / output),
                "historical_conclusion": build.index.historical_conclusion.value,
                "modern_conclusion": build.index.modern_conclusion.value,
                "false_conclusion": build.index.false_conclusion.value,
                "kernel_statement_audit": build.index.kernel_statement_audit_status,
                "lean_axioms": list(build.index.lean_axioms),
                "rocq_axioms": list(build.index.rocq_axioms),
                "notebook_data_sha256": build.index.notebook_data_sha256,
                "canonical_executed_sha256": (build.index.canonical_executed_sha256),
                "execution_counts": build.index.execution_counts.model_dump(mode="json"),
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


def _verify_reconstruction(repo_root: Path, bundle: Path, plan_path: Path) -> int:
    index = verify_reconstruction_bundle(
        repo_root,
        bundle,
        plan_path=plan_path,
        reexecute=True,
    )
    print(
        json.dumps(
            {
                "index_id": index.index_id,
                "plan_id": index.plan_id,
                "historical_conclusion": index.historical_conclusion.value,
                "modern_conclusion": index.modern_conclusion.value,
                "false_conclusion": index.false_conclusion.value,
                "kernel_statement_audit": index.kernel_statement_audit_status,
                "canonical_executed_sha256": index.canonical_executed_sha256,
                "execution_record_id": index.execution_record_id,
                "execution_counts": index.execution_counts.model_dump(mode="json"),
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


def _validate_repair(repo_root: Path, plan_path: Path) -> int:
    plan = validate_repair_plan(repo_root, plan_path)
    print(
        json.dumps(
            {
                "plan_id": plan.plan_id,
                "content_hash": plan.content_hash,
                "investigation_id": plan.investigation_id,
                "target_reference": plan.expected_target_reference_id,
                "proposals": [item.expected_proposal_id for item in plan.proposal_bindings],
                "candidates": list(plan.required_candidate_keys),
                "p6_index_id": plan.p6.p6_index_id,
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


def _build_repair(
    repo_root: Path,
    plan_path: Path,
    p6_bundle: Path,
    output: Path,
    clean: bool,
) -> int:
    build = build_repair_bundle(repo_root, plan_path, p6_bundle, output, clean=clean)
    print(
        json.dumps(
            {
                "plan_id": build.plan.plan_id,
                "index_id": build.index.index_id,
                "output": str(output if output.is_absolute() else repo_root / output),
                "target_reference": build.target.target_reference_id,
                "evaluations": {
                    item.candidate_key: item.repair_eligibility for item in build.evaluations
                },
                "decision": build.decision.status,
                "selected": build.decision.selected_proposal_id,
                "counts": build.index.execution_counts.model_dump(mode="json"),
                "canonical_executed_sha256": build.index.canonical_executed_sha256,
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


def _verify_repair(
    repo_root: Path,
    bundle: Path,
    plan_path: Path,
    p6_bundle: Path,
) -> int:
    index = verify_repair_bundle(
        repo_root,
        bundle,
        plan_path=plan_path,
        p6_bundle=p6_bundle,
        reexecute=True,
    )
    evaluations = {}
    for path in sorted((repo_root / bundle / "repair-evaluations").glob("*.json")):
        payload = json.loads(path.read_text(encoding="utf-8"))
        evaluations[payload["candidate_key"]] = payload["repair_eligibility"]
    print(
        json.dumps(
            {
                "index_id": index.index_id,
                "plan_id": index.plan_id,
                "target_reference": index.target_reference_id,
                "evaluations": evaluations,
                "decision": index.decision_status,
                "counts": index.execution_counts.model_dump(mode="json"),
                "canonical_executed_sha256": index.canonical_executed_sha256,
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


def _validate_p8(repo_root: Path, plan_path: Path) -> int:
    plan = validate_p8_plan(repo_root, plan_path)
    print(
        json.dumps(
            {
                "plan_id": plan.plan_id,
                "content_hash": plan.content_hash,
                "investigation_id": plan.investigation_id,
                "repositories": [
                    {
                        "source_id": item.source_id,
                        "commit": item.commit,
                        "tree": item.tree,
                        "files": len(item.files),
                    }
                    for item in plan.repositories
                ],
                "challenge": plan.challenge.challenge_theorem,
                "solution": plan.challenge.solution_theorem,
                "permitted_axioms": list(plan.challenge.permitted_axioms),
                "snapshots": [item.snapshot_id for item in plan.snapshots],
                "protected_paths": len(plan.protected_paths),
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


def _acquire_p8(
    repo_root: Path,
    plan_path: Path,
    output: Path,
    source_cache: Path | None,
    clean: bool,
) -> int:
    manifest = acquire_p8_sources(
        repo_root,
        plan_path,
        output,
        source_cache=source_cache,
        clean=clean,
    )
    print(
        json.dumps(
            {
                "acquisition_id": manifest.acquisition_id,
                "network_used": manifest.network_used,
                "repositories": [
                    {
                        "source_id": item.source_id,
                        "commit": item.commit,
                        "tree": item.tree,
                        "files": len(item.files),
                    }
                    for item in manifest.repositories
                ],
                "snapshots": [item.snapshot_id for item in manifest.discussions],
                "rights_id": manifest.rights.rights_id,
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


def _qualify_p8(args, repo_root: Path) -> int:
    execution = qualify_p8(
        repo_root,
        args.plan,
        args.sources,
        args.output,
        lean_root=args.lean_root,
        comparator=args.comparator,
        lean4export=args.lean4export,
        landrun=args.landrun,
        lake=args.lake,
        lean=args.lean,
        clean=args.clean,
    )
    print(
        json.dumps(
            {
                "execution_id": execution.execution_id,
                "challenge_audit_id": execution.challenge_audit.audit_id,
                "solution_result_id": execution.solution.result_id,
                "solution_kernel": execution.solution.kernel_status.value,
                "dependency_audit": execution.solution.dependency_status.value,
                "axioms": list(execution.solution.axiom_dependencies),
                "comparator_result_id": execution.comparator.comparator_id,
                "comparator": execution.comparator.standing.value,
                "placeholders": len(execution.challenge_audit.placeholder_spans),
                "static_scanned_files": execution.static_scan.scanned_count,
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


def _dossier_p8(args, repo_root: Path) -> int:
    build = build_p8_bundle(
        repo_root,
        args.plan,
        args.sources,
        args.execution,
        args.output,
        clean=args.clean,
    )
    print(
        json.dumps(
            {
                "index_id": build.index.index_id,
                "scope_id": build.scope.scope_id,
                "vector_id": build.vector.vector_id,
                "dossier_id": build.dossier.dossier_id,
                "vector": build.index.validation_summary,
                "canonical_executed_sha256": build.index.canonical_executed_sha256,
                "source_notebook_sha256": build.index.source_notebook_sha256,
                "executed_notebook_sha256": build.index.executed_notebook_sha256,
                "execution_counts": build.index.execution_counts.model_dump(mode="json"),
                "owner_entries": len(build.index.assessment_ids)
                + len(build.index.reconciliation_ids),
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


def _verify_p8(args, repo_root: Path) -> int:
    index = verify_p8_bundle(
        repo_root,
        args.bundle,
        plan_path=args.plan,
        reexecute_notebook=True,
    )
    print(
        json.dumps(
            {
                "index_id": index.index_id,
                "vector": index.validation_summary,
                "canonical_executed_sha256": index.canonical_executed_sha256,
                "source_notebook_sha256": index.source_notebook_sha256,
                "executed_notebook_sha256": index.executed_notebook_sha256,
                "execution_counts": index.execution_counts.model_dump(mode="json"),
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


def _p8_vector(repo_root: Path, bundle: Path) -> int:
    path = bundle if bundle.is_absolute() else repo_root / bundle
    vector = json.loads((path / "dossier" / "validation-vector.json").read_text(encoding="utf-8"))
    print(json.dumps(vector, indent=2, sort_keys=True))
    return 0


def _p8_graph(repo_root: Path, bundle: Path) -> int:
    path = bundle if bundle.is_absolute() else repo_root / bundle
    payload = {
        "dependency-graph": json.loads(
            (path / "dependency-graph.json").read_text(encoding="utf-8")
        ),
        "invalidation": json.loads(
            (path / "invalidation-projection.json").read_text(encoding="utf-8")
        ),
        "scenarios": json.loads((path / "invalidation-scenarios.json").read_text(encoding="utf-8")),
    }
    print(json.dumps(payload, indent=2, sort_keys=True))
    return 0


def _p9_executable(value: Path | None, name: str) -> Path:
    if value is not None:
        return value
    resolved = shutil.which(name)
    if resolved is None:
        raise P9Error(f"{name} executable was not found on PATH")
    return Path(resolved)


def _bounded_build_timeout(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("timeout must be an integer") from exc
    if parsed <= 0 or parsed > 7200:
        raise argparse.ArgumentTypeError(
            "timeout must be between 1 and 7200 seconds"
        )
    return parsed


def _validate_p9(repo_root: Path, plan_path: Path) -> int:
    plan, claim, corpus = validate_p9_plan(repo_root, plan_path)
    print(
        json.dumps(
            {
                "ok": True,
                "plan_id": plan.plan_id,
                "claim_spec_id": claim.claim_spec_id,
                "corpus_id": corpus.corpus_id,
                "cases": len(corpus.cases),
                "negative_cases": sum(
                    1 for item in corpus.cases if item.kind.value == "negative"
                ),
                "positive_cases": sum(
                    1 for item in corpus.cases if item.kind.value == "positive"
                ),
                "coverage_cases": sum(
                    1 for item in corpus.cases if item.kind.value == "coverage"
                ),
                "declarations": len(plan.declarations),
                "protected_artifacts": len(plan.protected_artifacts),
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


def _build_p9(args, repo_root: Path) -> int:
    if args.timeout_seconds <= 0 or args.timeout_seconds > 7200:
        raise P9Error("timeout must be between 1 and 7200 seconds")
    result = build_p9_bundle(
        repo_root=repo_root,
        plan_path=args.plan,
        output=args.output,
        lean_executable=_p9_executable(args.lean, "lean"),
        lake_executable=_p9_executable(args.lake, "lake"),
        rocq_executable=_p9_executable(args.rocq, "rocq"),
        clean=args.clean,
        timeout_seconds=args.timeout_seconds,
    )
    print(
        json.dumps(
            {
                "ok": True,
                "plan_id": result.plan.plan_id,
                "claim_spec_id": result.claim.claim_spec_id,
                "corpus_id": result.corpus.corpus_id,
                "index_id": result.index.index_id,
                "vector_id": result.index.vector_id,
                "canonical_executed_sha256": result.index.canonical_executed_sha256,
                "primary_classification": next(
                    item.classification.value
                    for item in result.comparison_bundle.case_results
                    if item.kind.value == "positive"
                ),
                "negative_controls": result.comparison_bundle.negative_controls.status,
                "negative_detected": len(
                    result.comparison_bundle.negative_controls.detected_case_ids
                ),
                "negative_total": len(
                    result.comparison_bundle.negative_controls.negative_case_ids
                ),
                "output": str(args.output),
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


def _verify_p9(args, repo_root: Path) -> int:
    transcript = verify_p9_bundle(
        repo_root=repo_root,
        bundle=args.bundle,
        plan_path=args.plan,
        reexecute_notebook=not args.no_reexecute_notebook,
        transcript_path=args.transcript,
    )
    print(json.dumps(transcript, indent=2, sort_keys=True))
    return 0


def _p9_vector(repo_root: Path, bundle: Path) -> int:
    path = bundle if bundle.is_absolute() else repo_root / bundle
    vector = P9ValidationVector.model_validate_json(
        (path / "comparison" / "validation-vector.json").read_text(encoding="utf-8")
    )
    print(json.dumps(vector.model_dump(mode="json"), indent=2, sort_keys=True))
    return 0


def _validate_p10a(repo_root: Path, plan_path: Path) -> int:
    plan, spec, corpus = validate_p10a_plan(repo_root, plan_path)
    print(
        json.dumps(
            {
                "ok": True,
                "plan_id": plan.plan_id,
                "spec_id": spec.spec_id,
                "corpus_id": corpus.corpus_id,
                "controls": len(corpus.controls),
                "protected_artifacts": len(plan.protected_artifacts),
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


def _build_p10a(args, repo_root: Path) -> int:
    result = build_p10a_bundle(
        repo_root=repo_root,
        plan_path=args.plan,
        output=args.output,
        lean=_p9_executable(args.lean, "lean"),
        lake=_p9_executable(args.lake, "lake"),
        rocq=_p9_executable(args.rocq, "rocq"),
        clean=args.clean,
        timeout=args.timeout_seconds,
    )
    print(
        json.dumps(
            {
                "ok": True,
                "index_id": result.index.index_id,
                "certificate_id": result.certificate.certificate_id,
                "classification": result.certificate.classification.value,
                "vector_id": result.vector.vector_id,
                "canonical_executed_sha256": result.index.canonical_executed_sha256,
                "owner_files": result.index.owner_files,
                "controls_detected": sum(1 for item in result.controls if item.detected),
                "controls_total": len(result.controls),
                "hosted_qualification": "not_run_billing_pause",
                "output": str(args.output),
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


def _verify_p10a(args, repo_root: Path) -> int:
    transcript = verify_p10a_bundle(
        repo_root=repo_root,
        bundle=args.bundle,
        plan_path=args.plan,
        replay_notebook=not args.no_replay_notebook,
    )
    if args.transcript is not None:
        target = _p9_executable(args.transcript, "transcript") if False else args.transcript
        target = target if target.is_absolute() else repo_root / target
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(
            (json.dumps(transcript, indent=2, sort_keys=True) + "\n").encode("utf-8")
        )
    print(json.dumps(transcript, indent=2, sort_keys=True))
    return 0


def _p10a_vector(repo_root: Path, bundle: Path) -> int:
    path = bundle if bundle.is_absolute() else repo_root / bundle
    vector = P10AValidationVector.model_validate_json(
        (path / "execution" / "validation-vector.json").read_text(encoding="utf-8")
    )
    print(json.dumps(vector.model_dump(mode="json"), indent=2, sort_keys=True))
    return 0


def _validate_p10b(repo_root: Path, plan_path: Path) -> int:
    plan, spec, corpus = validate_p10b_plan(repo_root, plan_path)
    print(
        json.dumps(
            {
                "ok": True,
                "plan_id": plan.plan_id,
                "spec_id": spec.spec_id,
                "corpus_id": corpus.corpus_id,
                "controls": len(corpus.controls),
                "protected_artifacts": len(plan.protected_artifacts),
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


def _build_p10b(args, repo_root: Path) -> int:
    result = build_p10b_bundle(
        repo_root=repo_root,
        plan_path=args.plan,
        output=args.output,
        lean=_p9_executable(args.lean, "lean"),
        lake=_p9_executable(args.lake, "lake"),
        rocq=_p9_executable(args.rocq, "rocq"),
        clean=args.clean,
        timeout=args.timeout_seconds,
    )
    print(
        json.dumps(
            {
                "ok": True,
                "index_id": result.index.index_id,
                "certificate_id": result.certificate.certificate_id,
                "classification": str(result.vector.cross_kernel_classification),
                "vector_id": result.vector.vector_id,
                "canonical_executed_sha256": result.index.canonical_executed_sha256,
                "owner_files": result.index.owner_files,
                "controls_detected": sum(1 for item in result.controls if item.detected),
                "controls_total": len(result.controls),
                "hosted_qualification": "not_run_billing_pause",
                "output": str(args.output),
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


def _verify_p10b(args, repo_root: Path) -> int:
    transcript = verify_p10b_bundle(
        repo_root=repo_root,
        bundle=args.bundle,
        plan_path=args.plan,
        replay_notebook=not args.no_replay_notebook,
    )
    if args.transcript is not None:
        target = args.transcript
        target = target if target.is_absolute() else repo_root / target
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(
            (json.dumps(transcript, indent=2, sort_keys=True) + "\n").encode("utf-8")
        )
    print(json.dumps(transcript, indent=2, sort_keys=True))
    return 0


def _p10b_vector(repo_root: Path, bundle: Path) -> int:
    path = bundle if bundle.is_absolute() else repo_root / bundle
    vector = P10BValidationVector.model_validate_json(
        (path / "execution" / "validation-vector.json").read_text(encoding="utf-8")
    )
    print(json.dumps(vector.model_dump(mode="json"), indent=2, sort_keys=True))
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    repo_root = args.repo_root.resolve()
    if args.command == "math01" and args.action == "validate":
        print(claims_as_json(repo_root))
        return 0
    if args.command == "math01" and args.action == "run":
        output = args.output
        if not output.is_absolute():
            output = repo_root / output
        report = run_math01(
            repo_root,
            output,
            clean_output=args.clean,
            external_timeout_seconds=args.external_timeout,
        )
        print(
            json.dumps(
                {
                    "investigation_id": report.investigation_id,
                    "report": str(output / "report.json"),
                    "assessments": {
                        item.claim_id: item.overall_status.value for item in report.assessments
                    },
                },
                indent=2,
                sort_keys=True,
            )
        )
        return 0
    if args.command == "adapters" and args.action == "list":
        print(
            json.dumps(
                build_default_registry().list_summary(),
                indent=2,
                sort_keys=True,
            )
        )
        return 0
    if args.command == "case" and args.action == "validate":
        try:
            return _validate_case(repo_root, args.manifest)
        except (
            AdapterError,
            CaseManifestError,
            CaseRunError,
            CaseOutputError,
            ValueError,
        ) as exc:
            return _p2_error(str(exc))
    if args.command == "case" and args.action == "run":
        try:
            return _run_case(repo_root, args.manifest, args.output, args.clean)
        except (
            AdapterError,
            CaseManifestError,
            CaseRunError,
            CaseOutputError,
            ValueError,
        ) as exc:
            return _p2_error(str(exc))
    if args.command == "dossier" and args.action == "validate":
        try:
            return _validate_dossier(repo_root, args.plan)
        except (DossierPlanError, DossierOutputError, ValueError) as exc:
            return _p2_error(str(exc))
    if args.command == "dossier" and args.action == "build":
        try:
            return _build_dossier(repo_root, args.plan, args.case_bundle, args.output, args.clean)
        except (DossierPlanError, DossierOutputError, ValueError) as exc:
            return _p2_error(str(exc))
    if args.command == "dossier" and args.action == "verify":
        try:
            return _verify_dossier(repo_root, args.bundle)
        except (DossierOutputError, ValueError) as exc:
            return _p2_error(str(exc))
    if args.command == "notebook" and args.action == "validate":
        try:
            return _validate_notebook(repo_root, args.plan)
        except (
            NotebookPlanError,
            NotebookPipelineError,
            NotebookOutputError,
            ValueError,
        ) as exc:
            return _p2_error(str(exc))
    if args.command == "notebook" and args.action == "build":
        try:
            return _build_notebook(
                repo_root,
                args.plan,
                args.dossier_bundle,
                args.output,
                args.clean,
            )
        except (
            NotebookPlanError,
            NotebookPipelineError,
            NotebookProjectionError,
            NotebookRenderError,
            NotebookExecutionError,
            NotebookDependencyError,
            NotebookOutputError,
            ValueError,
        ) as exc:
            return _p2_error(str(exc))
    if args.command == "notebook" and args.action == "verify":
        try:
            return _verify_notebook(repo_root, args.bundle, args.dossier_bundle, args.plan)
        except (
            NotebookPipelineError,
            NotebookProjectionError,
            NotebookRenderError,
            NotebookExecutionError,
            NotebookDependencyError,
            NotebookOutputError,
            ValueError,
        ) as exc:
            return _p2_error(str(exc))
    if args.command == "publication" and args.action == "validate":
        try:
            return _validate_publication(repo_root, args.plan)
        except (PublicationError, ValueError) as exc:
            return _p2_error(str(exc))
    if args.command == "publication" and args.action == "build":
        try:
            return _build_publication(
                repo_root, args.plan, args.output, args.clean
            )
        except (PublicationError, ValueError) as exc:
            return _p2_error(str(exc))
    if args.command == "publication" and args.action == "verify":
        try:
            return _verify_publication(repo_root, args.bundle, args.plan)
        except (PublicationError, ValueError) as exc:
            return _p2_error(str(exc))
    if args.command == "publication" and args.action == "package-release":
        try:
            return _package_publication_release(
                repo_root,
                args.plan,
                args.publication,
                args.output,
                args.manifest,
                args.source_commit,
                args.reproduction_method,
                args.fresh_mathematical_execution,
                args.ci_run_id,
                args.engineering_status,
                args.mathematical_approval,
                args.publication_authorization,
                tuple(args.toolchain),
                tuple(args.note),
            )
        except (PublicationError, ReleaseError, ValueError) as exc:
            return _p2_error(str(exc))
    if args.command == "publication" and args.action == "verify-release":
        try:
            return _verify_publication_release(
                repo_root,
                args.bundle,
                args.manifest,
                args.plan,
                args.policy,
            )
        except (PublicationError, ReleaseError, ValueError) as exc:
            return _p2_error(str(exc))
    if args.command == "identity" and args.action == "build":
        try:
            return _build_identity(
                repo_root,
                args.p2,
                args.p3,
                args.p4,
                args.notebook_plan,
                args.output,
            )
        except (EvidenceIdentityError, ValueError) as exc:
            return _p2_error(str(exc))
    if args.command == "identity" and args.action == "verify":
        try:
            return _verify_identity(
                repo_root,
                args.bundle,
                args.p2,
                args.p3,
                args.p4,
                args.notebook_plan,
            )
        except (EvidenceIdentityError, ValueError) as exc:
            return _p2_error(str(exc))
    if args.command == "identity" and args.action == "compare":
        try:
            return _compare_identity(
                repo_root,
                args.accepted,
                args.fresh,
                args.output,
                args.require_distinct_execution,
            )
        except (EvidenceIdentityError, ValueError) as exc:
            return _p2_error(str(exc))
    if args.command == "external" and args.action == "validate":
        try:
            return _validate_external(repo_root, args.plan)
        except (
            ExternalQualificationError,
            ExternalNotebookError,
            ExternalOutputError,
            ValueError,
        ) as exc:
            return _p2_error(str(exc))
    if args.command == "external" and args.action == "build":
        try:
            return _build_external(repo_root, args.plan, args.output, args.clean)
        except (
            ExternalQualificationError,
            ExternalNotebookError,
            ExternalOutputError,
            ValueError,
        ) as exc:
            return _p2_error(str(exc))
    if args.command == "external" and args.action == "verify":
        try:
            return _verify_external(repo_root, args.bundle, args.plan)
        except (
            ExternalQualificationError,
            ExternalNotebookError,
            ExternalOutputError,
            ValueError,
        ) as exc:
            return _p2_error(str(exc))
    if args.command == "reconstruction" and args.action == "validate":
        try:
            return _validate_reconstruction(repo_root, args.plan)
        except (ReconstructionError, ReconstructionOutputError, ValueError) as exc:
            return _p2_error(str(exc))
    if args.command == "reconstruction" and args.action == "build":
        try:
            return _build_reconstruction(repo_root, args.plan, args.output, args.clean)
        except (ReconstructionError, ReconstructionOutputError, ValueError) as exc:
            return _p2_error(str(exc))
    if args.command == "reconstruction" and args.action == "verify":
        try:
            return _verify_reconstruction(repo_root, args.bundle, args.plan)
        except (ReconstructionError, ReconstructionOutputError, ValueError) as exc:
            return _p2_error(str(exc))
    if args.command == "repair" and args.action == "validate":
        try:
            return _validate_repair(repo_root, args.plan)
        except (RepairOutputError, ValueError) as exc:
            return _p2_error(str(exc))
    if args.command == "repair" and args.action == "build":
        try:
            return _build_repair(
                repo_root,
                args.plan,
                args.p6_bundle,
                args.output,
                args.clean,
            )
        except (RepairOutputError, ValueError) as exc:
            return _p2_error(str(exc))
    if args.command == "repair" and args.action == "verify":
        try:
            return _verify_repair(repo_root, args.bundle, args.plan, args.p6_bundle)
        except (RepairOutputError, ValueError) as exc:
            return _p2_error(str(exc))
    if args.command == "p8" and args.action == "validate":
        try:
            return _validate_p8(repo_root, args.plan)
        except (P8PipelineError, P8BundleError, ValueError) as exc:
            return _p2_error(str(exc))
    if args.command == "p8" and args.action == "acquire":
        try:
            return _acquire_p8(
                repo_root,
                args.plan,
                args.output,
                args.source_cache,
                args.clean,
            )
        except (P8PipelineError, P8BundleError, ValueError) as exc:
            return _p2_error(str(exc))
    if args.command == "p8" and args.action == "qualify":
        try:
            return _qualify_p8(args, repo_root)
        except (P8PipelineError, P8BundleError, ValueError) as exc:
            return _p2_error(str(exc))
    if args.command == "p8" and args.action == "dossier":
        try:
            return _dossier_p8(args, repo_root)
        except (P8PipelineError, P8BundleError, ValueError) as exc:
            return _p2_error(str(exc))
    if args.command == "p8" and args.action == "verify":
        try:
            return _verify_p8(args, repo_root)
        except (P8PipelineError, P8BundleError, ValueError) as exc:
            return _p2_error(str(exc))
    if args.command == "p8" and args.action == "vector":
        try:
            return _p8_vector(repo_root, args.bundle)
        except (P8PipelineError, P8BundleError, ValueError) as exc:
            return _p2_error(str(exc))
    if args.command == "p8" and args.action == "graph":
        try:
            return _p8_graph(repo_root, args.bundle)
        except (P8PipelineError, P8BundleError, ValueError) as exc:
            return _p2_error(str(exc))
    if args.command == "p9" and args.action == "validate":
        try:
            return _validate_p9(repo_root, args.plan)
        except (P9Error, ValueError) as exc:
            return _p2_error(str(exc))
    if args.command == "p9" and args.action == "build":
        try:
            return _build_p9(args, repo_root)
        except (P9Error, ValueError) as exc:
            return _p2_error(str(exc))
    if args.command == "p9" and args.action == "verify":
        try:
            return _verify_p9(args, repo_root)
        except (P9Error, ValueError) as exc:
            return _p2_error(str(exc))
    if args.command == "p9" and args.action == "vector":
        try:
            return _p9_vector(repo_root, args.bundle)
        except (P9Error, ValueError) as exc:
            return _p2_error(str(exc))
    if args.command == "p10a" and args.action == "validate":
        try:
            return _validate_p10a(repo_root, args.plan)
        except (P10AError, ValueError) as exc:
            return _p2_error(str(exc))
    if args.command == "p10a" and args.action == "build":
        try:
            return _build_p10a(args, repo_root)
        except (P10AError, ValueError) as exc:
            return _p2_error(str(exc))
    if args.command == "p10a" and args.action == "verify":
        try:
            return _verify_p10a(args, repo_root)
        except (P10AError, ValueError) as exc:
            return _p2_error(str(exc))
    if args.command == "p10a" and args.action == "vector":
        try:
            return _p10a_vector(repo_root, args.bundle)
        except (P10AError, ValueError) as exc:
            return _p2_error(str(exc))
    if args.command == "p10b" and args.action == "validate":
        try:
            return _validate_p10b(repo_root, args.plan)
        except (P10BError, ValueError) as exc:
            return _p2_error(str(exc))
    if args.command == "p10b" and args.action == "build":
        try:
            return _build_p10b(args, repo_root)
        except (P10BError, ValueError) as exc:
            return _p2_error(str(exc))
    if args.command == "p10b" and args.action == "verify":
        try:
            return _verify_p10b(args, repo_root)
        except (P10BError, ValueError) as exc:
            return _p2_error(str(exc))
    if args.command == "p10b" and args.action == "vector":
        try:
            return _p10b_vector(repo_root, args.bundle)
        except (P10BError, ValueError) as exc:
            return _p2_error(str(exc))
    if args.command == "proof":
        return run_proof_command(args, repo_root)
    if args.command == "finding":
        return run_finding_command(args, repo_root)
    raise AssertionError("unreachable command")
