"""Kernel-exported theorem identity (MATH-INV-02F).

A kernel accepting a declaration says nothing about *which proposition* that
declaration states.  This module binds an accepted declaration to the
proposition the project authorized it to state, using what the kernel itself
reports, never the declaration's name alone.

Two independent identity checks, both required:

1. **Binding (semantic).**  In the same kernel environment that accepted the
   declaration, a generated declaration ``bind : Spec := @decl`` must be
   accepted, where ``Spec`` is the authorized statement, frozen from the
   reviewed source revision.  The kernel then establishes that the accepted
   type is definitionally equal to the authorized proposition (Lean: kernel
   defeq; Rocq: kernel conversion).

2. **Structural fingerprint (syntactic).**  The accepted type, as exported
   from the kernel-checked environment, hashed under an explicit
   normalization policy (below) and compared with the fingerprint frozen in
   the registry.

Normalization policy (scope of a fingerprint):

* Lean 4: the elaborated ``Expr`` of the declaration's type, serialized
  structurally.  Binder *names* and metadata (``mdata``) are erased, so
  alpha-renaming is harmless.  Constants, universe levels, binder *info*
  (explicit/implicit/instance), literals and the order of binders are
  significant.  Local (same-file) constants in the type are listed and must be
  registered; none are registered in MATH-INV-02F.
* Rocq: the type as printed by the kernel with ``Set Printing All``,
  whitespace collapsed.  Binder names are *not* erased (Rocq prints them), so
  a renamed bound variable is reported as syntactic drift and refused; this is
  stricter than necessary and fails closed.  Implicit-argument status is not
  part of a Rocq type and is therefore outside the fingerprint.
* A fingerprint is meaningful only within one formal system and one pinned
  toolchain.  Equal hashes across Lean and Rocq are impossible by
  construction; cross-system correspondence is a separate, reviewed judgment.

Outcomes: a declaration is accepted only when the source was accepted, the
binding was kernel-accepted, the fingerprint matches, no unregistered local
dependency appears, the axiom report is present and within policy (for the
declaration and its binding), the identity contract (spec) revision is the
authorized one, the source revision is not revoked, the toolchain is the
authorized one and the execution identity is recorded.  If the binding holds
but the fingerprint differs, the result is ``syntactic_drift``: the same
proposition up to definitional equality, but not the authorized form; it is
refused until the registry is re-approved.  A source revision that is not
listed is accepted only as a *proof revision* when the registry permits proof
changes and every other check passes.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from enum import StrEnum

from pydantic import model_validator

from math_engine.models import FrozenModel

IDENTITY_SCHEMA = "math-formal-identity/1"
EXPORT_MARKER = "INV02F-EXPORT "
KERNEL_MARKER = "INV02F-KERNEL "


class FormalSystem(StrEnum):
    LEAN4 = "lean4"
    ROCQ = "rocq"


class IdentityOutcome(StrEnum):
    ACCEPTED = "accepted"
    ACCEPTED_PROOF_REVISION = "accepted_proof_revision"
    REJECTED = "rejected"


class IdentityClass(StrEnum):
    """How the accepted declaration relates to the authorized one."""

    IDENTICAL = "identical"  # same proposition, same normalized form
    PROOF_REVISION = "proof_revision"  # same proposition and form, new proof bytes
    SYNTACTIC_DRIFT = "syntactic_drift"  # definitionally equal, different form
    PROPOSITION_CHANGED = "proposition_changed"  # not definitionally equal
    DEPENDENCY_CHANGED = "dependency_changed"  # axioms or local dependencies
    PROVENANCE_REJECTED = "provenance_rejected"  # stale/revoked revision, toolchain, run
    UNAVAILABLE = "unavailable"  # no kernel-exported type


_SEVERITY = {
    IdentityClass.IDENTICAL: 0,
    IdentityClass.PROOF_REVISION: 1,
    IdentityClass.SYNTACTIC_DRIFT: 2,
    IdentityClass.PROVENANCE_REJECTED: 3,
    IdentityClass.DEPENDENCY_CHANGED: 4,
    IdentityClass.PROPOSITION_CHANGED: 5,
    IdentityClass.UNAVAILABLE: 6,
}


def fingerprint(system: FormalSystem | str, structural_type: str) -> str:
    text = f"{IDENTITY_SCHEMA}\x00{FormalSystem(system).value}\x00{structural_type}"
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def collapse_ws(text: str) -> str:
    return " ".join(text.split())


class KernelRunIdentity(FrozenModel):
    """Which execution produced an export."""

    run_id: str
    image_id: str | None
    source_commit: str | None
    started_at: str | None
    toolchain: Mapping[str, str]
    log_sha256: Mapping[str, str]

    @property
    def complete(self) -> bool:
        return bool(self.run_id and self.image_id and self.log_sha256)


class DeclarationExport(FrozenModel):
    """What the kernel run reported about one declaration."""

    system: FormalSystem
    declaration: str
    kernel_version: str | None
    source_file: str
    source_sha256: str
    spec_sha256: str | None
    source_accepted: bool
    present: bool
    structural_type: str | None = None
    type_fingerprint: str | None = None
    local_type_dependencies: tuple[str, ...] = ()
    binding_accepted: bool = False
    axioms: tuple[str, ...] | None = None
    binding_axioms: tuple[str, ...] | None = None
    diagnostics: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _fp(self) -> DeclarationExport:
        if self.structural_type is not None:
            expected = fingerprint(self.system, self.structural_type)
            if self.type_fingerprint != expected:
                raise ValueError("type_fingerprint does not match structural_type")
        elif self.type_fingerprint is not None:
            raise ValueError("a fingerprint needs its structural type")
        return self


class TheoremAuthorization(FrozenModel):
    """One registry entry: the proposition a declaration is authorized to state."""

    authorization_id: str
    registry_version: str
    system: FormalSystem
    group: str
    declaration: str
    claim_id: str
    claim_version: str
    claim_fingerprint: str
    spec_text: str
    spec_sha256: str
    expected_structural_type: str
    expected_type_fingerprint: str
    mathematical_domain: str
    domain_token: str
    explicit_hypotheses: tuple[str, ...]
    implicit_hypotheses: tuple[str, ...]
    allowed_axioms: tuple[str, ...]
    authorized_source_sha256: tuple[str, ...]
    revoked_source_sha256: tuple[str, ...] = ()
    proof_revisions_permitted: bool = True
    kernel_version: str
    registered_local_dependencies: tuple[str, ...] = ()
    basis: str

    @model_validator(mode="after")
    def _consistent(self) -> TheoremAuthorization:
        if fingerprint(self.system, self.expected_structural_type) != (
            self.expected_type_fingerprint
        ):
            raise ValueError("expected fingerprint does not match the expected type")
        if set(self.authorized_source_sha256) & set(self.revoked_source_sha256):
            raise ValueError("a source revision cannot be both authorized and revoked")
        return self


class IdentityDecision(FrozenModel):
    authorization_id: str
    system: FormalSystem
    declaration: str
    outcome: IdentityOutcome
    classification: IdentityClass
    reasons: tuple[str, ...]
    source_sha256: str | None
    type_fingerprint: str | None

    @property
    def accepted(self) -> bool:
        return self.outcome is not IdentityOutcome.REJECTED


def validate_identity(
    export: DeclarationExport | None,
    auth: TheoremAuthorization,
    run: KernelRunIdentity | None,
) -> IdentityDecision:
    """Decide whether an accepted declaration may count as evidence for
    ``auth``'s proposition.  Every failing condition is reported."""

    reasons: list[str] = []
    classes: list[IdentityClass] = []

    def fail(cls: IdentityClass, reason: str) -> None:
        classes.append(cls)
        reasons.append(reason)

    if export is None or not export.present or export.structural_type is None:
        fail(IdentityClass.UNAVAILABLE, "theorem type unavailable from the kernel export")
        return IdentityDecision(
            authorization_id=auth.authorization_id,
            system=auth.system,
            declaration=auth.declaration,
            outcome=IdentityOutcome.REJECTED,
            classification=IdentityClass.UNAVAILABLE,
            reasons=tuple(reasons),
            source_sha256=export.source_sha256 if export else None,
            type_fingerprint=None,
        )
    if export.system is not auth.system or export.declaration != auth.declaration:
        fail(IdentityClass.UNAVAILABLE, "export is for a different system or declaration")
    if not export.source_accepted:
        fail(IdentityClass.UNAVAILABLE, "the kernel did not accept the source")
    # provenance
    if export.kernel_version != auth.kernel_version:
        fail(
            IdentityClass.PROVENANCE_REJECTED,
            f"kernel version {export.kernel_version!r} is not the authorized "
            f"{auth.kernel_version!r}",
        )
    if export.spec_sha256 != auth.spec_sha256:
        fail(
            IdentityClass.PROVENANCE_REJECTED,
            "binding used a stale or different identity contract (spec revision)",
        )
    revision = IdentityClass.IDENTICAL
    if export.source_sha256 in auth.revoked_source_sha256:
        fail(IdentityClass.PROVENANCE_REJECTED, "source revision is revoked in the registry")
    elif export.source_sha256 not in auth.authorized_source_sha256:
        if auth.proof_revisions_permitted:
            revision = IdentityClass.PROOF_REVISION
        else:
            fail(IdentityClass.PROVENANCE_REJECTED, "source revision is not authorized")
    if run is None or not run.complete:
        fail(IdentityClass.PROVENANCE_REJECTED, "kernel execution identity is missing")
    # proposition
    if not export.binding_accepted:
        fail(
            IdentityClass.PROPOSITION_CHANGED,
            "accepted type is not definitionally equal to the authorized proposition "
            "(kernel binding rejected)",
        )
    if export.type_fingerprint != auth.expected_type_fingerprint:
        fail(
            IdentityClass.SYNTACTIC_DRIFT
            if export.binding_accepted
            else IdentityClass.PROPOSITION_CHANGED,
            "accepted type differs from the authorized type"
            + (" (definitionally equal: re-approval required)" if export.binding_accepted else ""),
        )
    if not re.search(auth.domain_token, export.structural_type):
        fail(IdentityClass.PROPOSITION_CHANGED, "mathematical domain differs")
    unregistered = sorted(
        set(export.local_type_dependencies) - set(auth.registered_local_dependencies)
    )
    if unregistered:
        fail(IdentityClass.DEPENDENCY_CHANGED, f"unregistered local dependencies {unregistered}")
    # trusted dependencies
    for label, axioms in (("declaration", export.axioms), ("binding", export.binding_axioms)):
        if axioms is None:
            fail(IdentityClass.DEPENDENCY_CHANGED, f"{label} axiom report missing")
            continue
        outside = sorted(set(axioms) - set(auth.allowed_axioms))
        if outside:
            fail(IdentityClass.DEPENDENCY_CHANGED, f"{label} axioms outside policy {outside}")
    if reasons:
        worst = max(classes, key=_SEVERITY.__getitem__)
        return IdentityDecision(
            authorization_id=auth.authorization_id,
            system=auth.system,
            declaration=auth.declaration,
            outcome=IdentityOutcome.REJECTED,
            classification=worst,
            reasons=tuple(reasons),
            source_sha256=export.source_sha256,
            type_fingerprint=export.type_fingerprint,
        )
    return IdentityDecision(
        authorization_id=auth.authorization_id,
        system=auth.system,
        declaration=auth.declaration,
        outcome=IdentityOutcome.ACCEPTED
        if revision is IdentityClass.IDENTICAL
        else IdentityOutcome.ACCEPTED_PROOF_REVISION,
        classification=revision,
        reasons=(),
        source_sha256=export.source_sha256,
        type_fingerprint=export.type_fingerprint,
    )


