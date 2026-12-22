"""The evidence-bound notebook for a book investigation.

Every number and verdict in the notebook is read from ``result.json`` and the
claim contract; nothing is typed in by hand. The notebook names the sha256 of
the ``result.json`` it was rendered from, and ``verify_output`` checks that
binding, so a notebook cannot quietly be paired with a different run.

Two renderings of the same cells: Markdown (for the book site and for reading
in a terminal) and a Jupyter notebook whose one code cell re-checks the
evidence.
"""

from __future__ import annotations

import json

SYSTEM_NAMES = {
    "lean": "Lean + Mathlib",
    "rocq": "Rocq",
    "python": "Python (independent computation)",
    "files": "Pinned inputs",
    "archive": "Historical record",
}
ESTABLISHING_PREFIXES = ("kernel_checked", "computed", "historical_verified")


def _label(result: dict, system: str) -> str:
    """The display name of a kernel check: the contract's label if it gives one."""

    for check in result["checks"]:
        if check.get("system") == system and check.get("label"):
            return check["label"]
    return SYSTEM_NAMES[system]


def _decl_index(result: dict) -> dict[tuple[str, str], dict]:
    index = {}
    for check in result["checks"]:
        for decl in check.get("declarations", []):
            index[(check["system"], decl["proposition"])] = decl
    return index


def _compute(result: dict) -> dict | None:
    for check in result["checks"]:
        if check["kind"] == "computation" and check.get("record"):
            return check["record"]
    return None


def _check_mark(result: dict, check_id: str | None) -> str:
    """How the named computation or archive check came out, for one proposition."""

    if not check_id:
        return "—"
    for check in result["checks"]:
        if check["id"] != check_id:
            continue
        if check["kind"] == "historical":
            return (
                "recorded run imported, verified"
                if check["status"] == "passed"
                else "**recorded run not as pinned**"
            )
        label = check.get("label", "independent computation")
        args = " ".join(check.get("command", [])[1:])
        if args:
            label = f"{label}, `{args}`"
        return f"agrees ({label})" if check["status"] == "passed" else f"**fails** ({label})"
    return "not run"


def _primality(comp: dict, n: str) -> str:
    if comp["first_five_prime"].get(n):
        return "prime"
    if int(n) == 5 and comp["product_matches"]:
        return f"**composite**: {comp['divisor']} \u00d7 {comp['cofactor']}"
    return ""


def _mark(decl: dict | None, wanted: bool) -> str:
    if not wanted:
        return "—"
    if decl is None:
        return "not run"
    return "accepted" if decl["accepted"] else "**not accepted**"


def _approved(result: dict) -> bool:
    return bool(result.get("approvals", {}).get("valid"))


def _approval_line(corr: dict, result: dict) -> str:
    """The correspondence state as the run found it, not as the contract text says.

    The contract is frozen when it is approved (approvals pin its sha256), so its own
    ``status`` field keeps saying ``pending_author_approval``. The run's valid
    approval records are what decide the state.
    """
    if not _approved(result):
        return (
            f"Correspondence `{corr['id']}`: **{corr['status']}** "
            f"(0 valid approvals). {corr['note']}"
        )
    recs = result["approvals"]["records"]
    who = "; ".join(
        f"{r.get('reviewer', 'unnamed')} ({r.get('reviewer_role')}), {r.get('date', 'undated')}"
        + (f". Notes: {r['notes'].rstrip('.')}" if r.get("notes") else "")
        for r in recs
    )
    return (
        f"Correspondence `{corr['id']}`: **approved by the author** "
        f"({len(recs)} valid approval{'s' if len(recs) != 1 else ''}, pinned to contract sha256 "
        f"`{result['contract']['sha256'][:16]}…`): {who}. This approves the statement "
        "correspondence only; source fidelity and publication readiness are separate decisions."
    )


def _since_approved(item: str, corr: dict, result: dict) -> str:
    """Mark a limitation written before approval that the approval has since settled."""
    if _approved(result) and corr["id"] in item:
        return item + f" *(Since approved by the author: see correspondence `{corr['id']}` above.)*"
    return item


