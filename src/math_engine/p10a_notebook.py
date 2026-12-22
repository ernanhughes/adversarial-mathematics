"""Deterministic reader-facing notebook for P10-A certificates."""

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
from math_engine.p10a import (
    P10ACertificate,
    P10AControl,
    P10ACorpus,
    P10AInterpretation,
    P10APlan,
    P10ASharedSpec,
    P10AValidationVector,
)

DATA_FILE = "p10a-notebook-data.json"


class P10ANotebookProjection(FrozenModel):
    schema_version: Literal["math-p10a-notebook-projection-v1"] = (
        "math-p10a-notebook-projection-v1"
    )
    projection_id: str = ""
    classification: Literal[
        "checked-translation-certificate-projection-not-new-evidence"
    ] = "checked-translation-certificate-projection-not-new-evidence"
    plan_id: str
    spec: P10ASharedSpec
    corpus: P10ACorpus
    lean: P10AInterpretation
    rocq: P10AInterpretation
    certificate: P10ACertificate
    controls: tuple[P10AControl, ...]
    vector: P10AValidationVector
    source_manifest_id: str
    limitations: tuple[str, ...]

    @model_validator(mode="after")
    def _closure(self) -> P10ANotebookProjection:
        expected = self.semantic_id
        if self.projection_id and self.projection_id != expected:
            raise ValueError("projection_id does not match semantic identity")
        object.__setattr__(self, "projection_id", expected)
        if self.spec.spec_id != self.certificate.spec_id:
            raise ValueError("projection spec/certificate mismatch")
        if self.lean.spec_id != self.spec.spec_id or self.rocq.spec_id != self.spec.spec_id:
            raise ValueError("projection interpretation spec mismatch")
        if set(item.control_id for item in self.controls) != {
            item.control_id for item in self.corpus.controls
        }:
            raise ValueError("projection control coverage mismatch")
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"projection_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p10a-notebook-projection", self.semantic_payload())


@dataclass(frozen=True)
class RenderedP10ANotebook:
    notebook: object
    source_bytes: bytes
    data_bytes: bytes
    data_sha256: str
    cell_roles: tuple[tuple[str, str], ...]


def projection_bytes(projection: P10ANotebookProjection) -> bytes:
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


def _title(plan: P10APlan, projection: P10ANotebookProjection) -> str:
    return "\n".join(
        [
            f"# {_safe_inline(plan.notebook.title)}",
            "",
            f"**Specification:** `{projection.spec.spec_id}`  ",
            f"**Certificate:** `{projection.certificate.certificate_id}`  ",
            f"**Classification:** `{projection.certificate.classification.value}`",
        ]
    )


def _reading_guide() -> str:
    return "\n".join(
        [
            "## How to read this notebook",
            "",
            "This is a reader-facing projection of machine-generated P10-A records.",
            "The two engine-owned code cells verify the adjacent data snapshot and",
            "print recorded values only. No Lean, Rocq, solver, shell, network, or AI",
            "operation is executed here.",
            "",
            "The layers are deliberately separate:",
            "",
            "1. the frozen shared specification;",
            "2. deterministic generation of the canonical modules;",
            "3. kernel acceptance of each interpretation;",
            "4. local equivalence to the existing interface theorem;",
            "5. operation and relation mapping;",
            "6. relation equivalence/congruence and commutative-ring law witnesses;",
            "7. certificate reconstruction;",
            "8. negative controls;",
            "9. concrete real-number model equivalence (not established).",
        ]
    )