# ---------------------------------------------------------------- Lean adapter


LEAN_SERIALIZER = r"""
-- ===== MATH-INV-02F identity export (generated; appended to a scratch copy) =====
partial def Inv02FIdentity.serLevel : Lean.Level → String
  | .zero => "0"
  | .succ l => s!"(s {Inv02FIdentity.serLevel l})"
  | .max a b => s!"(max {Inv02FIdentity.serLevel a} {Inv02FIdentity.serLevel b})"
  | .imax a b => s!"(imax {Inv02FIdentity.serLevel a} {Inv02FIdentity.serLevel b})"
  | .param n => s!"(p {n})"
  | .mvar _ => "(lmvar)"

def Inv02FIdentity.serBI : Lean.BinderInfo → String
  | .default => "d"
  | .implicit => "i"
  | .strictImplicit => "s"
  | .instImplicit => "c"

partial def Inv02FIdentity.ser : Lean.Expr → String
  | .bvar i => s!"(b {i})"
  | .sort u => s!"(sort {Inv02FIdentity.serLevel u})"
  | .const n us => s!"(c {n} [{" ".intercalate (us.map Inv02FIdentity.serLevel)}])"
  | .app f a => s!"(a {Inv02FIdentity.ser f} {Inv02FIdentity.ser a})"
  | .lam _ t b bi => s!"(l {Inv02FIdentity.serBI bi} {Inv02FIdentity.ser t} {Inv02FIdentity.ser b})"
  | .forallE _ t b bi => s!"(f {Inv02FIdentity.serBI bi} {Inv02FIdentity.ser t} {Inv02FIdentity.ser b})"
  | .letE _ t v b _ => s!"(let {Inv02FIdentity.ser t} {Inv02FIdentity.ser v} {Inv02FIdentity.ser b})"
  | .lit (.natVal n) => s!"(n {n})"
  | .lit (.strVal s) => s!"(str {s.quote})"
  | .mdata _ e => Inv02FIdentity.ser e
  | .proj s i e => s!"(proj {s} {i} {Inv02FIdentity.ser e})"
  | _ => "(?)"
"""  # noqa: E501


