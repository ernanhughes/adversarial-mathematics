"""Formal-evidence attachment gate for investigation findings (MATH-INV-02F).

``InvestigationFinding.derived_support`` reports *formally supported* as soon
as any kernel support item is present (the approved 02C model).  That is a
statement about which tools were involved, not about whether the kernel
evidence proves the finding's claims.  This module is the boundary that must
be passed before kernel evidence may be attached to a finding, and it is the
check by which an existing formal label is requalified.

A finding's formal support is AUTHORIZED only if all of the following hold.

* **Scope.**  The finding's scope key (kind, statement, scope text,
  reconstruction revision, steps, readings, non-kernel claims) matches an
  approved scope binding, which records why the statement asserts no more
  than its claims.  An added narrative sentence changes the key.
* **Every constituent claim** is either a kernel claim of the current
  registry, an exactly registered control (id, version and fingerprint) that
  the scope binding names, or a computational claim with an *active*
  correspondence entry: same id, version and fingerprint, status CLOSED, and
  approved by the user or a human reviewer.  No identifier pattern grants an
  exemption.
* **Hypothesis closure.**  Every explicit hypothesis of every theorem the
  entry uses has a recorded origin: a premise of the claim, a member of the
  premise stated in the claim itself, a registered definition, a
  listed bridge, another theorem of the same entry, or an interpretive
  assumption that the finding itself exposes.  A hypothesis established only
  computationally blocks the formal upgrade.  Bridges' own hypotheses are
  checked the same way.
* **Polarity.**  An entry that *refutes* its claim (the kernel states the
  negation) requires the finding's non-kernel support for that claim to
  refute it as well, and an entry that establishes its claim requires that
  none of it refutes the claim.  A kernel proof of a negation can never be
  presented as support for the claim itself.
* **Evidence.**  In at least one kernel, every theorem and bridge of the
  entry has evidence in the finding's support that was accepted under the
  identity contract (FORMALLY_VERIFIED, identity outcome ``accept``, current
  registry version, bound claim id/version/fingerprint, run and image
  recorded).  Evidence from another kernel cannot complete the set.  Every
  kernel item the finding carries must be required by one of its claims.

Defects make the verdict BLOCKED; with no defects but a missing approval it
is PENDING_APPROVAL.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Literal

from math_engine.findings import ClaimRef, InvestigationFinding, SupportKind
from math_engine.formal_identity import TheoremAuthorization
from math_engine.models import Claim, EvidenceResult, EvidenceStatus, FrozenModel


class Approval(FrozenModel):
    approved_by_kind: Literal["user", "human", "ai"]
    approver: str
    reference: str
    approved_at: str | None = None

    @property
    def qualifies(self) -> bool:
        return self.approved_by_kind in {"user", "human"}


class OriginKind(StrEnum):
    PREMISE = "premise"  # an assumption of the computational claim
    STATED_PREMISE = (
        "stated_premise"  # stated in the claim itself (an antecedent, or a member of its UNSAT set)
    )
    DEFINITION = "definition"  # a registered definition (event ledger, alpha, separation)
    BRIDGE = "bridge"  # a listed bridge theorem
    DERIVED_KERNEL = "derived_kernel"  # the conclusion of another theorem of the same entry
    DERIVED_COMPUTATIONAL = "derived_computational"  # established only by computation
    INTERPRETIVE = "interpretive"  # a source reading; never a proved premise


class HypothesisOrigin(FrozenModel):
    hypothesis: str
    origin: OriginKind
    reference: str
    note: str = ""


class TheoremUse(FrozenModel):
    theorem: str  # "group:name"
    origins: tuple[HypothesisOrigin, ...]


class CorrespondenceEntry(FrozenModel):
    entry_id: str
    revision: str
    claim: ClaimRef
    uses: tuple[TheoremUse, ...]
    bridges: tuple[str, ...] = ()
    derivation: str
    status: Literal["CLOSED", "PARTIALLY_CLOSED", "OPEN", "DISPUTED"]
    polarity: Literal["establishes", "refutes"] = (
        "establishes"  # does the kernel statement establish the claim or its negation
    )
    gap: str = ""
    approval: Approval | None = None
    supersedes: str | None = None

    @property
    def approved(self) -> bool:
        return self.approval is not None and self.approval.qualifies


class ControlRegistration(FrozenModel):
    claim: ClaimRef
    role: str
    approval: Approval | None = None


class FindingScope(FrozenModel):
    scope_id: str
    scope_key: str
    statement: str
    claims: tuple[ClaimRef, ...]
    controls: tuple[ClaimRef, ...] = ()
    interpretive: tuple[str, ...] = ()
    justification: str
    approval: Approval | None = None


class AttachmentVerdict(StrEnum):
    AUTHORIZED = "authorized"
    PENDING_APPROVAL = "pending_approval"
    BLOCKED = "blocked"


class AttachmentCheck(FrozenModel):
    verdict: AttachmentVerdict
    defects: tuple[str, ...]
    pending: tuple[str, ...]
    covered: Mapping[str, tuple[str, ...]]  # claim id -> kernels with complete evidence
    required_evidence: tuple[str, ...]


@dataclass(frozen=True)
class AttachmentContext:
    registry: Mapping[str, Mapping[str, TheoremAuthorization]]  # "group:name" -> system -> auth
    registry_version: str
    correspondence: Mapping[str, CorrespondenceEntry]  # computational claim id -> entry
    definitions: Mapping[str, str]
    bridge_origins: Mapping[str, tuple[HypothesisOrigin, ...]]
    controls: Mapping[str, ControlRegistration]  # "id@version" -> registration
    scopes: Mapping[str, FindingScope]  # scope key -> binding
    claims: Mapping[str, Claim]  # "id@version"
    evidence: Mapping[str, EvidenceResult]
    kernel_claims: Mapping[str, ClaimRef] = field(default_factory=dict)  # registry claim id -> ref

    @property
    def kernel_claim_ids(self) -> frozenset[str]:
        return frozenset(self.kernel_claims)


def _norm(text: str) -> str:
    return "".join(text.split())


def scope_payload(finding: InvestigationFinding, kernel_claim_ids: frozenset[str]) -> dict:
    return {
        "investigation_id": finding.investigation_id,
        "kind": finding.kind.value,
        "statement": finding.statement,
        "scope": finding.scope,
        "reconstruction": [
            finding.reconstruction.reconstruction_id,
            finding.reconstruction.revision,
        ],
        "steps": sorted(s.step_id for s in finding.steps),
        "interpretation_ids": sorted(finding.interpretation_ids),
        "claims": sorted(
            f"{r.claim_id}@{r.claim_version}#{r.claim_fingerprint}"
            for r in finding.claims
            if r.claim_id not in kernel_claim_ids
        ),
    }


def scope_key(finding: InvestigationFinding, kernel_claim_ids: frozenset[str]) -> str:
    text = json.dumps(scope_payload(finding, kernel_claim_ids), sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def hypothesis_names(auth: TheoremAuthorization) -> tuple[str, ...]:
    """Binder names of the explicit hypotheses (Lean) or positional names h1.. (Rocq)."""

    if auth.system.value == "lean4":
        return tuple(h.split(" : ", 1)[0].strip() for h in auth.explicit_hypotheses)
    return tuple(f"h{i + 1}" for i in range(len(auth.explicit_hypotheses)))


def _check_origins(
    where: str,
    origins: Sequence[HypothesisOrigin],
    expected: Sequence[str],
    entry: CorrespondenceEntry | None,
    claim: Claim | None,
    finding: InvestigationFinding,
    ctx: AttachmentContext,
) -> list[str]:
    defects = []
    given = [o.hypothesis for o in origins]
    missing = [h for h in expected if h not in given]
    extra = [h for h in given if h not in expected]
    if missing:
        defects.append(f"{where}: hypotheses without a recorded origin {missing}")
    if extra:
        defects.append(f"{where}: origins for hypotheses the theorem does not have {extra}")
    exposed = set(finding.interpretation_ids)
    for o in origins:
        ref = o.reference
        if o.origin is OriginKind.DERIVED_COMPUTATIONAL:
            defects.append(
                f"{where}: hypothesis {o.hypothesis} is established only computationally"
            )
        elif o.origin is OriginKind.PREMISE:
            if claim is not None and ref not in {a.assumption_id for a in claim.assumptions}:
                defects.append(
                    f"{where}: {o.hypothesis} cites premise {ref!r}, not an assumption of the claim"
                )
        elif o.origin is OriginKind.STATED_PREMISE:
            if claim is None or _norm(ref) not in _norm(claim.canonical_formulation):
                defects.append(f"{where}: {o.hypothesis} cites {ref!r}, not stated in the claim")
        elif o.origin is OriginKind.DEFINITION:
            if ref not in ctx.definitions:
                defects.append(f"{where}: {o.hypothesis} cites unregistered definition {ref!r}")
        elif o.origin is OriginKind.BRIDGE:
            if entry is None or ref not in entry.bridges:
                defects.append(
                    f"{where}: {o.hypothesis} cites bridge {ref!r} not listed by the entry"
                )
        elif o.origin is OriginKind.DERIVED_KERNEL:
            if entry is None or ref not in {u.theorem for u in entry.uses} or where.endswith(ref):
                defects.append(
                    f"{where}: {o.hypothesis} cites {ref!r}, not another theorem of the entry"
                )
        elif (
            o.origin is OriginKind.INTERPRETIVE
            and ref not in exposed
            and not any(ref in lim for lim in finding.limitations)
            and ref not in finding.statement
        ):
            defects.append(
                f"{where}: interpretive assumption {ref!r} is not exposed by the finding"
            )
    return defects


def _authorized_result(
    result: EvidenceResult | None, auth: TheoremAuthorization, ctx: AttachmentContext
) -> str | None:
    """None if ``result`` is acceptable evidence for ``auth``; else the reason."""

    if result is None:
        return "missing"
    if result.status is not EvidenceStatus.FORMALLY_VERIFIED:
        return f"status {result.status.value}"
    if result.inputs.get("authorization_id") != auth.authorization_id:
        return "not produced under this identity authorization"
    if result.inputs.get("registry_version") != ctx.registry_version:
        return "stale registry version"
    if (result.claim_id, result.claim_version, result.claim_fingerprint) != (
        auth.claim_id,
        auth.claim_version,
        auth.claim_fingerprint,
    ):
        return "claim binding differs from the registry"
    if result.outputs.get("identity_outcome") != "accept":
        return f"identity outcome {result.outputs.get('identity_outcome')}"
    if not result.inputs.get("run_id") or not result.inputs.get("image_id"):
        return "execution identity missing"
    return None


def check_formal_attachment(
    finding: InvestigationFinding, ctx: AttachmentContext
) -> AttachmentCheck:
    defects: list[str] = []
    pending: list[str] = []
    kernel_items = [s for s in finding.support if s.support_kind is SupportKind.KERNEL]
    carried = {s.support_id for s in kernel_items}
    if not kernel_items:
        defects.append("no kernel evidence")
    key = scope_key(finding, ctx.kernel_claim_ids)
    scope = ctx.scopes.get(key)
    if scope is None:
        defects.append(
            "finding scope is not bound (statement, readings or claims are not the reviewed ones)"
        )
    elif not (scope.approval and scope.approval.qualifies):
        pending.append(f"scope {scope.scope_id} awaits user or human approval")
    required: set[str] = set()
    covered: dict[str, tuple[str, ...]] = {}
    for ref in finding.claims:
        if ref.claim_id in ctx.kernel_claims:
            if ctx.kernel_claims[ref.claim_id] != ref:
                defects.append(f"{ref.key}: kernel claim is not the current registry version")
            continue
        control = ctx.controls.get(ref.key)
        if control is not None:
            if control.claim != ref:
                defects.append(f"{ref.key}: control fingerprint differs from its registration")
            elif scope is not None and ref not in scope.controls:
                defects.append(f"{ref.key}: registered control not named by the finding's scope")
            elif not (control.approval and control.approval.qualifies):
                pending.append(f"control {ref.key} awaits approval")
            continue
        claim = ctx.claims.get(ref.key)
        if claim is None or claim.fingerprint != ref.claim_fingerprint:
            defects.append(f"{ref.key}: claim version or fingerprint does not resolve")
            continue
        entry = ctx.correspondence.get(ref.claim_id)
        if entry is None:
            defects.append(f"{ref.claim_id}: no correspondence entry")
            continue
        if entry.claim != ref:
            defects.append(
                f"{ref.claim_id}: correspondence {entry.entry_id} is for another version "
                "or fingerprint"
            )
            continue
        if entry.status != "CLOSED":
            defects.append(f"{ref.claim_id}: correspondence {entry.entry_id} is {entry.status}")
            continue
        if not entry.uses:
            defects.append(f"{ref.claim_id}: correspondence {entry.entry_id} names no theorem")
            continue
        if not entry.approved:
            pending.append(f"correspondence {entry.entry_id} awaits user or human approval")
        others = [
            s.outcome.value
            for s in finding.support
            if s.support_kind is not SupportKind.KERNEL
            and s.claim is not None
            and s.claim.claim_id == ref.claim_id
        ]
        if entry.polarity == "refutes" and ("refutes" not in others or "establishes" in others):
            defects.append(
                f"{ref.claim_id}: entry refutes the claim but the finding's other support "
                f"{others} does not refute it"
            )
        if entry.polarity == "establishes" and "refutes" in others:
            defects.append(
                f"{ref.claim_id}: entry establishes the claim but the finding's other "
                "support refutes it"
            )
        theorems = [u.theorem for u in entry.uses] + list(entry.bridges)
        for use in entry.uses:
            auths = ctx.registry.get(use.theorem, {})
            if not auths:
                defects.append(f"{entry.entry_id}: {use.theorem} has no registry authorization")
                continue
            names = hypothesis_names(auths.get("lean4") or next(iter(auths.values())))
            defects += _check_origins(
                f"{entry.entry_id} {use.theorem}", use.origins, names, entry, claim, finding, ctx
            )
        for bridge in entry.bridges:
            auths = ctx.registry.get(bridge, {})
            if not auths:
                defects.append(f"{entry.entry_id}: bridge {bridge} has no registry authorization")
                continue
            names = hypothesis_names(auths.get("lean4") or next(iter(auths.values())))
            defects += _check_origins(
                f"{entry.entry_id} bridge {bridge}",
                ctx.bridge_origins.get(bridge, ()),
                names,
                entry,
                claim,
                finding,
                ctx,
            )
        systems, why = [], []
        for system in ("lean4", "rocq"):
            ids, ok = [], True
            for theorem in theorems:
                auth = ctx.registry.get(theorem, {}).get(system)
                if auth is None:
                    ok = False
                    why.append(f"{system} {theorem}: no registry authorization")
                    break
                verdicts = {
                    s.support_id: _authorized_result(ctx.evidence.get(s.support_id), auth, ctx)
                    for s in kernel_items
                }
                match = [sid for sid, reason in verdicts.items() if reason is None]
                if not match:
                    ok = False
                    near = {
                        sid: reason
                        for sid, reason in verdicts.items()
                        if (r := ctx.evidence.get(sid)) is not None
                        and r.system == system
                        and r.claim_id
                        in {auth.claim_id, *(c.claim_id for c in ctx.kernel_claims.values())}
                    }
                    why.append(
                        f"{system} {theorem}: "
                        + ("; ".join(f"{k}: {v}" for k, v in near.items()) or "no evidence")
                    )
                    break
                ids.append(match[0])
            if ok:
                systems.append(system)
                required.update(ids)
        covered[ref.claim_id] = tuple(systems)
        if not systems:
            defects.append(
                f"{ref.claim_id}: no single kernel has identity-authorized evidence for every "
                f"theorem and bridge of {entry.entry_id} in the finding's support "
                f"({' | '.join(why)})"
            )
    for item in kernel_items:
        if item.support_id not in required:
            result = ctx.evidence.get(item.support_id)
            reason = "not required by any claim of the finding"
            if result is None:
                reason = "does not resolve"
            elif "authorization_id" not in result.inputs:
                reason = "has no identity authorization (pre-02F ingestion)"
            defects.append(f"kernel evidence {item.support_id} {reason}")
    del carried
    verdict = (
        AttachmentVerdict.BLOCKED
        if defects
        else AttachmentVerdict.PENDING_APPROVAL
        if pending
        else AttachmentVerdict.AUTHORIZED
    )
    return AttachmentCheck(
        verdict=verdict,
        defects=tuple(defects),
        pending=tuple(dict.fromkeys(pending)),
        covered=covered,
        required_evidence=tuple(sorted(required)),
    )
