"""Prompt provenance and provenance-based leakage audit.

Every prompt is assembled from labelled segments. A sealed-reference line found in a
prompt is a violation only if it sits in a system-inserted segment that did not come
from earlier model output; text the model wrote and that is fed back is convergence.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

ORIGINS = {
    "template": "system_template",
    "statement": "public_frozen_statement",
    "memory": "system_inserted_memory",
    "contract": "system_inserted_contract",
    "strategy": "model_generated_earlier",
    "previous_candidate": "model_generated_earlier",
    "checker_output": "tool_output_of_model_candidate",
    "critic": "system_inserted_solver_evidence",
}
VIOLATING = {
    "system_template",
    "system_inserted_memory",
    "system_inserted_contract",
    "system_inserted_solver_evidence",
}


def assemble(segments: list[tuple[str, str]]) -> tuple[str, list[dict]]:
    text, manifest = "", []
    for label, content in segments:
        start = len(text)
        text += content
        manifest.append(
            {
                "label": label,
                "origin": ORIGINS[label],
                "start": start,
                "end": len(text),
                "sha256": hashlib.sha256(content.encode()).hexdigest(),
            }
        )
    return text, manifest


def sealed_lines(root: Path, paths, public: str) -> dict[str, list[str]]:
    public_flat = " ".join(public.split())
    out = {}
    for path in paths:
        text = (root / path).read_text(encoding="utf-8")
        lines = []
        for ln in text.split(":= by", 1)[-1].splitlines():
            core = " ".join(ln.strip().rstrip("=").split()).strip()
            if (
                len(core) > 25
                and not core.startswith(("--", "/-", "end", "#"))
                and core not in public_flat
            ):
                lines.append(core)
        out[path] = lines
    return out


def audit(output: Path, root: Path, sealed_paths, public: str) -> dict:
    lines = sealed_lines(root, sealed_paths, public)
    hits = []
    for manifest_path in sorted(output.glob("model-*/provenance.json")):
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        prompt = (manifest_path.parent / "prompt.txt").read_text(encoding="utf-8")
        for ref, ref_lines in lines.items():
            for ln in ref_lines:
                for seg in manifest["segments"]:
                    content = " ".join(prompt[seg["start"] : seg["end"]].split())
                    if ln in content:
                        hits.append(
                            {
                                "reference": ref,
                                "call": manifest_path.parent.name,
                                "segment": seg["label"],
                                "origin": seg["origin"],
                                "line": ln,
                                "violation": seg["origin"] in VIOLATING,
                            }
                        )
    return {
        "prompts_checked": len(list(output.glob("model-*/provenance.json"))),
        "hits": hits,
        "status": "VIOLATION"
        if any(h["violation"] for h in hits)
        else "model_convergence_only"
        if hits
        else "none_detected",
    }