def lean_identity_footer(specs: Mapping[str, str], namespace: str) -> str:
    """Generated Lean text appended to a *scratch copy* of an accepted file.

    ``specs`` maps declaration short names to the authorized statement
    (``∀ binders, type``).  The accepted source bytes are not modified; the
    footer only adds declarations that refer to them.
    """

    lines = [LEAN_SERIALIZER, "namespace Inv02FIdentity.Spec"]
    lines += [f"def {name} : Prop := {stmt}" for name, stmt in specs.items()]
    lines += ["end Inv02FIdentity.Spec", "", "namespace Inv02FIdentity.Bind"]
    lines += [
        f"theorem {name} : Inv02FIdentity.Spec.{name} := @{namespace}.{name}" for name in specs
    ]
    lines += ["end Inv02FIdentity.Bind", ""]
    lines += [f"#print axioms Inv02FIdentity.Bind.{name}" for name in specs]
    names = ", ".join(f"`{namespace}.{name}" for name in specs)
    lines += [
        "",
        "open Lean Elab Command in",
        "#eval show CommandElabM Unit from do",
        "  let env ← getEnv",
        f'  logInfo m!"{KERNEL_MARKER}{{Lean.versionString}}"',
        f"  for n in [{names}] do",
        "    match env.find? n with",
        "    | none =>",
        '      let j := Json.mkObj [("decl", Json.str n.toString), ("present", Json.bool false)]',
        f'      logInfo m!"{EXPORT_MARKER}{{j.compress}}"',
        "    | some ci =>",
        "      let deps := ci.type.getUsedConstants.filter"
        " (fun c => (env.getModuleIdxFor? c).isNone)",
        '      let j := Json.mkObj [("decl", Json.str n.toString), ("present", Json.bool true),',
        '        ("type", Json.str (Inv02FIdentity.ser ci.type)),',
        '        ("local_type_deps", Json.arr (deps.map (fun c => Json.str c.toString)))]',
        f'      logInfo m!"{EXPORT_MARKER}{{j.compress}}"',
        "",
    ]
    return "\n".join(lines)