def cells(inv: dict, result: dict, result_sha: str) -> list[str]:
    claim = inv["claim"]
    decls = _decl_index(result)
    comp = _compute(result)
    env = result["environment"]
    out: list[str] = []

    tutorial = (
        "> **Tutorial.** This is a worked example for Part III, chapter 9. It is not one "
        "of the book's eight investigations, and no approval of its correspondence is "
        "sought.\n\n"
        if result.get("tutorial")
        else ""
    )
    out.append(
        f"# {inv['title']}\n\n"
        + tutorial
        + f"**Status: {result['status']}.** {result['status_text']}\n\n"
        f"Investigation `{inv['id']}`, run `{result['run_id']}` ({result['finished']}).\n"
        f"Rendered from `result.json` sha256 `{result_sha}`.\n"
        f"Claim contract version {result['contract']['version']}, sha256 "
        f"`{result['contract']['sha256']}` ({result['contract']['status']}"
        f"{'; correspondence approved by the author' if _approved(result) else ''})."
    )

    reading = "\n".join(f"- {r}" for r in claim["reading"])
    out.append(
        "## The claim\n\n"
        f"> {claim['mathematical_statement']}\n\n"
        f"Attributed to {claim['attribution'].rstrip('.')}. {claim['source_wording']['note']}\n\n"
        f"How we read it:\n\n{reading}"
    )

    if comp and comp.get("schema") == "n1-fermat-compute/1":
        rows = "\n".join(
            f"| {n} | {comp['values'][n]} | {_primality(comp, n)} |"
            for n in sorted(comp["values"], key=int)
        )
        out.append(
            "## The evidence Fermat had, and the next number\n\n"
            "| n | 2^(2^n) + 1 | |\n| --- | --- | --- |\n" + rows + "\n\n"
            f"The values and primality marks come from the independent computation "
            f"(Python {comp['python']}, SymPy {comp['sympy']})."
        )
        out.append(
            "## Euler's witness\n\n"
            f"$$2^{{32}} + 1 = {comp['f5']} = {comp['divisor']} \\times {comp['cofactor']}.$$\n\n"
            f"The remainder of {comp['f5']} on division by {comp['divisor']} is "
            f"{comp['remainder']}. Since 1 < {comp['divisor']} < {comp['f5']}, the number has "
            "a divisor other than 1 and itself, so it is not prime, and the universal claim "
            "fails at n = 5. "
            "A universal claim needs to fail only once, so the five prime cases before "
            "it do not rescue it."
        )

    archives = [c for c in result["checks"] if c["kind"] == "historical"]
    if archives:
        parts = [
            "## Historical evidence imported\n\n"
            "This part of the investigation was run earlier, by its own procedure, "
            "outside this runner. **No kernel was run in this execution.** The runner imported the recorded "
            "run read-only and checked that every file matches the manifest pinned in the "
            "claim contract, so the evidence below is the original evidence, unaltered. It "
            "is not a fresh execution, and it is never relabelled as one."
        ]
        for a in archives:
            recorded = "\n".join(f"- {k}: {v}" for k, v in a.get("recorded", {}).items())
            summ = "\n".join(f"- `{k}`: {v}" for k, v in a.get("summary", {}).items())
            parts.append(
                f"### `{a['id']}`: {a.get('why') or ''}\n\n"
                f"- Directory: `{a['directory']}`\n"
                f"- Manifest `{a['manifest']}` sha256 `{a['manifest_sha256']}`\n"
                f"- Result: {a['observed']} "
                f"({'as pinned' if a['status'] == 'passed' else '**NOT as pinned**'})"
                + (f"\n\nAs recorded at the time:\n\n{recorded}" if recorded else "")
                + (f"\n\nRead from the record's own summary:\n\n{summ}" if summ else "")
            )
        out.append("\n\n".join(parts))

    pins = [c for c in result["checks"] if c["kind"] == "pinned_files"]
    for c in pins:
        rows = "\n".join(
            f"| `{f['path']}` | `{(f['sha256'] or 'missing')[:16]}` | "
            f"{'matches' if f['ok'] else '**does not match**'} |"
            for f in c["files"]
        )
        out.append(
            f"## Pinned inputs\n\n{c.get('why') or ''}\n\n"
            "| File | sha256 (first 16) | Pin |\n| --- | --- | --- |\n" + rows
        )

    kernels = any(p.get("lean") or p.get("rocq") for p in inv["propositions"])
    rows = []
    for prop in inv["propositions"]:
        cols = [prop["id"], prop["text"]]
        if kernels:
            cols += [
                _mark(decls.get(("lean", prop["id"])), bool(prop.get("lean"))),
                _mark(decls.get(("rocq", prop["id"])), bool(prop.get("rocq"))),
            ]
        cols.append(_check_mark(result, prop.get("computation") or prop.get("archive")))
        rows.append("| " + " | ".join(cols) + " |")
    if kernels:
        head = (
            f"| | Statement | {_label(result, 'lean')} | {_label(result, 'rocq')} | "
            "Computation or record |\n"
            "| --- | --- | --- | --- | --- |\n"
        )
        note = (
            '\n\n"Accepted" means four things together: the file compiled, the declaration '
            "exists, the kernel accepted it *as the statement written in the contract* "
            "(not merely under the same name), and it uses no axioms beyond the allowed set "
            "(no `sorryAx`, no `native_decide`)."
        )
    else:
        head = "| | Statement | Computation or record |\n| --- | --- | --- |\n"
        note = (
            "\n\nThe proof kernel is run by the demonstration itself; its case-by-case "
            "verdicts are in the computation record."
            if result.get("evidence_kind") == "kernel"
            else (
                "\n\nNo proof kernel is run in this execution. The kernel evidence, "
                "where there is any, is the imported record above."
                if result.get("evidence_kind") == "historical"
                else "\n\nNo proof kernel is involved in this investigation."
            )
        )
    out.append("## What was checked\n\n" + head + "\n".join(rows) + note)

    rows = "\n".join(
        f"| `{c['id']}` | {c.get('why') or ''} | {c.get('observed', c['status'])} | "
        f"{'as expected' if c['status'] == 'passed' else '**NOT as expected**'} |"
        for c in result["controls"]
    )
    out.append(
        "## Failure controls\n\n"
        "A check that cannot fail proves nothing. Each control changes one thing and "
        "must be rejected, at the place that was changed.\n\n"
        "| Control | What it tests | Observed | |\n| --- | --- | --- | --- |\n" + rows
    )

    rows = []
    for check in result["checks"]:
        for d in check.get("declarations", []):
            axioms = d.get("axioms")
            axiom_text = "none" if axioms == [] else ", ".join(axioms or ["unknown"])
            fp = (d.get("type_fingerprint") or "")[:16]
            rows.append(
                f"| {check.get('label') or SYSTEM_NAMES[check['system']]} | `{d['declaration']}` | "
                f"`{fp}` | {axiom_text} |"
            )
    if rows:
        out.append(
            "## Identity record\n\n"
            "| System | Declaration | Type fingerprint (first 16) | Axioms |\n"
            "| --- | --- | --- | --- |\n" + "\n".join(rows)
        )

    bridges = "\n".join(f"- **{b['id']}** ({b['status']}): {b['text']}" for b in inv["bridges"])
    corr = inv["correspondence"]
    if not corr.get("lean_rocq"):
        heading = (
            "## What the formal statement corresponds to"
            if kernels
            else "## What the evidence corresponds to"
        )
        out.append(
            f"{heading}\n\n"
            f"{corr['claim_to_formal']}\n\n{corr.get('summary', '')}\n\n"
            f"{_approval_line(corr, result)}"
        )
    else:
        out.append(
            "## Do Lean and Rocq say the same thing?\n\n"
            f"{corr['claim_to_formal']}\n\n"
            + corr.get(
                "summary",
                "The two kernels state the claim in their own languages: Lean over the natural "
                "numbers with Mathlib's `Nat.Prime`, Rocq over the integers with "
                "`Znumtheory.prime`. They agree through these bridges:",
            )
            + "\n\n"
            f"{bridges}\n\n"
            f"{_approval_line(corr, result)}"
        )

    est = "\n".join(f"- {s}" for s in inv["establishes"])
    not_est = "\n".join(f"- {_since_approved(s, corr, result)}" for s in inv["does_not_establish"])
    heading = (
        "## What this establishes"
        if result["status"].startswith(ESTABLISHING_PREFIXES)
        else "## What a passing pinned run would establish (this run does not)"
    )
    out.append(heading + "\n\n" + est + "\n\n## What it does not establish\n\n" + not_est)

    srcs = "\n".join(f"- {s['text']} *({s['status']})*" for s in inv["sources"])
    out.append("## Sources\n\n" + srcs)

    out.append(
        "## Run record\n\n"
        f"- Toolchain pinned: **{'yes' if result['pinned_toolchain'] else 'no'}** "
        f"({_image(env)})\n"
        + (
            f"- Lean: {env.get('lean_version') or 'unavailable'}\n"
            f"- Rocq: {env.get('rocq_version') or 'unavailable'}\n"
            if kernels
            else ""
        )
        + (
            f"- Core Lean (no Mathlib): {env.get('core_lean_version') or 'unavailable'}\n"
            if "core_lean" in inv.get("toolchain_expected", {})
            else ""
        )
        + f"- Python {env.get('python')}, SymPy {env.get('sympy')}\n"
        f"- Source commit `{env.get('source_commit') or 'unknown'}`"
        f"{_dirty(env)}\n"
        f"- Checked sources and contract byte-identical to that commit: "
        f"**{_vs_commit(env)}**\n\n"
        f"Reproduce with the engine command `math-engine proof {result['name']}`, run "
        "inside the math-env image for a pinned result. Check this directory with "
        f"`math-engine proof {result['name']} --verify <dir>`. The image's own entry "
        f"point, `docker run --rm math-env proof {result['name']}`, is the intended "
        "reader command once it has been smoke-tested in a rebuilt image."
    )
    return out