def _integrity_source(projection: P10ANotebookProjection) -> str:
    return (
        "from pathlib import Path\n"
        "from math_engine.p10a_notebook import P10ANotebookProjection\n\n"
        f"EXPECTED_PROJECTION_ID = {projection.projection_id!r}\n"
        f"EXPECTED_SPEC_ID = {projection.spec.spec_id!r}\n"
        f"EXPECTED_CERTIFICATE_ID = {projection.certificate.certificate_id!r}\n"
        f"EXPECTED_VECTOR_ID = {projection.vector.vector_id!r}\n"
        f"raw = Path({DATA_FILE!r}).read_bytes()\n"
        "projection = P10ANotebookProjection.model_validate_json(raw)\n"
        "if projection.projection_id != EXPECTED_PROJECTION_ID:\n"
        "    raise ValueError('P10-A projection identity mismatch')\n"
        "if projection.spec.spec_id != EXPECTED_SPEC_ID:\n"
        "    raise ValueError('P10-A spec identity mismatch')\n"
        "if projection.certificate.certificate_id != EXPECTED_CERTIFICATE_ID:\n"
        "    raise ValueError('P10-A certificate identity mismatch')\n"
        "if projection.vector.vector_id != EXPECTED_VECTOR_ID:\n"
        "    raise ValueError('P10-A vector identity mismatch')\n"
        "print('integrity: verified')\n"
        "print(f'spec: {projection.spec.spec_id}')\n"
        "print(f'certificate: {projection.certificate.certificate_id}')\n"
        "print(f'classification: {projection.certificate.classification.value}')\n"
    )


def _summary_source() -> str:
    return (
        "print(f'lean-kernel: {projection.lean.status.value}')\n"
        "print(f'rocq-kernel: {projection.rocq.status.value}')\n"
        "for control in projection.controls:\n"
        "    print(\n"
        "        f'{control.control_id} | detected={control.detected} | '\n"
        "        f'{control.observed_layer.value}'\n"
        "    )\n"
        "print(f'relation-witnesses-lean: {len(projection.lean.relation_witness_signatures)}')\n"
        "print(f'relation-witnesses-rocq: {len(projection.rocq.relation_witness_signatures)}')\n"
        "print(f'certificate: {projection.certificate.checked_translation_certificate}')\n"
        "print(f'cross-kernel: {projection.vector.cross_kernel_classification.value}')\n"
        "print(f'concrete-real-model: {projection.vector.concrete_real_model_equivalence}')\n"
        "print(f'hosted: {projection.vector.hosted_qualification_standing}')\n"
    )


def _spec_markdown(projection: P10ANotebookProjection) -> str:
    spec = projection.spec
    binders = _table(
        ("Variable", "Sort", "Role"),
        [(item.name, item.sort, item.role) for item in spec.binders],
    )
    operations = _table(
        ("Operation", "Arity"),
        [(item.name, str(item.arity)) for item in spec.operations],
    )
    return "\n".join(
        [
            "## 1. The frozen shared specification",
            "",
            f"**Claim:** `{spec.claim_id}@{spec.claim_version}`",
            "",
            _safe_inline(spec.human_statement),
            "",
            "### Binders",
            "",
            binders,
            "",
            "### Operation signature",
            "",
            operations,
            "",
            "### Canonical term",
            "",
            _fence(spec.display(), "text"),
            "",
            "### Relation slot",
            "",
            f"- Lean: {_safe_inline(spec.relation.lean_interpretation)}",
            f"- Rocq: {_safe_inline(spec.relation.rocq_interpretation)}",
            f"- Status: `{spec.relation.mapping_status}`",
            "",
            "The relation slot is explicit. The two equalities are mapped, not",
            "identified. A shared JSON file is not by itself a mathematical proof;",
            "the generated modules and local certificate theorems are separately",
            "checked below.",
        ]
    )


