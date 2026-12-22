"""Machine-readable and human-readable evidence output."""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import BaseModel

from math_engine.models import QualificationReport


def _write_json(path: Path, value: BaseModel | list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = value.model_dump(mode="json") if isinstance(value, BaseModel) else value
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def render_markdown(report: QualificationReport) -> str:
    lines = [
        "# MATH01 qualification report",
        "",
        f"- Investigation: `{report.investigation_id}`",
        f"- Generated: `{report.generated_at.isoformat()}`",
        "- Aggregation: evidence precedence with conflict detection; no majority vote",
        "",
        "## Claim assessments",
        "",
        "| Claim version | Status | Basis |",
        "| --- | --- | --- |",
    ]
    for assessment in report.assessments:
        key = f"{assessment.claim_id}@{assessment.claim_version}"
        rationale = assessment.rationale.replace("|", "\\|")
        lines.append(f"| `{key}` | `{assessment.overall_status.value}` | {rationale} |")

    lines.extend(
        [
            "",
            "## Tool capabilities",
            "",
            "| System | Available | Version or reason |",
            "| --- | --- | --- |",
        ]
    )
    for capability in report.capabilities:
        detail = capability.version or capability.reason or "not reported"
        detail = detail.replace("|", "\\|").replace("\n", " ")
        lines.append(
            f"| `{capability.system}` | `{str(capability.available).lower()}` | {detail} |"
        )

    lines.extend(
        [
            "",
            "## Recorded results",
            "",
            "| Result | Claim | System | Execution | Evidence status |",
            "| --- | --- | --- | --- | --- |",
        ]
    )
    for result in report.results:
        lines.append(
            "| "
            f"`{result.result_id}` | `{result.claim_id}@{result.claim_version}` | "
            f"`{result.system}` | `{result.execution_status.value}` | "
            f"`{result.status.value}` |"
        )

    counterexamples = [result for result in report.results if result.counterexample]
    lines.extend(["", "## Validated counterexamples", ""])
    if not counterexamples:
        lines.append("No validated counterexample was recorded.")
    for result in counterexamples:
        assert result.counterexample is not None
        assignment = ", ".join(
            f"{name}={value}" for name, value in result.counterexample.assignment.items()
        )
        lines.extend(
            [
                f"### {result.result_id}",
                "",
                f"- Assignment: `{assignment}`",
                f"- Expected: `{result.counterexample.expected_expression}`",
                f"- Actual: `{result.counterexample.actual_expression}`",
                f"- Residual: `{result.counterexample.residual}`",
                f"- Validation: {result.counterexample.validation}",
                "",
            ]
        )

    lines.extend(["## Cross-system contract audit", ""])
    if not report.equivalence_findings:
        lines.append("No claim declared more than one formalization binding.")
    else:
        lines.extend(
            [
                "| Bindings | Declared metadata | Conclusion | Remaining issues |",
                "| --- | --- | --- | --- |",
            ]
        )
        for finding in report.equivalence_findings:
            issues = [*finding.mismatches, *finding.unresolved_obligations]
            issue_text = "; ".join(issues).replace("|", "\\|") or "None recorded"
            aligned = "aligned" if finding.declared_metadata_aligned else "mismatch"
            lines.append(
                f"| `{finding.left_binding}` ↔ `{finding.right_binding}` | {aligned} | "
                f"`{finding.conclusion}` | {issue_text} |"
            )

    lines.extend(["", "## Unresolved obligations", ""])
    obligations = list(
        dict.fromkeys(
            obligation
            for assessment in report.assessments
            for obligation in assessment.unresolved_obligations
        )
    )
    if obligations:
        lines.extend(f"- {obligation}" for obligation in obligations)
    else:
        lines.append("- None recorded.")

    lines.extend(["", "## Interpretation limits", ""])
    lines.extend(f"- {limitation}" for limitation in report.limitations)
    lines.extend(
        [
            "",
            "A proof under stated assumptions is not evidence that those assumptions describe "
            "physical reality. Conversely, a counterexample to the deliberately incorrect "
            "transformation is not a counterexample to the Lorentz transformation.",
            "",
        ]
    )
    return "\n".join(lines)


def clean_report_bundle(output_dir: Path) -> None:
    """Remove only the JSON files that a report run owns.

    Unknown files and non-JSON notes in the bundle are preserved.
    """

    for name in ("report.json", "report.md", "capabilities.json"):
        (output_dir / name).unlink(missing_ok=True)
    for subdirectory in ("claims", "results"):
        directory = output_dir / subdirectory
        if directory.is_dir():
            for path in directory.glob("*.json"):
                path.unlink()


def write_report_bundle(
    report: QualificationReport, output_dir: Path, *, clean: bool = False
) -> None:
    if clean:
        clean_report_bundle(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    _write_json(output_dir / "report.json", report)
    (output_dir / "report.md").write_text(render_markdown(report), encoding="utf-8")

    for claim in report.claims:
        _write_json(output_dir / "claims" / f"{claim.claim_id}-{claim.version}.json", claim)
    for result in report.results:
        _write_json(output_dir / "results" / f"{result.result_id}.json", result)
    _write_json(
        output_dir / "capabilities.json",
        [item.model_dump(mode="json") for item in report.capabilities],
    )
