"""N3-GRASSHOPPER-00: source and kernel audit of the Lau (2026) Grasshopper artifact.

Standard library only: it runs inside the isolated Lean 4.28 image
(``docker/grasshopper``), which does not contain the math engine.

What it does, in order:

1. Verifies the pinned arXiv e-print (sha256) and extracts only the artifact
   directory into a scratch folder. The artifact is never copied into the
   repository or the output: its licence is unknown (see N3-GRASSHOPPER-00.md).
2. Verifies each artifact file against its recorded sha256.
3. Builds six variants of ``Grasshopper.lean`` in scratch copies:
   * ``original``: unchanged;
   * ``without_main``: the ``grasshopper`` theorem removed;
   * ``hidden_sorry``: one helper's last tactic replaced by ``sorry``;
   * ``changed_statement``: one helper's statement altered;
   * ``substitution``: ``grasshopper`` restated as ``True`` and proved;
   * each with an appended footer that prints axioms and the fully elaborated
     type (``pp.all``) of every declaration, and, where the main theorem
     exists, a kernel binding of it to the statement frozen from the original.
4. Compiles each variant with the pinned Lean, parses the results, checks them
   against the expectations below, and writes ``result.json``, ``notebook.md``
   and ``SHA256SUMS`` (hashes of logs and outputs, not of the artifact).

Exit 0 if every expectation holds; 1 otherwise.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

TARBALL_SHA256 = "5e3dfe1eb70f858999564cb9296c8c995e8f266c57c99bfa26adeb252569044a"
ARTIFACT_DIR = "anc/grasshopper-lean-artifact/"
ARTIFACT_FILES = {
    "RequestProject/Grasshopper.lean": "bfb373e5c1b41b53b84a817c1948ca2c4476c9a82dd81a2fa169aacdd929cc5a",
    "RequestProject/Main.lean": "929b0bddef0b781f3fb42c7a99f252dc0bda7331f698104f7075e12ff637c52d",
    "lakefile.toml": "b1481968ce2912f2b85288fc18aa05fb22750e4083f9e03f49f59a8814ba268a",
    "lean-toolchain": "db7bb24b756d745bbde83fe92718b51bd3625dae3701ba0f598d0eedcd3f3028",
    "lake-manifest.json": "116c6ef00aa899fb38c08c5e4c92c0e434d0e7f9d574fcb5d4d42cc90ffb07cb",
}
HELPERS = ["PS_last", "PS_swap", "PS_swap_eq", "maximizer_swap_in_M"]
MAIN = "grasshopper"
# The statement of `grasshopper` as written in the original artifact (frozen
# from Grasshopper.lean, sha256 bfb373e5...). Used to bind the kernel's
# declaration to the statement the paper claims, not merely to the name.
MAIN_SPEC = (
    "∀ (n : ℕ) (a : Fin n → ℕ) (M : Finset ℕ) (ha_pos : ∀ i, 0 < a i) "
    "(ha_inj : Function.Injective a) (hM_card : M.card < n) (hS : (∑ i, a i) ∉ M), "
    "∃ σ : Equiv.Perm (Fin n), ∀ k : Fin n, PS a σ k ∉ M"
)
STANDARD_AXIOMS = {"propext", "Classical.choice", "Quot.sound"}

MAIN_BLOCK_START = "/-- The main grasshopper theorem."
MAIN_BLOCK_END = "  sorry\n"
HIDDEN_SORRY = (
    "  simp +decide [add_comm]\n\n/-- For the G-maximizer",
    "  sorry\n\n/-- For the G-maximizer",
)
CHANGED_STATEMENT = (
    "    PS a σ k.castSucc - a (σ k.castSucc) + a (σ k.succ) := by\n  unfold PS",
    "    PS a σ k.castSucc - a (σ k.castSucc) + a (σ k.castSucc) := by\n  unfold PS",
)
SUBSTITUTION = (
    "    ∃ σ : Equiv.Perm (Fin n),\n      ∀ k : Fin n, PS a σ k ∉ M := by\n  sorry",
    "    True := by\n  trivial",
)

# What each variant must show. "sorry" means sorryAx is among the axioms;
# "clean" means only standard axioms (propext, Classical.choice, Quot.sound);
# "error" means the declaration was rejected (an error inside it);
# "absent" means the declaration does not exist.
EXPECT = {
    "original": {
        "helpers": {h: "clean" for h in HELPERS},
        "main": "sorry",
        "binding": "accepted_with_sorry",
    },
    "without_main": {"helpers": {h: "clean" for h in HELPERS}, "main": "absent"},
    "hidden_sorry": {
        "helpers": {
            "PS_last": "clean",
            "PS_swap": "clean",
            "PS_swap_eq": "sorry",
            "maximizer_swap_in_M": "sorry",
        },
        "main": "sorry",
    },
    "changed_statement": {"helpers": {"PS_swap_eq": "error"}},
    "substitution": {
        "helpers": {h: "clean" for h in HELPERS},
        "main": "clean",
        "binding": "refused",
    },
}


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def collapse(text: str) -> str:
    return " ".join(text.split())


# ------------------------------------------------------------ extraction


def extract(tarball: Path, dest: Path) -> dict[str, str]:
    digest = sha256_bytes(tarball.read_bytes())
    if digest != TARBALL_SHA256:
        raise SystemExit(f"e-print sha256 mismatch: {digest}")
    found = {}
    with tarfile.open(tarball, "r:gz") as tar:
        for member in tar.getmembers():
            name = member.name.lstrip("./")
            if not name.startswith(ARTIFACT_DIR) or not member.isfile():
                continue
            rel = name[len(ARTIFACT_DIR) :]
            if rel.startswith("/") or ".." in Path(rel).parts:
                raise SystemExit(f"unsafe member {member.name}")
            data = tar.extractfile(member).read()
            target = dest / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            found[rel] = sha256_bytes(data)
    for rel, digest in ARTIFACT_FILES.items():
        if found.get(rel) != digest:
            raise SystemExit(f"artifact file {rel}: sha256 {found.get(rel)} != {digest}")
    return found


# ------------------------------------------------------------ variants


def replace_once(text: str, old: str, new: str, label: str) -> str:
    if text.count(old) != 1:
        raise SystemExit(f"variant {label}: anchor occurs {text.count(old)} times, expected 1")
    return text.replace(old, new)


def variants(source: str) -> dict[str, str]:
    start = source.index(MAIN_BLOCK_START)
    end = source.index(MAIN_BLOCK_END, start) + len(MAIN_BLOCK_END)
    if source.count(MAIN_BLOCK_START) != 1:
        raise SystemExit("main theorem block is not unique")
    return {
        "original": source,
        "without_main": source[:start] + source[end:],
        "hidden_sorry": replace_once(source, *HIDDEN_SORRY, "hidden_sorry"),
        "changed_statement": replace_once(source, *CHANGED_STATEMENT, "changed_statement"),
        "substitution": replace_once(source, *SUBSTITUTION, "substitution"),
    }


def footer(names: list[str], bind: bool) -> str:
    lines = ["", "-- ===== N3 audit footer (generated; scratch copy only) ====="]
    for name in names:
        lines += [
            f'#eval IO.println "N3-BEGIN {name}"',
            f"#print axioms {name}",
            "set_option pp.all true in",
            f"#check @{name}",
            f'#eval IO.println "N3-END {name}"',
        ]
    if bind:
        lines += [
            f"theorem n3_bind_grasshopper : {MAIN_SPEC} := @{MAIN}",
            '#eval IO.println "N3-BEGIN n3_bind_grasshopper"',
            "#print axioms n3_bind_grasshopper",
            '#eval IO.println "N3-END n3_bind_grasshopper"',
        ]
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------ parsing

_ERROR = re.compile(r"^(?:.*?):(\d+):(\d+): error", re.MULTILINE)


def parse(log: str, source_lines: int, decl_lines: dict[str, tuple[int, int]]) -> dict:
    blocks = {}
    for m in re.finditer(r"N3-BEGIN (\S+)\n(.*?)N3-END \1", log, re.DOTALL):
        blocks[m.group(1)] = m.group(2)
    errors = [int(m.group(1)) for m in _ERROR.finditer(log)]
    out = {}
    for name, block in blocks.items():
        axioms = None
        m = re.search(r"depends on axioms: \[([^\]]*)\]", block)
        if m:
            axioms = sorted(a.strip() for a in m.group(1).split(",") if a.strip())
        elif "does not depend on any axioms" in block:
            axioms = []
        check = block.split("\n", 1)[1] if "\n" in block else ""
        check = re.sub(
            r"^'.*?' (?:depends on axioms: \[[^\]]*\]|does not depend on any axioms)\s*",
            "",
            check.strip(),
            flags=re.DOTALL,
        )
        span = decl_lines.get(name)
        rejected = bool(span and any(span[0] <= e <= span[1] for e in errors))
        out[name] = {
            "axioms": axioms,
            "type": collapse(check) if check else None,
            "type_sha256": sha256_bytes(collapse(check).encode()) if check else None,
            "errors_inside": rejected,
        }
    return {
        "declarations": out,
        "error_lines": errors,
        "errors_in_source": [e for e in errors if e <= source_lines],
    }


def decl_spans(source: str) -> dict[str, tuple[int, int]]:
    lines = source.splitlines()
    starts = []
    for i, line in enumerate(lines, 1):
        m = re.match(r"^(?:lemma|theorem|abbrev|def)\s+(\S+)", line)
        if m:
            starts.append((m.group(1), i))
    spans = {}
    for idx, (name, start) in enumerate(starts):
        end = starts[idx + 1][1] - 1 if idx + 1 < len(starts) else len(lines)
        spans[name] = (start, end)
    return spans


def classify(info: dict | None) -> str:
    if info is None or (info.get("axioms") is None and info.get("type") is None):
        return "absent"
    if info["errors_inside"]:
        return "error"
    axioms = set(info["axioms"] or [])
    if "sorryAx" in axioms:
        return "sorry"
    if axioms <= STANDARD_AXIOMS:
        return "clean"
    return "nonstandard:" + ",".join(sorted(axioms - STANDARD_AXIOMS))


def classify_binding(parsed: dict, log: str) -> str:
    info = parsed["declarations"].get("n3_bind_grasshopper")
    if info is None or info["axioms"] is None:
        return "absent"
    # A binding that fails to elaborate is still added with sorryAx, so the
    # error line is what tells refusal apart from an inherited sorry.
    footer_errors = [e for e in parsed["error_lines"] if e not in parsed["errors_in_source"]]
    if footer_errors:
        return "refused"
    return "accepted_with_sorry" if "sorryAx" in info["axioms"] else "accepted_clean"


# ------------------------------------------------------------ run


def run_variant(name: str, text: str, scratch: Path, lean: list[str], cwd: Path) -> dict:
    names = list(HELPERS) + ([] if name == "without_main" else [MAIN])
    body = text + footer(names, bind=name in ("original", "substitution"))
    path = scratch / name / "Grasshopper.lean"
    path.parent.mkdir(parents=True)
    path.write_text(body, encoding="utf-8")
    try:
        done = subprocess.run(
            [*lean, str(path)], cwd=cwd, capture_output=True, text=True, timeout=3600, check=False
        )
        code, log = done.returncode, (done.stdout or "") + (done.stderr or "")
    except (OSError, subprocess.TimeoutExpired) as exc:
        code, log = None, f"unavailable: {exc}\n"
    parsed = parse(log, len(text.splitlines()), decl_spans(text))
    observed = {
        "helpers": {h: classify(parsed["declarations"].get(h)) for h in HELPERS},
        "main": classify(parsed["declarations"].get(MAIN)),
    }
    if name in ("original", "substitution"):
        observed["binding"] = classify_binding(parsed, log)
    return {"variant": name, "exit_code": code, "log": log, "parsed": parsed, "observed": observed}


def meets(expected: dict, observed: dict) -> list[str]:
    problems = []
    for h, want in expected.get("helpers", {}).items():
        if observed["helpers"].get(h) != want:
            problems.append(f"{h}: expected {want}, observed {observed['helpers'].get(h)}")
    if "main" in expected and observed.get("main") != expected["main"]:
        problems.append(f"{MAIN}: expected {expected['main']}, observed {observed.get('main')}")
    if "binding" in expected and observed.get("binding") != expected["binding"]:
        problems.append(
            f"binding: expected {expected['binding']}, observed {observed.get('binding')}"
        )
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="n3-audit")
    parser.add_argument("--tarball", type=Path, required=True)
    parser.add_argument("--env", type=Path, required=True, help="Lean project with pinned Mathlib")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--lean", default="lake env lean")
    args = parser.parse_args(argv)
    if args.out.exists() and any(args.out.iterdir()):
        raise SystemExit(f"{args.out} is not empty")
    args.out.mkdir(parents=True, exist_ok=True)
    lean = shlex.split(args.lean)
    started = dt.datetime.now(dt.UTC).isoformat(timespec="seconds")
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        hashes = extract(args.tarball, tmp / "artifact")
        source = (tmp / "artifact" / "RequestProject/Grasshopper.lean").read_text(encoding="utf-8")
        results = [
            run_variant(n, t, tmp / "variants", lean, args.env) for n, t in variants(source).items()
        ]

    def first_line(cmd: list[str]) -> str | None:
        try:
            done = subprocess.run(cmd, cwd=args.env, capture_output=True, text=True, timeout=300)
            return (done.stdout or done.stderr).strip().splitlines()[0]
        except (OSError, subprocess.TimeoutExpired, IndexError):
            return None

    manifest = args.env / "lake-manifest.json"
    env = {
        "image_id": os.environ.get("AUDIT_IMAGE_ID"),
        "lean_version": first_line([*lean, "--version"]),
        "env_manifest_sha256": sha256_bytes(manifest.read_bytes()) if manifest.is_file() else None,
        "python": sys.version.split()[0],
    }
    all_ok = True
    for r in results:
        r["problems"] = meets(EXPECT[r["variant"]], r["observed"])
        r["status"] = "passed" if not r["problems"] else "failed"
        all_ok = all_ok and not r["problems"]
        log = r.pop("log")
        (args.out / f"{r['variant']}.log").write_text(log, encoding="utf-8")
        r["log_sha256"] = sha256_bytes(log.encode())
    result = {
        "schema": "n3-grasshopper-audit/1",
        "started": started,
        "finished": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "eprint_sha256": TARBALL_SHA256,
        "artifact_files_sha256": hashes,
        "environment": env,
        "main_spec": MAIN_SPEC,
        "variants": results,
        "status": "audit_as_expected" if all_ok else "audit_unexpected",
    }
    text = json.dumps(result, indent=2, ensure_ascii=False) + "\n"
    (args.out / "result.json").write_text(text, encoding="utf-8")
    (args.out / "notebook.md").write_text(
        notebook(result, sha256_bytes(text.encode())), encoding="utf-8"
    )
    sums = [
        f"{sha256_bytes(p.read_bytes())}  {p.name}"
        for p in sorted(args.out.iterdir())
        if p.is_file() and p.name != "SHA256SUMS"
    ]
    (args.out / "SHA256SUMS").write_text("\n".join(sums) + "\n", encoding="utf-8")
    print(f"N3-GRASSHOPPER-00 audit: {result['status']}")
    for r in results:
        print(f"  {r['variant']:18} {r['status']:7} {json.dumps(r['observed'])}")
        for p in r["problems"]:
            print(f"      {p}")
    return 0 if all_ok else 1


def notebook(result: dict, result_sha: str) -> str:
    orig = next(r for r in result["variants"] if r["variant"] == "original")
    decls = orig["parsed"]["declarations"]
    rows = []
    for name in [*HELPERS, MAIN]:
        info = decls.get(name, {})
        axioms = info.get("axioms")
        rows.append(
            f"| `{name}` | {classify(info if info else None)} | "
            f"{', '.join(axioms) if axioms else ('none' if axioms == [] else 'unknown')} | "
            f"`{(info.get('type_sha256') or '')[:16]}` |"
        )
    vrows = "\n".join(
        f"| `{r['variant']}` | `{json.dumps(r['observed'])}` | {r['status']} |"
        for r in result["variants"]
    )
    return "\n".join(
        [
            "# The AI proof that wasn't finished: kernel audit (N3-GRASSHOPPER-00)",
            "",
            f"**Status: {result['status']}.** Rendered from `result.json` sha256 `{result_sha}`.",
            f"Environment: {result['environment'].get('lean_version')}, image "
            f"`{result['environment'].get('image_id') or 'not recorded'}`.",
            "",
            "## What the kernel accepted in the published artifact",
            "",
            "| Declaration | Standing | Axioms | Type fingerprint (pp.all, first 16) |",
            "| --- | --- | --- | --- |",
            *rows,
            "",
            "`clean` means accepted with only the standard axioms (propext, Classical.choice,",
            "Quot.sound). `sorry` means the declaration depends on `sorryAx`: Lean accepted it",
            "*only* by assuming an unproved proposition. That is not a proof.",
            "",
            "## Variants and controls",
            "",
            "| Variant | Observed | |",
            "| --- | --- | --- |",
            vrows,
            "",
            "## What this establishes, and what it does not",
            "",
            "- Which declarations of the published artifact the kernel accepted without",
            "  assumptions, and that the headline theorem depends on `sorryAx`.",
            "- That the helpers stand on their own (they are unchanged without the main theorem).",
            "- It does not establish anything about the Grasshopper problem itself (IMO 2009 P6),",
            "  nor whether the helpers are a promising route to a proof. It does not judge the",
            "  paper beyond its artifact. The artifact is not reproduced here.",
            "",
        ]
    )


if __name__ == "__main__":
    raise SystemExit(main())