def _interpretation_markdown(interpretation: P10AInterpretation) -> str:
    return "\n".join(
        [
            f"## {interpretation.system} interpretation",
            "",
            f"- Kernel accepted: `{interpretation.kernel_accepted}`",
            f"- Axiom inventory: `{', '.join(interpretation.axioms) or 'none'}`",
            f"- Expected axioms: `{', '.join(interpretation.expected_axioms) or 'none'}`",
            f"- Carrier: `{interpretation.carrier}`",
            f"- Theory: `{interpretation.theory}`",
            f"- Relation: {_safe_inline(interpretation.relation_interpretation)}",
            "",
            "### Canonical proposition type",
            "",
            _fence(interpretation.kernel_signature, "text"),
            "",
            "### Certificate theorem type",
            "",
            _fence(interpretation.canonical_holds_signature, "text"),
            "",
            "### Local equivalence theorem",
            "",
            _fence(interpretation.canonical_iff_signature, "text"),
            "",
            "### Ring-law witnesses",
            "",
            *[
                f"- `{name}`: {_safe_inline(signature.splitlines()[0])}"
                for name, signature in interpretation.law_witness_signatures.items()
            ],
            "",
            "### Relation equivalence/congruence witnesses",
            "",
            *[
                f"- `{name}`: {_safe_inline(signature.splitlines()[0])}"
                for name, signature in interpretation.relation_witness_signatures.items()
            ],
        ]
    )


def _certificate_markdown(projection: P10ANotebookProjection) -> str:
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
            f"Classification: `{projection.certificate.classification.value}`",
            "",
            "The certificate is reconstructed from committed inputs. It does not",
            "trust a precomputed passed field.",
        ]
    )


def _controls_markdown(projection: P10ANotebookProjection) -> str:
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
        ]
    )


def _limits_markdown(projection: P10ANotebookProjection) -> str:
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
            "- Both kernels accept a generated interpretation of one frozen",
            "  commutative-ring specification.",
            "- Each kernel proves the canonical proposition locally equivalent to its",
            "  existing abstract interface theorem.",
            "- The relation equivalence/congruence witnesses are kernel-checked.",
            "- The shared commutative-ring law witnesses are kernel-checked.",
            "- Every frozen scored negative control is detected by its intended layer.",
            "",
            "### What is not established",
            "",
            *[f"- {_safe_inline(item)}" for item in projection.vector.unresolved_obligations],
            "",
            "The abstract schema is not the concrete Lean or Rocq real-number model.",
            "No hosted qualification is claimed during the billing pause.",
        ]
    )


def _provenance_markdown(projection: P10ANotebookProjection) -> str:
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
            "specification. Historical P1-P9 artifacts remain protected.",
        ]
    )


def render_p10a_notebook(
    plan: P10APlan, projection: P10ANotebookProjection
) -> RenderedP10ANotebook:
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
        cell_id = f"p10a-{len(cells) + 1:04d}"
        cells.append(new_markdown_cell(source=source, id=cell_id))
        roles.append((cell_id, role))

    def code(source: str, role: str) -> None:
        cell_id = f"p10a-{len(cells) + 1:04d}"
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
        "adjacent P10-A data snapshot and identities. It does not execute a "
        "solver, proof, shell, network call, or AI model.",
        "integrity_intro",
    )
    code(_integrity_source(projection), "integrity")
    markdown(_spec_markdown(projection), "spec")
    markdown(_interpretation_markdown(projection.lean), "lean")
    markdown(_interpretation_markdown(projection.rocq), "rocq")
    markdown(
        "## 3. Relation and operation mapping\n\n"
        f"- Operation mapping: `{projection.certificate.mapping.operation_mapping}`\n"
        f"- Relation mapping: `{projection.certificate.mapping.relation_mapping}`\n"
        f"- Relation status: `{projection.certificate.mapping.relation_status}`\n"
        f"- Relation laws: `{', '.join(projection.certificate.mapping.relation_laws)}`\n"
        f"- Commutativity: `{projection.certificate.mapping.commutativity}`\n"
        f"- Normalization: `{projection.certificate.mapping.normalization}`\n\n"
        "The operation mapping is explicit and the commutativity law is required.\n"
        "The relation mapping records an interpretation, not an identity of the\n"
        "two equalities.",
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
    return RenderedP10ANotebook(
        notebook=notebook,
        source_bytes=nbformat.writes(notebook, version=4).encode("utf-8"),
        data_bytes=data,
        data_sha256=data_sha256,
        cell_roles=tuple(roles),
    )


__all__ = [
    "DATA_FILE",
    "P10ANotebookProjection",
    "RenderedP10ANotebook",
    "projection_bytes",
    "render_p10a_notebook",
]