_LEAN_AXIOMS = r"'{name}' depends on axioms: \[([^\]]*)\]"
_LEAN_NO_AXIOMS = r"'{name}' does not depend on any axioms"
_LEAN_ERROR = re.compile(r"^(?P<path>[^\n]*?):(?P<line>\d+):(?P<col>\d+): error", re.MULTILINE)


def lean_axioms(log: str, full_name: str) -> tuple[str, ...] | None:
    m = re.search(_LEAN_AXIOMS.format(name=re.escape(full_name)), log)
    if m:
        return tuple(a.strip() for a in m.group(1).split(",") if a.strip())
    if re.search(_LEAN_NO_AXIOMS.format(name=re.escape(full_name)), log):
        return ()
    return None


def lean_error_lines(log: str) -> list[int]:
    return [int(m.group("line")) for m in _LEAN_ERROR.finditer(log)]


def parse_lean_exports(log: str) -> tuple[str | None, dict[str, dict]]:
    kernel = None
    exports: dict[str, dict] = {}
    for line in log.splitlines():
        if KERNEL_MARKER in line:
            kernel = line.split(KERNEL_MARKER, 1)[1].strip()
        elif EXPORT_MARKER in line:
            record = json.loads(line.split(EXPORT_MARKER, 1)[1])
            exports[record["decl"]] = record
    return kernel, exports


