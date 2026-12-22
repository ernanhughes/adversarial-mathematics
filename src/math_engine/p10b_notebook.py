"""Deterministic reader-facing notebook for P10-B certificates."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Literal

from pydantic import model_validator

from math_engine.canonical import derived_id
from math_engine.models import FrozenModel
from math_engine.notebook_policy import audit_code_cells
from math_engine.notebook_rendering import _fence, _safe_inline
from math_engine.p10b import (
    P10BCertificate,
    P10BControl,
    P10BCorpus,
    P10BInterpretation,
    P10BPlan,
    P10BSharedSpec,
    P10BValidationVector,
)

DATA_FILE = "p10b-notebook-data.json"


class P10BNotebookProjection(FrozenModel):
    schema_version: Literal["math-p10b-notebook-projection-v1"] = (
        "math-p10b-notebook-projection-v1"
    )
    projection_id: str = ""
    classification: Literal[
        "concrete-real-model-bridge-projection-not-new-evidence"
    ] = "concrete-real-model-bridge-projection-not-new-evidence"
    plan_id: str
    spec: P10BSharedSpec
    corpus: P10BCorpus
    lean: P10BInterpretation
    rocq: P10BInterpretation
    certificate: P10BCertificate
    controls: tuple[P10BControl, ...]
    vector: P10BValidationVector
    source_manifest_id: str
    limitations: tuple[str, ...]

    @model_validator(mode="after")
    def _closure(self) -> P10BNotebookProjection:
        expected = self.semantic_id
        if self.projection_id and self.projection_id != expected:
            raise ValueError("projection_id does not match semantic identity")
        object.__setattr__(self, "projection_id", expected)
        if self.spec.spec_id != self.certificate.spec_id:
            raise ValueError("projection spec/certificate mismatch")
        if self.lean.spec_id != self.spec.spec_id or self.rocq.spec_id != self.spec.spec_id:
            raise ValueError("projection interpretation spec mismatch")
        scored = {
            item.control_id for item in self.corpus.controls if item.scored
        }
        if {item.control_id for item in self.controls} != scored:
            raise ValueError("projection control coverage mismatch")
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"projection_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p10b-notebook-projection", self.semantic_payload())


@dataclass(frozen=True)
class RenderedP10BNotebook:
    notebook: object
    source_bytes: bytes
    data_bytes: bytes
    data_sha256: str
    cell_roles: tuple[tuple[str, str], ...]


def projection_bytes(projection: P10BNotebookProjection) -> bytes:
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


def _title(plan: P10BPlan, projection: P10BNotebookProjection) -> str:
    return "\n".join(
        [
            f"# {_safe_inline(plan.notebook.title)}",
            "",
            f"**Specification:** `{projection.spec.spec_id}`  ",
            f"**Certificate:** `{projection.certificate.certificate_id}`  ",
            f"**Classification:** `{projection.vector.cross_kernel_classification.value}`",
        ]
    )


def _reading_guide() -> str:
    return "\n".join(
        [
            "## How to read this notebook",
            "",
            "This is a reader-facing projection of machine-generated P10-B records.",
            "The two engine-owned code cells verify the adjacent data snapshot and",
            "print recorded values only. No Lean, Rocq, solver, shell, network, or AI",
            "operation is executed here.",
            "",
            "The layers are deliberately separate:",
            "",
            "1. the frozen shared ordered-field and square-root contract;",
            "2. deterministic generation of the concrete audit drivers;",
            "3. kernel acceptance of each concrete real-number instance;",
            "4. normalization of natural powers to explicit repeated multiplication;",
            "5. operation and relation mapping without identifying the models;",
            "6. ordered-field, square-root, and correspondence law witnesses;",
            "7. certificate reconstruction;",
            "8. negative controls;",
            "9. concrete real-number model bridge (not established).",
        ]
    )


def _integrity_source(projection: P10BNotebookProjection) -> str:
    return (
        "from pathlib import Path\n"
        "from math_engine.p10b_notebook import P10BNotebookProjection\n\n"
        f"EXPECTED_PLAN_ID = {projection.plan_id!r}\n"
        f"EXPECTED_SPEC_ID = {projection.spec.spec_id!r}\n"
        f"EXPECTED_CERTIFICATE_ID = {projection.certificate.certificate_id!r}\n"
        f"EXPECTED_VECTOR_ID = {projection.vector.vector_id!r}\n"
        f"raw = Path({DATA_FILE!r}).read_bytes()\n"
        "projection = P10BNotebookProjection.model_validate_json(raw)\n"
        "if projection.plan_id != EXPECTED_PLAN_ID:\n"
        "    raise ValueError('P10-B plan identity mismatch')\n"
        "if projection.spec.spec_id != EXPECTED_SPEC_ID:\n"
        "    raise ValueError('P10-B spec identity mismatch')\n"
        "if projection.certificate.certificate_id != EXPECTED_CERTIFICATE_ID:\n"
        "    raise ValueError('P10-B certificate identity mismatch')\n"
        "if projection.vector.vector_id != EXPECTED_VECTOR_ID:\n"
        "    raise ValueError('P10-B vector identity mismatch')\n"
        "print('integrity: verified')\n"
        "print(f'spec: {projection.spec.spec_id}')\n"
        "print(f'certificate: {projection.certificate.certificate_id}')\n"
        "print(f'classification: {projection.vector.cross_kernel_classification.value}')\n"
    )


def _summary_source() -> str:
    return (
        "print(f'lean-kernel: {projection.lean.status.value}')\n"
        "print(f'rocq-kernel: {projection.rocq.status.value}')\n"
        "print(f'lean-laws: {len(projection.lean.law_witness_signatures)}')\n"
        "print(f'rocq-laws: {len(projection.rocq.law_witness_signatures)}')\n"
        "print('ordered-field-laws-per-system: 16')\n"
        "print('sqrt-laws-per-system: 3')\n"
        "print('correspondence-laws-per-system: 2')\n"
        "for control in projection.controls:\n"
        "    print(\n"
        "        f'{control.control_id} | detected={control.detected} | '\n"
        "        f'{control.observed_layer.value}'\n"
        "    )\n"
        "print(\n"
        "    f'controls-detected: '\n"
        "    f'{sum(1 for control in projection.controls if control.detected)}'\n"
        "    f' of {len(projection.controls)}'\n"
        ")\n"
        "print(f'certificate: {projection.certificate.checked_translation_certificate}')\n"
        "print(f'cross-kernel: {projection.vector.cross_kernel_classification.value}')\n"
        "print(f'concrete-real-model: {projection.vector.concrete_real_model_equivalence}')\n"
        "print(f'hosted: {projection.vector.hosted_qualification_standing}')\n"
    )


def _spec_markdown(projection: P10BNotebookProjection) -> str:
    spec = projection.spec
    carriers = _table(
        ("System", "Carrier", "Interpretation"),
        [
            (
                name,
                str(info.get("sort", "")),
                str(info.get("interpretation", "")),
            )
            for name, info in sorted(spec.carriers.items())
        ],
    )
    operations = _table(
        ("Operation",),
        [(item,) for item in spec.operations],
    )
    relations = _table(
        ("Slot", "Kind", "Lean", "Rocq", "Status"),
        [
            (
                item.slot,
                item.kind,
                item.lean_interpretation,
                item.rocq_interpretation,
                item.mapping_status,
            )
            for item in spec.relations
        ],
    )
    return "\n".join(
        [
            "## 1. The frozen shared contract",
            "",
            f"**Claim:** `{spec.claim_id}@{spec.claim_version}`",
            "",
            _safe_inline(spec.human_statement),
            "",
            "### Carriers",
            "",
            carriers,
            "",
            "Lean carriers are the concrete `Real` numbers; Rocq carriers are the",
            "concrete `R` numbers. The two models are structurally correspondent,",
            "not identified.",
            "",
            "### Operation signature",
            "",
            operations,
            "",
            "Ten operations are mapped by name across both systems.",
            "",
            "### Relation slots",
            "",
            relations,
            "",
            "Each relation is mapped, not identified. A shared JSON file is not by",
            "itself a mathematical proof; the generated drivers and local checks",
            "are separately recorded below.",
            "",
            "### Ordered-field fragment",
            "",
            f"- Theory: `{spec.ordered_field_fragment.name}`",
            f"- Laws: `{', '.join(spec.ordered_field_fragment.laws)}`",
            "",
            "### Square-root contract",
            "",
            f"- Theory: `{spec.sqrt_contract.name}`",
            f"- Laws: `{', '.join(spec.sqrt_contract.laws)}`",
            "",
            "### Excluded interpretations",
            "",
            *[f"- {_safe_inline(item)}" for item in spec.excluded_interpretations],
            "",
            "Completeness and the Archimedean property are excluded as",
            "non-load-bearing for the gamma bridge. No claim about completeness",
            "is established here.",
        ]
    )


def _interpretation_markdown(interpretation: P10BInterpretation) -> str:
    declaration_rows = [
        (name, ", ".join(interpretation.declaration_axioms.get(name, ())) or "none")
        for name in sorted(interpretation.declaration_axioms)
    ]
    return "\n".join(
        [
            f"## {interpretation.system} interpretation",
            "",
            f"- Kernel accepted: `{interpretation.kernel_accepted}`",
            f"- Kernel standing: `{interpretation.status.value}`",
            f"- Return code: `{interpretation.kernel_return_code}`",
            f"- Axiom inventory: `{', '.join(interpretation.axioms) or 'none'}`",
            f"- Expected axioms: `{', '.join(interpretation.expected_axioms) or 'none'}`",
            f"- Carrier: `{interpretation.carrier}`",
            f"- Theory: `{interpretation.theory}`",
            f"- Relation: {_safe_inline(interpretation.relation_interpretation)}",
            f"- Normalization checked: `{interpretation.normalization_checked}`",
            f"- Declarations: `{len(interpretation.law_witness_signatures)}`",
            "",
            "Each system checks 21 declarations: 16 ordered-field laws, 3",
            "square-root laws, and 2 correspondence statements (gamma bridge and",
            "physical composition).",
            "",
            "### Kernel signature",
            "",
            _fence(interpretation.kernel_signature, "text"),
            "",
            "### Law witnesses",
            "",
            *[
                f"- `{name}`: {_safe_inline(signature.splitlines()[0])}"
                for name, signature in sorted(
                    interpretation.law_witness_signatures.items()
                )
            ],
            "",
            "### Declaration assumption inventories",
            "",
            _table(("Declaration", "Axioms"), declaration_rows),
        ]
    )


def _certificate_markdown(projection: P10BNotebookProjection) -> str:
    rows = [
        (item.obligation_id, item.status.value, item.evidence)
        for item in projection.certificate.obligations
    ]
    return "\n".join(
        [
            "## 4. Certificate reconstruction",
            "",
            _table(("Obligation", "Status", "Evidence"), rows),
            "",
            f"Checked translation certificate: "
            f"`{projection.certificate.checked_translation_certificate}`",
            "",
            f"Classifications: "
            f"`{', '.join(item.value for item in projection.certificate.classifications)}`",
            "",
            f"Concrete real-model equivalence: "
            f"`{projection.certificate.concrete_real_model_equivalence}`",
            "",
            "The certificate is reconstructed from committed inputs. It does not",
            "trust a precomputed passed field.",
        ]
    )


def _controls_markdown(projection: P10BNotebookProjection) -> str:
    def _standing(item) -> str:
        if item.lean_standing.value == "not_run" and item.rocq_standing.value == "not_run":
            return f"data={item.data_detected}"
        return (
            f"L:{item.lean_standing.value}/{item.lean_detected}; "
            f"R:{item.rocq_standing.value}/{item.rocq_detected}"
        )

    rows = [
        (
            item.control_id,
            item.mutation_class,
            item.observed_layer.value,
            str(item.detected),
            _standing(item),
            item.detail,
        )
        for item in projection.controls
    ]
    return "\n".join(
        [
            "## 5. Negative controls",
            "",
            _table(
                ("Control", "Mutation", "Layer", "Detected", "Per-system", "Detail"),
                rows,
            ),
            "",
            f"Detected: `{sum(1 for item in projection.controls if item.detected)}` "
            f"of `{len(projection.controls)}`.",
            "",
            "Eighteen scored controls cover structural, mapping-law, assumption-audit,",
            "kernel-rejection, source-provenance, and intended-claim-binding layers.",
        ]
    )


def _limits_markdown(projection: P10BNotebookProjection) -> str:
    return "\n".join(
        [
            "## 6. Strongest justified result",
            "",
            f"- Cross-kernel classification: "
            f"`{projection.vector.cross_kernel_classification.value}`",
            f"- Checked certificate: "
            f"`{projection.vector.checked_certificate_standing.value}`",
            f"- Concrete real-model equivalence: "
            f"`{projection.vector.concrete_real_model_equivalence}`",
            f"- Hosted qualification: "
            f"`{projection.vector.hosted_qualification_standing}`",
            "",
            "### What is established",
            "",
            "- Both kernels accept a concrete instance of the frozen ordered-field",
            "  contract (16 laws per system).",
            "- Both kernels accept the frozen square-root contract (3 laws per system).",
            "- Both kernels prove the gamma-bridge and physical-composition",
            "  correspondence (2 statements per system).",
            "- Natural powers are normalized to explicit repeated multiplication",
            "  (`a^2 = a*a`).",
            "- Every frozen scored negative control is detected by its intended layer.",
            "",
            "### What is not established",
            "",
            *[f"- {_safe_inline(item)}" for item in projection.vector.unresolved_obligations],
            "",
            "Concrete real-number model equivalence is not established. The Lean",
            "`Real` and Rocq `R` models are not shown to be isomorphic.",
            "No hosted qualification is claimed during the billing pause.",
            "",
            "### Trusted computing base",
            "",
            "The deterministic generator and the Python reconstruction are trusted.",
            "Kernel acceptance and the recorded assumption inventories are the",
            "checked evidence; everything else is an explicit limitation.",
        ]
    )


def _provenance_markdown(projection: P10BNotebookProjection) -> str:
    return "\n".join(
        [
            "## 7. Provenance",
            "",
            f"- Plan: `{projection.plan_id}`",
            f"- Specification: `{projection.spec.spec_id}`",
            f"- Corpus: `{projection.corpus.corpus_id}`",
            f"- Lean interpretation: `{projection.lean.interpretation_id}`",
            f"- Rocq interpretation: `{projection.rocq.interpretation_id}`",
            f"- Source manifest: `{projection.source_manifest_id}`",
            f"- Certificate: `{projection.certificate.certificate_id}`",
            f"- Validation vector: `{projection.vector.vector_id}`",
            f"- Projection: `{projection.projection_id}`",
            "",
            "Generated modules and audit drivers are reproducible from the frozen",
            "contract. Historical P1-P9 artifacts remain protected.",
            "Hosted execution remains `not_run_billing_pause`.",
        ]
    )


def render_p10b_notebook(
    plan: P10BPlan, projection: P10BNotebookProjection
) -> RenderedP10BNotebook:
    try:
        import nbformat
        from nbformat.v4 import new_code_cell, new_markdown_cell, new_notebook
    except ImportError as exc:  # pragma: no cover
        raise ValueError("notebook tooling is unavailable") from exc

    data = projection_bytes(projection)
    data_sha256 = hashlib.sha256(data).hexdigest()
    cells = []
    roles: list[tuple[str, str]] = []

    def markdown(source: str, role: str) -> None:
        cell_id = f"p10b-{len(cells) + 1:04d}"
        cells.append(new_markdown_cell(source=source, id=cell_id))
        roles.append((cell_id, role))

    def code(source: str, role: str) -> None:
        cell_id = f"p10b-{len(cells) + 1:04d}"
        cell = new_code_cell(source=source, id=cell_id)
        cell.execution_count = None
        cell.outputs = []
        cell.metadata["p4_role"] = role
        cells.append(cell)
        roles.append((cell_id, role))

    markdown(_title(plan, projection), "title")
    markdown(_reading_guide(), "reading_guide")
    markdown(
        "## Integrity verification\n\nThe next engine-owned cell verifies the "
        "adjacent P10-B data snapshot and identities. It does not execute a "
        "solver, proof, shell, network call, or AI model.",
        "integrity_intro",
    )
    code(_integrity_source(projection), "integrity")
    markdown(_spec_markdown(projection), "spec")
    markdown(_interpretation_markdown(projection.lean), "lean")
    markdown(_interpretation_markdown(projection.rocq), "rocq")
    markdown(
        "## 3. Operation and relation mapping\n\n"
        f"- Operation mapping: `{projection.certificate.mapping.operation_mapping}`\n"
        f"- Relation mapping: `{projection.certificate.mapping.relation_mapping}`\n"
        f"- Relation status: `{projection.certificate.mapping.relation_status}`\n"
        f"- Relation law status: `{projection.certificate.mapping.relation_law_status}`\n"
        f"- Commutativity: `{projection.certificate.mapping.commutativity}`\n"
        f"- Normalization: `{projection.certificate.mapping.normalization}`\n"
        f"- Model bridge: `{projection.certificate.mapping.model_bridge}`\n\n"
        "Ten operations (zero, one, add, mul, sub, neg, div, pow, sqrt, abs) are\n"
        "mapped by name. Natural powers normalize to explicit repeated\n"
        "multiplication (`a^2 = a*a`). The relation mapping records an\n"
        "interpretation, not an identity of the two equalities.",
        "mapping",
    )
    markdown(_certificate_markdown(projection), "certificate")
    markdown(_controls_markdown(projection), "controls")
    markdown(_limits_markdown(projection), "limits")
    markdown(_provenance_markdown(projection), "provenance")
    markdown(
        "## 8. Recorded summary\n\nThe next cell prints recorded values only.",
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
        raise ValueError("; ".join(errors))
    return RenderedP10BNotebook(
        notebook=notebook,
        source_bytes=nbformat.writes(notebook, version=4).encode("utf-8"),
        data_bytes=data,
        data_sha256=data_sha256,
        cell_roles=tuple(roles),
    )


__all__ = [
    "DATA_FILE",
    "P10BNotebookProjection",
    "RenderedP10BNotebook",
    "projection_bytes",
    "render_p10b_notebook",
]