def _vs_commit(env: dict) -> str:
    record = env.get("checked_files_vs_commit")
    if not record:
        return "not recorded"
    if record["all_identical"]:
        return "yes"
    differing = [p for p, f in record["files"].items() if not f["identical"]]
    return "no: " + ", ".join(f"`{p}`" for p in differing)


def _dirty(env: dict) -> str:
    if not env.get("source_tracked_files_modified"):
        return ""
    changes = env.get("source_tracked_changes") or {}
    if changes.get("content_changed_count") == 0:
        return (
            f" ({changes.get('status_count')} tracked files reported modified by git, "
            "but none differs in content once file modes and line endings are ignored)"
        )
    count = changes.get("content_changed_count", "some")
    return f" (**{count} tracked files differ in content from the commit**)"


def _image(env: dict) -> str:
    if env.get("image_id"):
        return f"image `{env['image_id']}`"
    if env.get("mathenv_build_info_sha256"):
        return f"math-env build record `{env['mathenv_build_info_sha256'][:16]}`"
    return "not run in math-env"


def render_markdown(inv: dict, result: dict, result_sha: str) -> str:
    return "\n\n".join(cells(inv, result, result_sha)) + "\n"


def render_ipynb(inv: dict, result: dict, result_sha: str) -> str:
    md = [
        {"cell_type": "markdown", "metadata": {}, "source": text.splitlines(keepends=True)}
        for text in cells(inv, result, result_sha)
    ]
    code = {
        "cell_type": "code",
        "execution_count": None,
        "metadata": {},
        "outputs": [],
        "source": [
            "# Re-check the evidence in this directory: every file against SHA256SUMS,\n",
            "# and this notebook against the result.json it was rendered from.\n",
            "from math_engine.proofs import verify_output\n",
            "problems = verify_output('.')\n",
            "print('evidence intact' if not problems else '\\n'.join(problems))\n",
        ],
    }
    nb = {
        "cells": [md[0], code, *md[1:]],
        "metadata": {
            "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
            "language_info": {"name": "python"},
            "math_proof": {"result_sha256": result_sha, "run_id": result["run_id"]},
        },
        "nbformat": 4,
        "nbformat_minor": 5,
    }
    return json.dumps(nb, indent=1, ensure_ascii=False) + "\n"