def lean_declaration_export(
    *,
    export_log: str,
    source_lines: int,
    namespace: str,
    name: str,
    source_file: str,
    source_sha256: str,
    spec_sha256: str,
    acceptance_exit: int | None,
    acceptance_log: str | None,
) -> DeclarationExport:
    """Build a :class:`DeclarationExport` from a Lean export run.

    The export run compiled ``source + footer``; errors on lines up to
    ``source_lines`` mean the source itself was rejected.  When a separate
    acceptance run of the unmodified file is given, its exit status must be 0.
    """

    kernel, exports = parse_lean_exports(export_log)
    full = f"{namespace}.{name}"
    record = exports.get(full)
    errors = lean_error_lines(export_log)
    source_ok = not any(line <= source_lines for line in errors)
    diagnostics = []
    if acceptance_exit is not None:
        source_ok = source_ok and acceptance_exit == 0
        if acceptance_exit != 0:
            diagnostics.append(f"acceptance run exit {acceptance_exit}")
    if not source_ok:
        diagnostics.append("errors inside the source portion")
    axioms_log = acceptance_log if acceptance_log is not None else export_log
    present = bool(record and record.get("present"))
    structural = record.get("type") if present else None
    binding_axioms = lean_axioms(export_log, f"Inv02FIdentity.Bind.{name}")
    # Lean adds a declaration that failed to elaborate with ``sorryAx``; an axiom
    # report alone therefore does not show that the binding was accepted
    # (found by the 02F core-Lean probe: a ``True`` substitute was reported as
    # definitionally equal).
    binding_ok = binding_axioms is not None and "sorryAx" not in binding_axioms
    if binding_axioms is not None and not binding_ok:
        diagnostics.append("binding elaborated with sorryAx (rejected by the kernel check)")
    return DeclarationExport(
        system=FormalSystem.LEAN4,
        declaration=full,
        kernel_version=kernel,
        source_file=source_file,
        source_sha256=source_sha256,
        spec_sha256=spec_sha256,
        source_accepted=source_ok,
        present=present,
        structural_type=structural,
        type_fingerprint=fingerprint(FormalSystem.LEAN4, structural) if structural else None,
        local_type_dependencies=tuple(record.get("local_type_deps", ())) if present else (),
        binding_accepted=binding_ok,
        axioms=lean_axioms(axioms_log, full),
        binding_axioms=binding_axioms,
        diagnostics=tuple(diagnostics),
    )


# ---------------------------------------------------------------- Rocq adapter


def rocq_binding_file(*, module: str, logical: str, name: str, spec: str, imports: str) -> str:
    """One generated Rocq file per declaration: export the kernel type, then
    bind it to the authorized statement.  A failed binding stops only this file."""

    full = f"{logical}.{module}.{name}"
    return "\n".join(
        [
            "(* MATH-INV-02F identity binding (generated). *)",
            imports.strip(),
            "Open Scope R_scope.",
            f"Require {logical}.{module}.",
            "Set Printing All.",
            "Set Printing Width 1000.",
            # ``Check @c``: with ``Check c`` Rocq inserts implicit arguments as
            # evars and prints the instantiated type (found by the first 02F
            # run, mutation F07b); ``@c`` prints the declared type, and is
            # byte-identical to ``Check c`` when there are no implicits.
            f'Redirect "{name}.check" Check @{full}.',
            "Unset Printing All.",
            f'Redirect "{name}.source-assumptions" Print Assumptions {full}.',
            f"Definition inv02f_spec : Prop := {spec}.",
            "Theorem inv02f_bind : inv02f_spec.",
            f"Proof. exact @{full}. Qed.",
            f'Redirect "{name}.binding-assumptions" Print Assumptions inv02f_bind.',
            "",
        ]
    )


