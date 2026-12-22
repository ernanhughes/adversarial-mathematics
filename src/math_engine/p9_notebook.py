"""Deterministic reader-facing notebook projection for P9.

Only two code cells are allowed by the shared notebook policy: one integrity
check and one recorded-summary printer. All mathematical evidence is rendered
from machine-generated records into inert Markdown.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Literal

from pydantic import model_validator

from math_engine.canonical import derived_id
from math_engine.cross_kernel import (
    P9Arm,
    P9ArmEvaluation,
    P9AssumptionComparison,
    P9CaseKind,
    P9CaseResult,
    P9ClaimSpec,
    P9ComparisonRecord,
    P9Corpus,
    P9DeclarationRecord,
    P9DefinitionMapRecord,
    P9Error,
    P9NegativeControlRecord,
    P9NotebookSpec,
    P9Plan,
    P9ValidationVector,
)
from math_engine.models import FrozenModel
from math_engine.notebook_policy import audit_code_cells
from math_engine.notebook_rendering import _fence, _safe_inline

DATA_FILE = "p9-notebook-data.json"


class P9NotebookProjection(FrozenModel):
    schema_version: Literal["math-p9-notebook-projection-v1"] = (
        "math-p9-notebook-projection-v1"
    )
    projection_id: str = ""
    classification: Literal[
        "cross-kernel-correspondence-projection-not-new-evidence"
    ] = "cross-kernel-correspondence-projection-not-new-evidence"
    plan_id: str
    claim: P9ClaimSpec
    corpus: P9Corpus
    declarations: tuple[P9DeclarationRecord, ...]
    definition_map: P9DefinitionMapRecord
    assumptions: tuple[P9AssumptionComparison, ...]
    comparison: P9ComparisonRecord
    case_results: tuple[P9CaseResult, ...]
    arm_evaluation: P9ArmEvaluation
    negative_controls: P9NegativeControlRecord
    vector: P9ValidationVector
    source_manifest_id: str
    limitations: tuple[str, ...]

    @model_validator(mode="after")
    def _closure(self) -> P9NotebookProjection:
        expected = self.semantic_id
        if self.projection_id and self.projection_id != expected:
            raise ValueError("projection_id does not match semantic identity")
        object.__setattr__(self, "projection_id", expected)
        if self.comparison.claim_id != self.claim.claim_id:
            raise ValueError("projection claim mismatch")
        if self.comparison.corpus_id != self.corpus.corpus_id:
            raise ValueError("projection corpus mismatch")
        if self.vector.claim_spec_id != self.claim.claim_spec_id:
            raise ValueError("projection vector claim mismatch")
        if self.vector.corpus_id != self.corpus.corpus_id:
            raise ValueError("projection vector corpus mismatch")
        declaration_ids = {item.declaration_id for item in self.declarations}
        for case in self.case_results:
            if case.lean_declaration_id not in declaration_ids:
                raise ValueError("projection is missing a Lean declaration")
            if case.rocq_declaration_id not in declaration_ids:
                raise ValueError("projection is missing a Rocq declaration")
        if set(item.case_id for item in self.case_results) != set(
            item.case_id for item in self.corpus.cases
        ):
            raise ValueError("projection case coverage does not match the corpus")
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"projection_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p9-notebook-projection", self.semantic_payload())


@dataclass(frozen=True)
class RenderedP9Notebook:
    notebook: object
    source_bytes: bytes
    data_bytes: bytes
    data_sha256: str
    cell_roles: tuple[tuple[str, str], ...]


def projection_bytes(projection: P9NotebookProjection) -> bytes:
    return (
        json.dumps(
            projection.model_dump(mode="json"),
            sort_keys=True,
            indent=2,
            ensure_ascii=False,
        )
        + "\n"
    ).encode("utf-8")


def _table(headers: tuple[str, ...], rows: list[tuple[str, ...]]) -> str:
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        lines.append("| " + " | ".join(_safe_inline(item) for item in row) + " |")
    return "\n".join(lines)


def _primary(projection: P9NotebookProjection) -> P9CaseResult:
    return next(
        item for item in projection.case_results if item.kind is P9CaseKind.POSITIVE
    )


def _primary_assumptions(projection: P9NotebookProjection) -> P9AssumptionComparison:
    primary = _primary(projection)
    return next(
        item
        for item in projection.assumptions
        if item.case_id == primary.case_id
    )


def _declaration(
    projection: P9NotebookProjection, declaration_id: str
) -> P9DeclarationRecord:
    return next(
        item for item in projection.declarations if item.declaration_id == declaration_id
    )


def _title(plan: P9NotebookSpec, projection: P9NotebookProjection) -> str:
    return "\n".join(
        [
            f"# {_safe_inline(plan.title)}",
            "",
            f"**Investigation:** `{projection.vector.claim_id}`  ",
            f"**Projection:** `{projection.projection_id}`  ",
            f"**Correspondence qualification:** "
            f"`{projection.vector.correspondence_qualification}`",
        ]
    )


def _reading_guide() -> str:
    return "\n".join(
        [
            "## How to read this notebook",
            "",
            "The notebook is a reader-facing projection of machine-generated P9 "
            "records. It does not execute Lean, Rocq, a solver, a shell, or a "
            "network operation. The two engine-owned code cells verify the "
            "adjacent data snapshot and print recorded values only.",
            "",
            "The evidence layers are deliberately separate:",
            "",
            "1. source availability and SHA-256 identity;",
            "2. parsing into a restricted shared statement representation;",
            "3. actual Lean and Rocq kernel acceptance;",
            "4. explicit and kernel-level assumption inventories;",
            "5. statement-structure comparison;",
            "6. definition mapping;",
            "7. formal implication or equivalence evidence;",
            "8. informal mathematical interpretation;",
            "9. historical correspondence.",
            "",
            "A result at one layer never silently upgrades another.",
        ]
    )


def _integrity_source(projection: P9NotebookProjection) -> str:
    primary = _primary(projection)
    return (
        "from pathlib import Path\n"
        "from math_engine.p9_notebook import P9NotebookProjection\n\n"
        f"EXPECTED_PROJECTION_ID = {projection.projection_id!r}\n"
        f"EXPECTED_PLAN_ID = {projection.plan_id!r}\n"
        f"EXPECTED_CLAIM_ID = {projection.claim.claim_spec_id!r}\n"
        f"EXPECTED_CORPUS_ID = {projection.corpus.corpus_id!r}\n"
        f"EXPECTED_VECTOR_ID = {projection.vector.vector_id!r}\n"
        f"EXPECTED_PRIMARY_CASE = {primary.case_id!r}\n"
        f"raw = Path({DATA_FILE!r}).read_bytes()\n"
        "projection = P9NotebookProjection.model_validate_json(raw)\n"
        "if projection.projection_id != EXPECTED_PROJECTION_ID:\n"
        "    raise ValueError('P9 projection identity mismatch')\n"
        "if projection.plan_id != EXPECTED_PLAN_ID:\n"
        "    raise ValueError('P9 plan identity mismatch')\n"
        "if projection.claim.claim_spec_id != EXPECTED_CLAIM_ID:\n"
        "    raise ValueError('P9 claim identity mismatch')\n"
        "if projection.corpus.corpus_id != EXPECTED_CORPUS_ID:\n"
        "    raise ValueError('P9 corpus identity mismatch')\n"
        "if projection.vector.vector_id != EXPECTED_VECTOR_ID:\n"
        "    raise ValueError('P9 vector identity mismatch')\n"
        "if not any(item.case_id == EXPECTED_PRIMARY_CASE for item in projection.case_results):\n"
        "    raise ValueError('P9 primary case is missing')\n"
        "print('integrity: verified')\n"
        "print(f'projection: {projection.projection_id}')\n"
        "print(f'claim: {projection.claim.claim_id}')\n"
        "print(f'cases: {len(projection.case_results)}')\n"
    )


def _summary_source() -> str:
    return (
        "for result in projection.case_results:\n"
        "    d_arm = next(\n"
        "        item for item in result.arm_results\n"
        "        if item.arm.value == 'D_assumptions'\n"
        "    )\n"
        "    print(\n"
        "        f'{result.case_id} | {result.kind.value} | '\n"
        "        f'{result.classification.value} | D={d_arm.outcome.value}'\n"
        "    )\n"
        "print(f'negative-controls: {projection.negative_controls.status}')\n"
        "print(f'cross-kernel: {projection.vector.cross_kernel_correspondence.value}')\n"
        "print(f'formal-equivalence: {projection.vector.formal_equivalence_status}')\n"
        "print(f'historical-correspondence: {projection.vector.historical_correspondence}')\n"
    )


def _claim_markdown(projection: P9NotebookProjection) -> str:
    claim = projection.claim
    binders = _table(
        ("Variable", "Domain"),
        [(item.name, item.domain) for item in claim.binders],
    )
    hypotheses = _table(
        ("ID", "Kind", "Statement"),
        [
            (item.hypothesis_id, item.kind, item.statement)
            for item in claim.hypotheses
        ],
    )
    return "\n".join(
        [
            "## 1. The intended mathematical claim",
            "",
            f"**Claim:** `{claim.claim_id}@{claim.version}`",
            "",
            _safe_inline(claim.human_statement),
            "",
            "### Binders",
            "",
            binders,
            "",
            "### Assumptions and conventions",
            "",
            hypotheses,
            "",
            "### Conclusion as recorded",
            "",
            _fence(claim.conclusion, "text"),
            "",
            "### Provenance",
            "",
            *[f"- {_safe_inline(item)}" for item in claim.provenance],
            "",
            "The claim specification is project-authored. It is not accepted as "
            "the source of truth merely because the same engineer wrote both the "
            "claim and the formal statements; its provenance and limitations are "
            "part of the record.",
        ]
    )


def _statement_markdown(projection: P9NotebookProjection) -> str:
    primary = _primary(projection)
    lean = _declaration(projection, primary.lean_declaration_id)
    rocq = _declaration(projection, primary.rocq_declaration_id)
    return "\n".join(
        [
            "## 2. The two formal statements",
            "",
            "### Lean 4 declaration",
            "",
            f"- Fully qualified name: `{lean.name}`",
            f"- Module: `{lean.module}`",
            f"- Source: `{lean.source_path}`",
            f"- Toolchain reported: `{lean.tool_version}`",
            f"- Kernel accepted: `{lean.kernel_accepted}`",
            f"- Axiom inventory: `{', '.join(lean.axioms) or 'none'}`",
            "",
            _fence(lean.kernel_signature, "text"),
            "",
            "### Rocq declaration",
            "",
            f"- Fully qualified name: `{rocq.name}`",
            f"- Module: `{rocq.module}`",
            f"- Source: `{rocq.source_path}`",
            f"- Toolchain reported: `{rocq.tool_version}`",
            f"- Kernel accepted: `{rocq.kernel_accepted}`",
            f"- Assumption inventory: `{', '.join(rocq.axioms) or 'none'}`",
            "",
            _fence(rocq.kernel_signature, "text"),
            "",
            "These are kernel-elaborated types, not handwritten copies. Their "
            "printed forms are not treated as a proof of equivalence.",
        ]
    )


def _assumption_markdown(projection: P9NotebookProjection) -> str:
    comparison = _primary_assumptions(projection)
    rows = [
        (
            "kernel axioms",
            ", ".join(comparison.lean.kernel_axioms),
            ", ".join(comparison.rocq.kernel_axioms),
        ),
        (
            "unexpected axioms",
            ", ".join(comparison.lean.unexpected_axioms) or "none",
            ", ".join(comparison.rocq.unexpected_axioms) or "none",
        ),
        (
            "placeholders",
            ", ".join(comparison.lean.placeholders) or "none",
            ", ".join(comparison.rocq.placeholders) or "none",
        ),
        (
            "explicit hypotheses",
            str(len(comparison.lean.explicit_hypotheses)),
            str(len(comparison.rocq.explicit_hypotheses)),
        ),
        (
            "status",
            comparison.lean.status.value,
            comparison.rocq.status.value,
        ),
    ]
    return "\n".join(
        [
            "## 3. Assumptions",
            "",
            _table(("Dimension", "Lean 4", "Rocq"), rows),
            "",
            f"Explicit hypotheses match: `{comparison.explicit_hypotheses_match}`  ",
            f"Claim-baseline closure: `{comparison.baseline_match}`  ",
            f"Overall assumption comparison: `{comparison.overall_status.value}`",
            "",
            "### System-specific trust notes",
            "",
            *[f"- {_safe_inline(item)}" for item in comparison.system_difference_notes],
            "",
            "The Lean and Rocq axiom names are not translated into one another. "
            "Different names are recorded as different system-level trust "
            "assumptions, not as identical principles.",
        ]
    )


def _mapping_markdown(projection: P9NotebookProjection) -> str:
    rows = [
        (
            item.mapping_id,
            item.concept,
            item.lean_definition,
            item.rocq_definition,
            item.status.value,
        )
        for item in projection.definition_map.items
    ]
    unresolved = [
        diff
        for item in projection.definition_map.items
        for diff in item.unresolved_differences
    ]
    return "\n".join(
        [
            "## 4. Definition correspondence",
            "",
            _table(
                ("Mapping", "Concept", "Lean 4", "Rocq", "Status"),
                rows,
            ),
            "",
            f"Overall mapping status: "
            f"`{projection.definition_map.overall_status.value}`",
            "",
            "### Unresolved differences",
            "",
            *([f"- {_safe_inline(item)}" for item in unresolved] or ["- None recorded."]),
            "",
            "A mapping records intended structural roles. It is not a formal "
            "translation certificate and does not prove that the two real-number "
            "constructions are model-equivalent.",
        ]
    )


def _positive_markdown(projection: P9NotebookProjection) -> str:
    rows = []
    for result in projection.case_results:
        if result.kind is not P9CaseKind.POSITIVE:
            continue
        rows.append(
            (
                result.case_id,
                result.classification.value,
                result.evidence_level.value,
                result.formal_equivalence,
                str(result.expectation_met),
            )
        )
    primary = _primary(projection)
    return "\n".join(
        [
            "## 5. Positive correspondence cases",
            "",
            _table(
                (
                    "Case",
                    "Classification",
                    "Strongest evidence layer",
                    "Formal equivalence",
                    "Expected",
                ),
                rows,
            ),
            "",
            f"Primary case: `{primary.case_id}`",
            "",
            "### What is supported",
            "",
            "- Both kernels accept independently authored declarations.",
            "- Their restricted normalised statements are alpha-equivalent.",
            "- Their explicit hypothesis inventories match.",
            "- Required definitions are mapped at the documented structural level.",
            "",
            "### What is not supported",
            "",
            *[f"- {_safe_inline(item)}" for item in primary.unresolved_obligations],
            "",
            "The strongest classification is `structurally_consistent`. It is not "
            "`same_formal_statement` and not `equivalent_under_mapping`, because "
            "no checked cross-kernel translation certificate exists.",
        ]
    )


def _negative_markdown(projection: P9NotebookProjection) -> str:
    rows = []
    for result in projection.case_results:
        if result.kind is not P9CaseKind.NEGATIVE:
            continue
        arms = {item.arm: item for item in result.arm_results}
        rows.append(
            (
                result.case_id,
                str(result.lean_kernel_accepted and result.rocq_kernel_accepted),
                arms[P9Arm.A_IDENTIFIER].outcome.value,
                arms[P9Arm.B_PRETTY_PRINT].outcome.value,
                arms[P9Arm.C_STRUCTURE].outcome.value,
                arms[P9Arm.D_ASSUMPTIONS].outcome.value,
                ", ".join(result.reason_codes),
            )
        )
    return "\n".join(
        [
            "## 6. Seeded negative controls",
            "",
            "Each negative control pairs one intended declaration with one altered "
            "declaration. Both declarations are accepted by their respective "
            "kernels. The comparison engine does not see the mutation label or the "
            "expected classification.",
            "",
            _table(
                (
                    "Case",
                    "Both kernels accept",
                    "A names",
                    "B text",
                    "C structure",
                    "D assumptions",
                    "Reasons",
                ),
                rows,
            ),
            "",
            "A and B are deliberately simple baselines: identifier matching and "
            "pretty-print similarity. A false-accepts the same-name mutation; B "
            "false-accepts several nearly identical or identical-text mutations. "
            "C detects structural changes but cannot see an extra custom axiom. D "
            "detects all seeded mismatches because it compares assumptions as well "
            "as structure.",
            "",
            f"Negative-control status: `{projection.negative_controls.status}`; "
            f"detected by D: `{len(projection.negative_controls.detected_case_ids)}` "
            f"of `{len(projection.negative_controls.negative_case_ids)}`.",
        ]
    )


def _baseline_markdown(projection: P9NotebookProjection) -> str:
    rows = [
        (
            item.arm.value,
            str(item.true_mismatch_detection),
            str(item.false_acceptance),
            str(item.false_rejection),
            str(item.inconclusive),
            str(item.coverage),
        )
        for item in projection.arm_evaluation.metrics
    ]
    return "\n".join(
        [
            "## 7. Comparison baselines",
            "",
            _table(
                (
                    "Arm",
                    "Mismatches detected",
                    "False acceptance",
                    "False rejection",
                    "Inconclusive",
                    "Coverage",
                ),
                rows,
            ),
            "",
            "The corpus has two positive cases and seven scored negative controls. "
            "Arm E is not credited: no cross-kernel equivalence certificate exists. "
            "Runtime is recorded in the machine evidence and excluded from the "
            "semantic notebook identity.",
            "",
            "The important failure is false acceptance of a non-corresponding "
            "statement. D has zero false acceptance and zero false rejection on "
            "this seeded corpus; that is evidence about this corpus, not a "
            "completeness proof.",
        ]
    )


def _unresolved_markdown(projection: P9NotebookProjection) -> str:
    return "\n".join(
        [
            "## 8. What has been established",
            "",
            "- Engineering qualification: the extraction, comparison, notebook, "
            "archive, and verification paths operate on actual declarations.",
            "- Kernel qualification: the selected Lean and Rocq declarations are "
            "accepted by their pinned kernels.",
            "- Statement qualification: the restricted normalised statements and "
            "explicit hypotheses are extracted and compared.",
            "- Correspondence qualification: `structurally_consistent` under a "
            "documented mapping.",
            "- Adversarial qualification: at least one seeded mismatch is accepted "
            "by both kernels and detected by the same comparison path.",
            "",
            "## 9. What has not been established",
            "",
            *[f"- {_safe_inline(item)}" for item in projection.vector.limitations],
            "",
            "## 10. Prohibited inferences",
            "",
            *[f"- {_safe_inline(item)}" for item in projection.vector.prohibited_conclusions],
            "",
            "The scientific interpretation is bounded: structural correspondence "
            "is supported; formal cross-kernel equivalence is not established; "
            "historical correspondence is not evaluated.",
        ]
    )


def _provenance_markdown(projection: P9NotebookProjection) -> str:
    return "\n".join(
        [
            "## 11. Provenance",
            "",
            f"- Plan: `{projection.plan_id}`",
            f"- Claim specification: `{projection.claim.claim_spec_id}`",
            f"- Corpus/protocol: `{projection.corpus.corpus_id}`",
            f"- Source manifest: `{projection.source_manifest_id}`",
            f"- Comparison: `{projection.comparison.comparison_id}`",
            f"- Arm evaluation: `{projection.arm_evaluation.evaluation_id}`",
            f"- Negative controls: `{projection.negative_controls.record_id}`",
            f"- Validation vector: `{projection.vector.vector_id}`",
            f"- Projection: `{projection.projection_id}`",
            "",
            "The P9 archive is generated from committed plans and pinned sources. "
            "Historical P6, P7, and P8 artifacts are protected by recorded "
            "SHA-256 hashes and are not rewritten by P9.",
        ]
    )


def render_p9_notebook(
    plan: P9Plan, projection: P9NotebookProjection
) -> RenderedP9Notebook:
    try:
        import nbformat
        from nbformat.v4 import new_code_cell, new_markdown_cell, new_notebook
    except ImportError as exc:  # pragma: no cover
        raise P9Error(
            "notebook tooling is unavailable; install the notebook dependency group"
        ) from exc

    data = projection_bytes(projection)
    data_sha256 = hashlib.sha256(data).hexdigest()
    cells = []
    roles: list[tuple[str, str]] = []

    def markdown(source: str, role: str) -> None:
        cell_id = f"p9-{len(cells) + 1:04d}"
        cells.append(new_markdown_cell(source=source, id=cell_id))
        roles.append((cell_id, role))

    def code(source: str, role: str) -> None:
        cell_id = f"p9-{len(cells) + 1:04d}"
        cell = new_code_cell(source=source, id=cell_id)
        cell.execution_count = None
        cell.outputs = []
        cell.metadata["p4_role"] = role
        cells.append(cell)
        roles.append((cell_id, role))

    markdown(_title(plan.notebook, projection), "title")
    markdown(_reading_guide(), "reading_guide")
    markdown(
        "## Integrity verification\n\nThe next engine-owned cell verifies the "
        "adjacent P9 data snapshot and identities. It reads a local JSON file and "
        "does not execute a solver, proof, shell, or network operation.",
        "integrity_intro",
    )
    code(_integrity_source(projection), "integrity")
    markdown(_claim_markdown(projection), "claim")
    markdown(_statement_markdown(projection), "statements")
    markdown(_assumption_markdown(projection), "assumptions")
    markdown(_mapping_markdown(projection), "mappings")
    markdown(_positive_markdown(projection), "positive")
    markdown(_negative_markdown(projection), "negative")
    markdown(_baseline_markdown(projection), "baselines")
    markdown(_unresolved_markdown(projection), "unresolved")
    markdown(_provenance_markdown(projection), "provenance")
    markdown(
        "## 12. Recorded summary\n\nThe next cell prints recorded values only.",
        "summary_intro",
    )
    code(_summary_source(), "summary")

    notebook = new_notebook(
        cells=cells,
        metadata={
            "kernelspec": {
                "display_name": "Python 3",
                "language": "python",
                "name": "python3",
            },
            "language_info": {"name": "python"},
        },
    )
    notebook.nbformat = 4
    notebook.nbformat_minor = 5
    errors = audit_code_cells(notebook)
    if errors:
        raise P9Error("; ".join(errors))
    return RenderedP9Notebook(
        notebook=notebook,
        source_bytes=nbformat.writes(notebook, version=4).encode("utf-8"),
        data_bytes=data,
        data_sha256=data_sha256,
        cell_roles=tuple(roles),
    )


__all__ = [
    "DATA_FILE",
    "P9NotebookProjection",
    "RenderedP9Notebook",
    "projection_bytes",
    "render_p9_notebook",
]
