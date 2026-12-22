"""Run one book investigation end to end and record what happened.

An investigation is a directory holding ``investigation.json`` (the claim
contract: propositions, their Lean and Rocq statements, the correspondence,
the checks and the failure controls) and ``approvals.json``. The runner

1. compiles each formal source and binds every registered declaration to the
   statement written in the contract (the 02F identity contract: a kernel
   binding ``Spec := @decl`` plus a type fingerprint and an axiom audit);
2. runs the independent computation;
3. runs every failure control and checks that it fails *for the intended
   reason* (a mutation must be rejected at the mutated line, a binding to a
   wrong statement must be refused, a wrong witness must be reported);
4. writes ``result.json``, the evidence-bound notebook and ``SHA256SUMS``.

The run never approves anything. Whether a result may be called formal
evidence depends on the pinned toolchain *and* on author approvals in
``approvals.json``, which only a person writes.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import secrets
import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from math_engine.formal_identity import (
    DeclarationExport,
    lean_declaration_export,
    lean_identity_footer,
    rocq_declaration_export,
)

RESULT_SCHEMA = "math-proof-result/1"
# What each independent computation actually is. Kept out of the claim
# contracts so that relabelling never changes a contract's hash.
COMPUTATION_LABELS = {
    "math_engine.proofs.fermat_compute": "Python + SymPy (exact integer arithmetic)",
    "math_engine.proofs.abel_f1_compute": "Python (high-precision numerical check)",
    "math_engine.proofs.simpson_compute": "Python (exact rational arithmetic)",
    "math_engine.proofs.gabriel_compute": (
        "Python + SymPy (symbolic integration) and mpmath (numerical check)"
    ),
    "math_engine.proofs.kempe_compute": "Python (graph search on the transcribed map)",
    "math_engine.proofs.haraux_compute": "Python (exact rational event ledger)",
    "math_engine.proofs.cube_compute": "Python (exact integer arithmetic)",
    "experiments/investigations/p04-wrong-theorem/demo.py": (
        "Python driving core Lean (both attachment gates on four cases)"
    ),
}
INVESTIGATION_SCHEMA = "math-proof-investigation/1"
REGISTRY = {
    "fermat": "experiments/investigations/n1-fermat",
    "abel-f1": "experiments/investigations/n2-abel-f1",
    "haraux": "experiments/investigations/p03-haraux",
    "wrong-theorem": "experiments/investigations/p04-wrong-theorem",
    "grasshopper": "experiments/investigations/n3-grasshopper",
    "kempe": "experiments/investigations/p06-kempe",
    "simpson": "experiments/investigations/p07-simpson",
    "gabriel": "experiments/investigations/p08-gabriel",
    # Tutorial, not one of the book's eight investigations (Part III, chapter 9).
    "cube-tutorial": "experiments/investigations/t1-cube-tutorial",
}
# Part I's chapter order, for listing.
ORDER = (
    "fermat",
    "abel-f1",
    "haraux",
    "wrong-theorem",
    "grasshopper",
    "kempe",
    "simpson",
    "gabriel",
)
# Worked examples for readers. Registered like the others so that the reader
# uses the real interface, but listed apart and marked in every record.
TUTORIALS = ("cube-tutorial",)
# Systems a run executes. "files" and "archive" are integrity checks on pinned
# bytes; they run whenever the contract lists them.
RUN_SYSTEMS = ("lean", "rocq", "python")
EVIDENCE_KINDS = ("kernel", "computation", "historical")
ERROR_WINDOW = 3
APPROVING_ROLES = frozenset({"user", "human"})

STATUS_TEXT = {
    "run_failed": "The run did not go as the contract expects. Nothing is established.",
    "partial_run": "Only some systems were run. Nothing is established by a partial run.",
    "checked_unpinned": (
        "Every check and control behaved as expected, but on tools other than the "
        "pinned math-env toolchain. This is a rehearsal, not evidence."
    ),
    "kernel_checked_correspondence_pending": (
        "Kernel-checked on the pinned toolchain. The correspondence between the "
        "claim and the formal statements awaits the author's approval, so no "
        "formal finding is attached yet."
    ),
    "kernel_checked_correspondence_approved": (
        "Kernel-checked on the pinned toolchain, with the correspondence approved "
        "by the author. Human mathematical review is recorded separately."
    ),
    "computed_correspondence_pending": (
        "Computed exactly on the pinned toolchain; no proof kernel is involved. The "
        "correspondence between the claim and what was computed (including the "
        "fidelity of any transcribed source) awaits the author's approval."
    ),
    "computed_correspondence_approved": (
        "Computed exactly on the pinned toolchain, with the correspondence approved by "
        "the author. No proof kernel is involved. Human review is recorded separately."
    ),
    "historical_verified_correspondence_pending": (
        "Historical evidence imported and verified: the recorded run's files match "
        "their pinned manifest byte for byte. No kernel was run in this execution; "
        "any fresh computation is reported separately. The correspondence awaits the "
        "author's approval."
    ),
    "historical_verified_correspondence_approved": (
        "Historical evidence imported and verified, with the correspondence approved "
        "by the author. No kernel was run in this execution."
    ),
}

ESTABLISHING_STATUSES = frozenset(
    f"{prefix}_correspondence_{state}"
    for prefix in ("kernel_checked", "computed", "historical_verified")
    for state in ("pending", "approved")
)
STATUS_PREFIX = {
    "kernel": "kernel_checked",
    "computation": "computed",
    "historical": "historical_verified",
}


class ProofError(Exception):
    """A problem with the investigation definition or the output directory."""


def now() -> str:
    return dt.datetime.now(dt.UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return sha256_bytes(text.encode("utf-8"))


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


# ------------------------------------------------------------------ tools


@dataclass
class Tools:
    """Commands for each system. Environment variables override them, which is
    how a rehearsal outside math-env substitutes its own tools (and why the
    result records the commands actually used)."""

    lean: list[str]
    lean_cwd: Path
    rocq: list[str]
    python: str = field(default_factory=lambda: sys.executable)
    timeout: int = 1800
    core_lean: str = field(default_factory=lambda: os.environ.get("MATH_PROOF_CORE_LEAN") or "lean")

    @classmethod
    def detect(cls, repo: Path) -> Tools:
        lean = os.environ.get("MATH_PROOF_LEAN")
        rocq = os.environ.get("MATH_PROOF_ROCQ")
        if rocq is None:
            rocq = "rocq compile" if shutil.which("rocq") else "coqc"
        return cls(
            lean=shlex.split(lean) if lean else ["lake", "env", "lean"],
            lean_cwd=repo / "formal" / "lean",
            rocq=shlex.split(rocq),
        )


def run(argv: list[str], cwd: Path, log: Path, timeout: int) -> tuple[int | None, str]:
    """Run a command; ``None`` as the exit code means the tool could not start."""

    log.parent.mkdir(parents=True, exist_ok=True)
    try:
        done = subprocess.run(
            argv, cwd=cwd, capture_output=True, text=True, timeout=timeout, check=False
        )
        code: int | None = done.returncode
        text = (done.stdout or "") + (done.stderr or "")
    except FileNotFoundError as exc:
        code, text = None, f"unavailable: {exc}\n"
    except subprocess.TimeoutExpired:
        code, text = None, f"timeout after {timeout}s\n"
    log.write_text(f"$ {shlex.join(argv)}\n{text}", encoding="utf-8")
    return code, text


def first_line(argv: list[str], cwd: Path) -> str | None:
    try:
        done = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, timeout=300)
    except (OSError, subprocess.TimeoutExpired):
        return None
    text = (done.stdout or done.stderr or "").strip()
    return text.splitlines()[0] if text and done.returncode == 0 else None


# ------------------------------------------------------------ investigation


def investigation_dir(repo: Path, name: str) -> Path:
    if name not in REGISTRY:
        known = ", ".join(sorted(REGISTRY))
        raise ProofError(f"no investigation called {name!r}; known: {known}")
    return repo / REGISTRY[name]


def load_investigation(path: Path) -> dict:
    inv = json.loads((path / "investigation.json").read_text(encoding="utf-8"))
    if inv.get("schema") != INVESTIGATION_SCHEMA:
        raise ProofError(f"{path}/investigation.json: unexpected schema {inv.get('schema')!r}")
    ids = [c["id"] for c in inv["checks"]] + [c["id"] for c in inv["controls"]]
    if len(ids) != len(set(ids)):
        raise ProofError("check and control ids must be unique")
    for prop in inv["propositions"]:
        if not (
            prop.get("lean") or prop.get("rocq") or prop.get("computation") or prop.get("archive")
        ):
            raise ProofError(f"{prop['id']} has no check")
    if bool(inv.get("tutorial")) != (inv.get("name") in TUTORIALS):
        raise ProofError("a contract is a tutorial exactly when it is registered as one")
    if inv.get("evidence_kind", "kernel") not in EVIDENCE_KINDS:
        raise ProofError(f"unknown evidence_kind {inv.get('evidence_kind')!r}")
    if inv.get("evidence_kind") == "historical" and not any(
        c["system"] == "archive" for c in inv["checks"]
    ):
        raise ProofError("a historical investigation must import at least one archive")
    return inv


def contract_systems(inv: dict) -> set[str]:
    return {c["system"] for c in inv["checks"] + inv["controls"] if c["system"] in RUN_SYSTEMS}


def valid_approvals(path: Path, inv: dict, contract_sha: str) -> list[dict]:
    file = path / "approvals.json"
    if not file.is_file():
        return []
    records = json.loads(file.read_text(encoding="utf-8")).get("approvals", [])
    return [
        a
        for a in records
        if a.get("reviewer_role") in APPROVING_ROLES
        and a.get("decision") == "approve"
        and a.get("correspondence") == inv["correspondence"]["id"]
        and a.get("contract_sha256") == contract_sha
    ]


# ------------------------------------------------------------ declarations


def judge(export: DeclarationExport, allowed: set[str]) -> tuple[bool, list[str]]:
    reasons = []
    if not export.source_accepted:
        reasons.append("source not accepted")
    if not export.present:
        reasons.append("declaration not found")
    if not export.binding_accepted:
        reasons.append("statement in the contract not bound to the declaration")
    axioms = export.axioms if export.axioms is not None else export.binding_axioms
    if axioms is None:
        reasons.append("axiom report missing")
    else:
        extra = sorted(set(axioms) - allowed)
        if extra:
            reasons.append(f"axioms outside the allowed set: {', '.join(extra)}")
    return not reasons, reasons


def export_record(export: DeclarationExport, ok: bool, reasons: list[str], prop: str) -> dict:
    data = json.loads(export.model_dump_json())
    data.update({"proposition": prop, "accepted": ok, "reasons": reasons})
    return data


def lean_footer(specs: dict[str, str], namespace: str) -> str:
    prints = "\n".join(f"#print axioms {namespace}.{name}" for name in specs)
    return lean_identity_footer(specs, namespace) + "\n" + prints + "\n"


def lean_specs(inv: dict) -> dict[str, tuple[str, str]]:
    return {
        p["lean"]["decl"]: (p["lean"]["statement"], p["id"])
        for p in inv["propositions"]
        if p.get("lean")
    }


def rocq_specs(inv: dict) -> dict[str, tuple[str, str]]:
    return {
        p["rocq"]["decl"]: (p["rocq"]["statement"], p["id"])
        for p in inv["propositions"]
        if p.get("rocq")
    }


def rocq_header(source: str) -> str:
    """The source's own imports and scopes, so a binding parses the statement
    exactly as the source does."""

    keep = [
        line
        for line in source.splitlines()
        if re.match(r"^\s*(From\s+\S+\s+Require|Require|Open\s+Scope|Local\s+Open)", line)
    ]
    return "\n".join(keep)


def rocq_binding_text(*, header: str, logical: str, module: str, name: str, spec: str) -> str:
    full = f"{logical}.{module}.{name}"
    return "\n".join(
        [
            "(* Identity binding, generated by math_engine.proofs. *)",
            header,
            f"Require {logical}.{module}.",
            "Set Printing All.",
            "Set Printing Width 1000.",
            f'Redirect "{name}.check" Check @{full}.',
            "Unset Printing All.",
            f'Redirect "{name}.source-assumptions" Print Assumptions {full}.',
            f"Definition proof_spec : Prop := {spec}.",
            "Theorem proof_bind : proof_spec.",
            f"Proof. exact @{full}. Qed.",
            f'Redirect "{name}.binding-assumptions" Print Assumptions proof_bind.',
            "",
        ]
    )


def read_opt(path: Path) -> str | None:
    return path.read_text(encoding="utf-8") if path.is_file() else None


# ------------------------------------------------------------------ checks


def lean_kernel(check: dict, inv: dict, repo: Path, tools: Tools, out: Path) -> dict:
    source = repo / check["file"]
    text = source.read_text(encoding="utf-8")
    d = out / check["id"]
    d.mkdir(parents=True)
    accept_code, _ = run(
        [*tools.lean, str(source)], tools.lean_cwd, d / "accept.log", tools.timeout
    )
    specs = lean_specs(inv)
    footer = lean_footer({n: s for n, (s, _) in specs.items()}, check["namespace"])
    export_file = d / "export.lean"
    export_file.write_text(text + "\n" + footer, encoding="utf-8")
    _, export_log = run(
        [*tools.lean, str(export_file.resolve())], tools.lean_cwd, d / "export.log", tools.timeout
    )
    allowed = set(check.get("allowed_axioms", []))
    declarations = []
    for name, (statement, prop) in specs.items():
        export = lean_declaration_export(
            export_log=export_log,
            source_lines=len(text.splitlines()),
            namespace=check["namespace"],
            name=name,
            source_file=check["file"],
            source_sha256=sha256_text(text),
            spec_sha256=sha256_text(statement),
            acceptance_exit=accept_code if accept_code is not None else -1,
            acceptance_log=None,
        )
        ok, reasons = judge(export, allowed)
        declarations.append(export_record(export, ok, reasons, prop))
    passed = accept_code == 0 and all(d_["accepted"] for d_ in declarations)
    return {
        "id": check["id"],
        "kind": "kernel",
        "system": "lean",
        **({"label": check["label"]} if "label" in check else {}),
        "file": check["file"],
        "source_sha256": sha256_text(text),
        "exit_code": accept_code,
        "declarations": declarations,
        "status": "passed" if passed else "failed",
        "logs": log_hashes(d),
    }


def rocq_compile_source(check: dict, repo: Path, tools: Tools, d: Path, text: str) -> int | None:
    (d / f"{check['module']}.v").write_text(text, encoding="utf-8")
    code, _ = run(
        [*tools.rocq, "-Q", ".", check["logical"], f"{check['module']}.v"],
        d,
        d / "source.log",
        tools.timeout,
    )
    return code


def rocq_kernel(check: dict, inv: dict, repo: Path, tools: Tools, out: Path) -> dict:
    source = repo / check["file"]
    text = source.read_text(encoding="utf-8")
    d = out / check["id"]
    d.mkdir(parents=True)
    code = rocq_compile_source(check, repo, tools, d, text)
    version = first_line([tools.rocq[0], "--version"], d)
    allowed = set(check.get("allowed_axioms", []))
    declarations = []
    for name, (statement, prop) in rocq_specs(inv).items():
        bind = d / f"Bind_{name}.v"
        bind.write_text(
            rocq_binding_text(
                header=rocq_header(text),
                logical=check["logical"],
                module=check["module"],
                name=name,
                spec=statement,
            ),
            encoding="utf-8",
        )
        bind_code, _ = run(
            [*tools.rocq, "-Q", ".", check["logical"], bind.name],
            d,
            d / f"Bind_{name}.log",
            tools.timeout,
        )
        export = rocq_declaration_export(
            logical=check["logical"],
            module=check["module"],
            name=name,
            source_file=check["file"],
            source_sha256=sha256_text(text),
            spec_sha256=sha256_text(statement),
            kernel_version=version,
            source_exit=code,
            binding_exit=bind_code,
            check_out=read_opt(d / f"{name}.check.out"),
            source_assumptions=read_opt(d / f"{name}.source-assumptions.out"),
            binding_assumptions=read_opt(d / f"{name}.binding-assumptions.out"),
        )
        ok, reasons = judge(export, allowed)
        declarations.append(export_record(export, ok, reasons, prop))
    passed = code == 0 and all(x["accepted"] for x in declarations)
    return {
        "id": check["id"],
        "kind": "kernel",
        "system": "rocq",
        "file": check["file"],
        "source_sha256": sha256_text(text),
        "exit_code": code,
        "declarations": declarations,
        "status": "passed" if passed else "failed",
        "logs": log_hashes(d),
    }


def _leading_json(text: str) -> dict | None:
    """The JSON object a computation prints first, if any (some print a table after it)."""

    stripped = text.lstrip()
    if not stripped.startswith("{"):
        return None
    try:
        value, _ = json.JSONDecoder().raw_decode(stripped)
    except json.JSONDecodeError:
        return None
    return value if isinstance(value, dict) else None


def computation(check: dict, repo: Path, tools: Tools, out: Path) -> dict:
    d = out / check["id"]
    d.mkdir(parents=True)
    args = [a.replace("{core_lean}", tools.core_lean) for a in check.get("args", [])]
    if "script" in check:
        target = check["script"]
        argv = [tools.python, str(repo / target), *args]
    else:
        target = check["module"]
        argv = [tools.python, "-m", target, *args]
    code, text = run(argv, repo, d / "run.log", tools.timeout)
    missing = [s for s in check.get("expect_stdout", []) if s not in text]
    expected = check.get("expect_exit", 0)
    record = _leading_json(text)
    if record is not None:
        (d / "record.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    passed = code == expected and not missing
    verdict = (record or {}).get("verdict")
    return {
        "id": check["id"],
        "kind": "computation",
        "label": COMPUTATION_LABELS.get(target, "Python (independent computation)"),
        "observed": (
            "tool unavailable"
            if code is None
            else f"exit {code}" + (f", verdict {verdict}" if verdict else "")
        ),
        "system": "python",
        "command": [target, *check.get("args", [])],
        "exit_code": code,
        "expect_exit": expected,
        "missing_stdout": missing,
        "record": record,
        "status": "passed" if passed else "failed",
        "logs": log_hashes(d),
        **({"why": check["why"]} if "why" in check else {}),
    }


def pinned_files(check: dict, repo: Path) -> dict:
    """Inputs the investigation depends on, compared byte for byte with their pins."""

    files = []
    for item in check["files"]:
        path = repo / item["path"]
        actual = sha256_file(path) if path.is_file() else None
        files.append(
            {
                "path": item["path"],
                "expected_sha256": item["sha256"],
                "sha256": actual,
                "ok": actual == item["sha256"],
            }
        )
    bad = [f["path"] for f in files if not f["ok"]]
    return {
        "id": check["id"],
        "kind": "pinned_files",
        "system": "files",
        "files": files,
        "observed": "all inputs match their pins" if not bad else f"changed or missing: {bad}",
        "status": "passed" if not bad else "failed",
        **({"why": check["why"]} if "why" in check else {}),
    }


def archive(check: dict, repo: Path) -> dict:
    """Import a historical run read-only: pin its manifest, then every file it lists.

    Nothing is executed and nothing in the archive is written. The record says so,
    so that imported evidence is never mistaken for a fresh kernel execution.
    """

    root = repo / check["directory"]
    manifest = root / check["manifest"]
    manifest_sha = sha256_file(manifest) if manifest.is_file() else None
    problems: list[str] = []
    if manifest_sha != check["manifest_sha256"]:
        problems.append(f"manifest {check['manifest']} does not match its pin")
    entries = 0
    if manifest.is_file():
        for line in manifest.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            digest, _, rel = line.partition("  ")
            rel = rel.strip()
            entries += 1
            path = root / rel
            if not path.is_file():
                problems.append(f"missing: {rel}")
            elif sha256_file(path) != digest:
                problems.append(f"changed: {rel}")
    summary = {}
    if check.get("summary_file"):
        sf = root / check["summary_file"]
        if sf.is_file():
            data = json.loads(sf.read_text(encoding="utf-8"))
            for key in check.get("summary_fields", []):
                value = data
                for part in key.split("."):
                    value = value.get(part) if isinstance(value, dict) else None
                summary[key] = value
    return {
        "id": check["id"],
        "kind": "historical",
        "system": "archive",
        "provenance": "historical evidence imported and verified; not a fresh kernel execution",
        "directory": check["directory"],
        "manifest": check["manifest"],
        "manifest_sha256": manifest_sha,
        "files_verified": entries - len([p for p in problems if not p.startswith("manifest")]),
        "files_listed": entries,
        "recorded": check.get("recorded", {}),
        "summary": summary,
        "problems": problems[:20],
        "observed": (
            f"{entries} recorded files match the pinned manifest"
            if not problems
            else f"{len(problems)} problem(s): {problems[:3]}"
        ),
        "status": "passed" if not problems else "failed",
        **({"why": check["why"]} if "why" in check else {}),
    }


_LEAN_ERR = re.compile(r":(\d+):\d+: error", re.MULTILINE)
_ROCQ_ERR = re.compile(r'File "[^"]*", line (\d+), characters [^\n]*:\n\s*Error')


def first_error_line(system: str, log: str) -> int | None:
    m = (_LEAN_ERR if system == "lean" else _ROCQ_ERR).search(log)
    return int(m.group(1)) if m else None


def mutation_control(control: dict, repo: Path, tools: Tools, out: Path) -> dict:
    text = (repo / control["file"]).read_text(encoding="utf-8")
    find = control["find"]
    if text.count(find) != 1:
        raise ProofError(f"{control['id']}: the text to mutate must occur exactly once")
    line = text[: text.index(find)].count("\n") + 1
    mutated = text.replace(find, control["replace"])
    d = out / control["id"]
    d.mkdir(parents=True)
    if control["system"] == "lean":
        path = d / Path(control["file"]).name
        path.write_text(mutated, encoding="utf-8")
        code, log = run(
            [*tools.lean, str(path.resolve())], tools.lean_cwd, d / "run.log", tools.timeout
        )
    else:
        (d / f"{control['module']}.v").write_text(mutated, encoding="utf-8")
        code, log = run(
            [*tools.rocq, "-Q", ".", control["logical"], f"{control['module']}.v"],
            d,
            d / "run.log",
            tools.timeout,
        )
    error_line = first_error_line(control["system"], log)
    rejected = code is not None and code != 0
    window = control.get("error_window", ERROR_WINDOW)
    at_mutation = error_line is not None and line <= error_line <= line + window
    return {
        "id": control["id"],
        "kind": "mutation",
        "system": control["system"],
        "why": control.get("why"),
        "change": {"find": find, "replace": control["replace"], "line": line},
        "exit_code": code,
        "first_error_line": error_line,
        "observed": (
            "rejected at the mutation"
            if rejected and at_mutation
            else "rejected elsewhere"
            if rejected
            else "tool unavailable"
            if code is None
            else "accepted"
        ),
        "status": "passed" if rejected and at_mutation else "failed",
        "logs": log_hashes(d),
    }


def binding_control(control: dict, repo: Path, tools: Tools, out: Path) -> dict:
    text = (repo / control["file"]).read_text(encoding="utf-8")
    d = out / control["id"]
    d.mkdir(parents=True)
    name, statement = control["decl"], control["statement"]
    if control["system"] == "lean":
        export_file = d / "export.lean"
        export_file.write_text(
            text + "\n" + lean_footer({name: statement}, control["namespace"]), encoding="utf-8"
        )
        code, log = run(
            [*tools.lean, str(export_file.resolve())],
            tools.lean_cwd,
            d / "export.log",
            tools.timeout,
        )
        export = lean_declaration_export(
            export_log=log,
            source_lines=len(text.splitlines()),
            namespace=control["namespace"],
            name=name,
            source_file=control["file"],
            source_sha256=sha256_text(text),
            spec_sha256=sha256_text(statement),
            acceptance_exit=None,
            acceptance_log=None,
        )
        source_ok = code is not None and export.source_accepted and export.present
    else:
        source_code = rocq_compile_source(control, repo, tools, d, text)
        bind = d / f"Bind_{name}.v"
        bind.write_text(
            rocq_binding_text(
                header=rocq_header(text),
                logical=control["logical"],
                module=control["module"],
                name=name,
                spec=statement,
            ),
            encoding="utf-8",
        )
        bind_code, _ = run(
            [*tools.rocq, "-Q", ".", control["logical"], bind.name],
            d,
            d / f"Bind_{name}.log",
            tools.timeout,
        )
        export = rocq_declaration_export(
            logical=control["logical"],
            module=control["module"],
            name=name,
            source_file=control["file"],
            source_sha256=sha256_text(text),
            spec_sha256=sha256_text(statement),
            kernel_version=None,
            source_exit=source_code,
            binding_exit=bind_code,
            check_out=read_opt(d / f"{name}.check.out"),
            source_assumptions=read_opt(d / f"{name}.source-assumptions.out"),
            binding_assumptions=read_opt(d / f"{name}.binding-assumptions.out"),
        )
        source_ok = source_code == 0 and export.present
    refused = source_ok and not export.binding_accepted
    return {
        "id": control["id"],
        "kind": "binding",
        "system": control["system"],
        "why": control.get("why"),
        "decl": name,
        "statement": statement,
        "observed": (
            "binding refused"
            if refused
            else "source did not compile"
            if not source_ok
            else "binding accepted"
        ),
        "status": "passed" if refused else "failed",
        "logs": log_hashes(d),
    }


def log_hashes(d: Path) -> dict[str, str]:
    return {
        str(p.relative_to(d.parent)): sha256_file(p)
        for p in sorted(d.rglob("*"))
        if p.is_file() and p.suffix in {".log", ".out", ".json"}
    }


# --------------------------------------------------------------------- run


def environment(repo: Path, tools: Tools) -> dict:
    def git(*args: str) -> str | None:
        return first_line(["git", "-C", str(repo), *args], repo)

    dirty, changes = tracked_changes(repo)
    try:
        import sympy

        sympy_version = sympy.__version__
    except ImportError:  # pragma: no cover - sympy is a dependency
        sympy_version = None
    build_info = Path(os.environ.get("MATHENV_HOME", "/opt/mathenv")) / "build-info.json"
    return {
        "image_id": os.environ.get("MATHENV_IMAGE_ID"),
        "mathenv_build_info_sha256": sha256_file(build_info) if build_info.is_file() else None,
        "lean_command": tools.lean,
        "rocq_command": tools.rocq,
        "lean_version": first_line([*tools.lean, "--version"], tools.lean_cwd),
        "rocq_version": first_line([tools.rocq[0], "--version"], repo),
        "core_lean_command": tools.core_lean,
        "core_lean_version": first_line([tools.core_lean, "--version"], repo),
        "python": sys.version.split()[0],
        "sympy": sympy_version,
        "source_commit": git("rev-parse", "HEAD"),
        "source_tracked_files_modified": dirty,
        "source_tracked_changes": changes,
    }


def tracked_changes(repo: Path) -> tuple[bool | None, dict | None]:
    """Whether tracked files differ from HEAD, and why.

    ``git status`` also reports changes that leave every byte of content intact,
    such as file modes and line endings altered by a bind mount from another
    operating system. ``content_changed`` lists only files whose text differs
    from HEAD once modes and carriage returns at line ends are ignored, so a run
    can be told apart from one on edited sources.
    """

    def git(*args: str) -> subprocess.CompletedProcess | None:
        try:
            return subprocess.run(
                ["git", "-C", str(repo), *args], capture_output=True, text=True, check=False
            )
        except OSError:
            return None

    status = git("status", "--porcelain", "--untracked-files=no")
    if status is None or status.returncode != 0:
        return None, None
    lines = status.stdout.splitlines()
    numstat = git("-c", "core.filemode=false", "diff", "--numstat", "--ignore-cr-at-eol", "HEAD")
    content = []
    if numstat is not None and numstat.returncode == 0:
        for row in numstat.stdout.splitlines():
            added, deleted, path = [*row.split("\t", 2), "", ""][:3]
            if (added, deleted) != ("0", "0"):
                content.append(path)
    return bool(lines), {
        "status_count": len(lines),
        "status_sample": lines[:20],
        "content_changed_count": len(content),
        "content_changed": content[:50],
    }


def files_vs_commit(repo: Path, paths: list[str]) -> dict:
    """Byte-exact comparison of each file with its blob in HEAD.

    Unlike ``tracked_changes`` this ignores nothing: a file counts as identical
    only if its sha256 equals the sha256 of the committed blob. This is what
    qualification relies on; the git status flag is kept alongside it.
    """

    files = {}
    for rel in sorted(set(paths)):
        path = repo / rel
        current = sha256_file(path) if path.is_file() else None
        try:
            done = subprocess.run(
                ["git", "-C", str(repo), "show", f"HEAD:{rel}"], capture_output=True, check=False
            )
            committed = sha256_bytes(done.stdout) if done.returncode == 0 else None
        except OSError:
            committed = None
        files[rel] = {
            "file_sha256": current,
            "commit_sha256": committed,
            "identical": current is not None and current == committed,
        }
    return {
        "all_identical": bool(files) and all(f["identical"] for f in files.values()),
        "files": files,
    }


def is_pinned(env: dict, expected: dict) -> bool:
    """Pinned means: inside the identified math-env image, with the expected
    versions of whichever systems the contract names."""

    lean, rocq = env.get("lean_version") or "", env.get("rocq_version") or ""
    core = env.get("core_lean_version") or ""
    return bool(
        (env.get("image_id") or env.get("mathenv_build_info_sha256"))
        and ("lean" not in expected or f"version {expected['lean']}" in lean)
        and ("rocq" not in expected or f"version {expected['rocq']}" in rocq)
        and ("core_lean" not in expected or f"version {expected['core_lean']}" in core)
    )


def prepare_out(out: Path) -> None:
    if out.exists() and any(out.iterdir()):
        if not (out / "result.json").is_file():
            raise ProofError(f"{out} is not empty and is not an earlier proof run; not touching it")
        shutil.rmtree(out)
    out.mkdir(parents=True, exist_ok=True)


def run_investigation(
    repo: Path,
    name: str,
    out: Path,
    *,
    systems: set[str] | None = None,
    tools: Tools | None = None,
) -> dict:
    path = investigation_dir(repo, name)
    inv = load_investigation(path)
    contract_sha = sha256_file(path / "investigation.json")
    tools = tools or Tools.detect(repo)
    prepare_out(out)
    work = out / "runs"
    started = now()
    run_id = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + secrets.token_hex(4)
    full = contract_systems(inv)
    wanted = (systems & full) if systems else full

    checks, controls = [], []
    for check in inv["checks"]:
        if check["system"] == "files":
            checks.append(pinned_files(check, repo))
            continue
        if check["system"] == "archive":
            checks.append(archive(check, repo))
            continue
        if check["system"] not in wanted:
            continue
        if check["system"] == "lean":
            checks.append(lean_kernel(check, inv, repo, tools, work))
        elif check["system"] == "rocq":
            checks.append(rocq_kernel(check, inv, repo, tools, work))
        else:
            checks.append(computation(check, repo, tools, work))
    for control in inv["controls"]:
        if control["system"] not in wanted:
            continue
        if control["kind"] == "mutation":
            controls.append(mutation_control(control, repo, tools, work))
        elif control["kind"] == "binding":
            controls.append(binding_control(control, repo, tools, work))
        else:
            controls.append(computation(control, repo, tools, work))

    env = environment(repo, tools)
    checked_files = [
        c[key] for c in inv["checks"] + inv["controls"] for key in ("file", "script") if key in c
    ] + [f["path"] for c in inv["checks"] if c["system"] == "files" for f in c["files"]]
    env["checked_files_vs_commit"] = files_vs_commit(
        repo, [*checked_files, f"{REGISTRY[name]}/investigation.json"]
    )
    pinned = is_pinned(env, inv["toolchain_expected"])
    approvals = valid_approvals(path, inv, contract_sha)
    all_ok = all(c["status"] == "passed" for c in checks + controls)
    prefix = STATUS_PREFIX[inv.get("evidence_kind", "kernel")]
    if not all_ok:
        status = "run_failed"
    elif wanted != full:
        status = "partial_run"
    elif not pinned:
        status = "checked_unpinned"
    elif not approvals:
        status = f"{prefix}_correspondence_pending"
    else:
        status = f"{prefix}_correspondence_approved"

    result = {
        "schema": RESULT_SCHEMA,
        "investigation": inv["id"],
        "name": name,
        "title": inv["title"],
        "run_id": run_id,
        "started": started,
        "finished": now(),
        "contract": {
            "path": f"{REGISTRY[name]}/investigation.json",
            "sha256": contract_sha,
            "version": inv["contract_version"],
            "status": inv["contract_status"],
        },
        "environment": env,
        "evidence_kind": inv.get("evidence_kind", "kernel"),
        "tutorial": bool(inv.get("tutorial", False)),
        "pinned_toolchain": pinned,
        "systems_run": sorted(wanted),
        "checks": checks,
        "controls": controls,
        "approvals": {
            "correspondence": inv["correspondence"]["id"],
            "valid": len(approvals),
            "records": approvals,
        },
        "status": status,
        "status_text": STATUS_TEXT[status],
    }
    write_outputs(out, inv, result)
    return result


def write_outputs(out: Path, inv: dict, result: dict) -> None:
    from math_engine.proofs.notebook import render_ipynb, render_markdown

    result_text = json.dumps(result, indent=2, ensure_ascii=False) + "\n"
    (out / "result.json").write_text(result_text, encoding="utf-8")
    result_sha = sha256_text(result_text)
    (out / "notebook.md").write_text(render_markdown(inv, result, result_sha), encoding="utf-8")
    (out / "notebook.ipynb").write_text(render_ipynb(inv, result, result_sha), encoding="utf-8")
    write_sums(out)


def write_sums(out: Path) -> None:
    lines = [
        f"{sha256_file(p)}  {p.relative_to(out).as_posix()}"
        for p in sorted(out.rglob("*"))
        if p.is_file() and p.name != "SHA256SUMS"
    ]
    (out / "SHA256SUMS").write_text("\n".join(lines) + "\n", encoding="utf-8")


def verify_output(out: str | Path, repo: str | Path | None = None) -> list[str]:
    """Problems with a run directory; empty means every file is as recorded and
    the notebook is bound to its result."""

    out = Path(out)
    problems: list[str] = []
    sums = out / "SHA256SUMS"
    if not sums.is_file():
        return ["SHA256SUMS missing"]
    listed = set()
    for line in sums.read_text(encoding="utf-8").splitlines():
        digest, _, rel = line.partition("  ")
        listed.add(rel)
        path = out / rel
        if not path.is_file():
            problems.append(f"missing: {rel}")
        elif sha256_file(path) != digest:
            problems.append(f"changed: {rel}")
    for path in sorted(out.rglob("*")):
        rel = path.relative_to(out).as_posix()
        if path.is_file() and rel != "SHA256SUMS" and rel not in listed:
            problems.append(f"not recorded: {rel}")
    result_path = out / "result.json"
    if result_path.is_file():
        result_sha = sha256_file(result_path)
        for nb in ("notebook.md", "notebook.ipynb"):
            text = read_opt(out / nb) or ""
            if result_sha not in text:
                problems.append(f"{nb} is not bound to this result.json")
        if repo is not None:
            result = json.loads(result_path.read_text(encoding="utf-8"))
            current = Path(repo) / result["contract"]["path"]
            if not current.is_file() or sha256_file(current) != result["contract"]["sha256"]:
                problems.append("the claim contract has changed since this run")
    else:
        problems.append("result.json missing")
    return problems