def rocq_assumptions(text: str | None) -> tuple[str, ...] | None:
    """Parse one ``Print Assumptions`` block."""

    if text is None:
        return None
    if "Closed under the global context" in text:
        return ()
    if "Axioms:" not in text:
        return None
    names = []
    for line in text.split("Axioms:", 1)[1].splitlines():
        m = re.match(r"^([A-Za-z_][\w.']*)\s*(?::|$)", line)
        if m:
            names.append(m.group(1))
    return tuple(names)


def rocq_structural_type(check_out: str | None) -> str | None:
    """``Check @name`` output is ``name : type`` or ``@name : type`` (Rocq puts
    ``: type`` on its own indented line); whitespace is not significant in the
    printed form.  Output with inserted implicit arguments (``name ?x ?y : …``)
    is not a declaration type and yields ``None``."""

    if not check_out or not check_out.strip():
        return None
    text = collapse_ws(check_out)
    head, sep, body = text.partition(" : ")
    if not sep or " " in head:
        return None
    return body.strip() or None


def rocq_declaration_export(
    *,
    logical: str,
    module: str,
    name: str,
    source_file: str,
    source_sha256: str,
    spec_sha256: str,
    kernel_version: str | None,
    source_exit: int | None,
    binding_exit: int | None,
    check_out: str | None,
    source_assumptions: str | None,
    binding_assumptions: str | None,
) -> DeclarationExport:
    structural = rocq_structural_type(check_out)
    # Rocq prints a constant with the shortest qualification that is
    # unambiguous: the binding file only ``Require``s the module, so a constant
    # of the module under test appears as ``Module.c`` (or ``Logical.Module.c``).
    # Found by the 02F Coq probe: matching ``Logical.`` alone missed ``Fix.sq``.
    local = sorted(
        {
            f"{logical}.{module}.{m}"
            for m in re.findall(
                rf"(?<![\w.'])(?:{re.escape(logical)}\.)?{re.escape(module)}\.([\w']+)",
                structural or "",
            )
        }
        - {f"{logical}.{module}.{name}"}
    )
    return DeclarationExport(
        system=FormalSystem.ROCQ,
        declaration=f"{logical}.{module}.{name}",
        kernel_version=kernel_version,
        source_file=source_file,
        source_sha256=source_sha256,
        spec_sha256=spec_sha256,
        source_accepted=source_exit == 0,
        present=structural is not None,
        structural_type=structural,
        type_fingerprint=fingerprint(FormalSystem.ROCQ, structural) if structural else None,
        local_type_dependencies=tuple(local),
        binding_accepted=binding_exit == 0 and rocq_assumptions(binding_assumptions) is not None,
        axioms=rocq_assumptions(source_assumptions),
        binding_axioms=rocq_assumptions(binding_assumptions),
        diagnostics=() if source_exit == 0 else (f"source compile exit {source_exit}",),
    )


# ------------------------------------------------------------ statement specs


def lean_spec_from_source(text: str, name: str) -> str:
    """The statement of ``theorem name`` as ``∀ binders, type`` (or ``type``).

    Used only on the frozen, reviewed source revision to create the registry;
    never on the file under test.
    """

    m = re.search(rf"(?m)^theorem {re.escape(name)}\b", text)
    if not m:
        raise KeyError(name)
    i = m.end()
    depth = 0
    pairs = {"(": ")", "[": "]", "{": "}", "⟨": "⟩", "⦃": "⦄"}
    closers = set(pairs.values())
    colon = None
    while i < len(text):
        ch = text[i]
        if ch in pairs:
            depth += 1
        elif ch in closers:
            depth -= 1
        elif depth == 0 and ch == ":" and text[i + 1] == "=":
            break
        elif depth == 0 and ch == ":" and colon is None:
            colon = i
        i += 1
    if colon is None:
        raise ValueError(f"no type for {name}")
    binders = collapse_ws(text[m.end() : colon])
    body = collapse_ws(text[colon + 1 : i])
    return f"∀ {binders}, {body}" if binders else body


def rocq_spec_from_source(text: str, name: str) -> str:
    m = re.search(rf"(?ms)^Theorem {re.escape(name)}\s*:(.*?)\.\s*\n\s*Proof\.", text)
    if not m:
        raise KeyError(name)
    return collapse_ws(m.group(1))
