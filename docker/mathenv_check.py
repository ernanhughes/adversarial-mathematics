"""Runner behind `mathenv`: chapter checks, tool inventory and self-test.

Standard library only; runs with the image's Python 3.13. Invoked by the
`mathenv` shell entrypoint after it has prepared /workspace.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

HOME = Path(os.environ.get("MATHENV_HOME", "/opt/mathenv"))
WORKSPACE = Path(os.environ.get("MATHENV_WORKSPACE", "/workspace"))
OUT = Path(os.environ.get("MATHENV_OUT", "/out"))
# Kept outside /workspace, which is wiped before each chapter.
RESULTS = Path(os.environ.get("MATHENV_RESULTS", "/tmp/mathenv-results"))
SCOPE = (
    "A re-run in a scratch copy. It is not an accepted EvidenceResult "
    "and does not change the accepted evidence."
)
PY_PROBE = "import sympy, z3, pydantic, math_engine; print('ok')"
OPTIONAL_BIN = {"isabelle": HOME / "bin-isabelle", "sage": HOME / "bin-sage"}


def load_checks() -> dict:
    return json.loads((HOME / "chapter-checks.json").read_text(encoding="utf-8"))


def now() -> str:
    return dt.datetime.now(dt.UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def capture(argv: list[str], cwd: Path | None = None, timeout: int = 120) -> str | None:
    try:
        done = subprocess.run(
            argv, cwd=cwd, capture_output=True, text=True, timeout=timeout, check=False
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    text = (done.stdout or done.stderr).strip()
    return text.splitlines()[0] if text else None


def git_head(path: Path) -> str | None:
    return capture(["git", "-C", str(path), "rev-parse", "HEAD"])


def tool_versions() -> dict:
    p8 = Path("/opt/p8")
    return {
        "python": capture(["/opt/venv/bin/python", "--version"]),
        "uv": capture(["uv", "--version"]),
        "lean": capture(["lean", "--version"]),
        "lake": capture(["lake", "--version"]),
        "rocq": capture(["rocq", "--version"]) or capture(["coqc", "--version"]),
        "isabelle": capture(["/opt/isabelle/bin/isabelle", "version"]),
        "sage": capture(["/opt/sage/bin/sage", "--version"], timeout=300),
        "mathlib_manifest_sha256": sha256_file(Path("/opt/mathlib/lake-manifest.json")),
        "p8": {
            "lean": capture([str(p8 / "bin/lean-p8"), "--version"]),
            "comparator_commit": git_head(p8 / "comparator"),
            "lean4export_commit": git_head(p8 / "lean4export"),
            "oai_commit": git_head(p8 / "oai"),
            "landrun": capture([str(p8 / "bin/landrun"), "--version"]),
        },
    }


def sha256_file(path: Path) -> str | None:
    if not path.is_file():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build_info() -> dict:
    path = HOME / "build-info.json"
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    return {}


def source_record(source: str) -> dict:
    record = {"kind": "mounted" if source == "/source" else "image_snapshot", "path": source}
    record["commit"] = git_head(Path(source)) or "unknown"
    record["dirty"] = git_dirty(Path(source))
    if source != "/source":
        record["snapshot_manifest_sha256"] = sha256_file(HOME / "snapshot.sha256")
    return record


def git_dirty(path: Path) -> bool | None:
    """True if tracked files differ from HEAD (untracked build output is ignored)."""
    done = subprocess.run(
        ["git", "-C", str(path), "status", "--porcelain", "--untracked-files=no"],
        capture_output=True, text=True, check=False,
    )
    return bool(done.stdout.strip()) if done.returncode == 0 else None


def run_check(check: dict, log_dir: Path) -> dict:
    needs = check.get("needs", [])
    if "network" in needs and os.environ.get("MATHENV_OFFLINE") == "1":
        return {**check, "status": "skipped", "reason": "needs network; MATHENV_OFFLINE=1"}
    env = dict(os.environ)
    extra = [str(OPTIONAL_BIN[n]) for n in needs if n in OPTIONAL_BIN]
    if extra:
        env["PATH"] = os.pathsep.join([*extra, env["PATH"]])
    log = log_dir / f"{check['id']}.log"
    print(f"\n--- {check['id']}: {check['run']}", flush=True)
    start = time.monotonic()
    with log.open("w", encoding="utf-8") as handle:
        proc = subprocess.Popen(
            ["bash", "-c", check["run"]], cwd=WORKSPACE, env=env,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        )
        assert proc.stdout is not None
        output = []
        for line in proc.stdout:
            sys.stdout.write(line)
            handle.write(line)
            output.append(line)
        code = proc.wait()
    text = "".join(output)
    expected = check.get("expect_exit", 0)
    missing = [s for s in check.get("expect_stdout", []) if s not in text]
    ok = code == expected and not missing
    return {
        **check,
        "exit_code": code,
        "expect_exit": expected,
        "missing_stdout": missing,
        "seconds": round(time.monotonic() - start, 1),
        "log": log.name,
        "log_sha256": sha256_file(log),
        "status": "passed" if ok else "failed",
    }


def expand(chapters: list[str]) -> list[str]:
    manifest = load_checks()["chapters"]
    if chapters == ["all"]:
        return sorted(manifest)
    chosen = [c.zfill(2) for c in chapters]
    unknown = [c for c in chosen if c not in manifest]
    if unknown:
        raise SystemExit(f"mathenv: no checks defined for chapter(s) {', '.join(unknown)}")
    return chosen


def check_chapter(chapter: str, source: str) -> int:
    """Run one chapter in the already-prepared /workspace and record the result."""
    entry = load_checks()["chapters"][chapter]
    log_dir = RESULTS / f"chapter-{chapter}"
    shutil.rmtree(log_dir, ignore_errors=True)
    log_dir.mkdir(parents=True)
    print(f"\n=== Chapter {chapter}: {entry['title']}", flush=True)
    if entry.get("note"):
        print(f"    note: {entry['note']}")
    started = now()
    results = [run_check(check, log_dir) for check in entry["checks"]]
    status = "passed" if all(r["status"] != "failed" for r in results) else "failed"
    kept = keep_ci_outputs(log_dir / "ci")
    record = {
        "schema": "math-env-chapter-result/1",
        "chapter": chapter,
        "title": entry["title"],
        "status": status,
        "started": started,
        "finished": now(),
        "source": source_record(source),
        "image": build_info(),
        "checks": results,
        "kept_ci_outputs": kept,
        "scope": SCOPE,
    }
    (log_dir / "result.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    if OUT.is_dir() and os.access(OUT, os.W_OK):
        shutil.copytree(log_dir, OUT / f"chapter-{chapter}", dirs_exist_ok=True)
    return 0 if status == "passed" else 1


def keep_ci_outputs(target: Path) -> int:
    """Copy the chapter's small text outputs under .ci (logs, JSON reports).

    /workspace is wiped before the next chapter, and a failing pipeline's own
    logs (a comparator's output, say) live there.
    """
    ci = WORKSPACE / ".ci"
    kept = 0
    budget = 50 * 1024 * 1024
    if not ci.is_dir():
        return kept
    for path in sorted(ci.rglob("*")):
        if not path.is_file() or path.suffix not in {".log", ".json", ".txt", ".md"}:
            continue
        rel = path.relative_to(ci)
        if rel.parts[0] == "math-book-sync-sources":
            continue
        size = path.stat().st_size
        if size > 2 * 1024 * 1024 or size > budget:
            continue
        budget -= size
        destination = target / rel
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, destination)
        kept += 1
    return kept


def summary(chapters: list[str]) -> int:
    failures = 0
    print("\n=== Summary")
    for chapter in chapters:
        path = RESULTS / f"chapter-{chapter}" / "result.json"
        if not path.is_file():
            print(f"  {chapter} MISSING")
            failures += 1
            continue
        record = json.loads(path.read_text(encoding="utf-8"))
        marks = " ".join(f"{r['id']}={r['status']}" for r in record["checks"])
        print(f"  {chapter} {record['status'].upper():7} {marks}")
        failures += record["status"] != "passed"
    if not (OUT.is_dir() and os.access(OUT, os.W_OK)):
        print("  (mount a directory at /out to keep the logs and result.json files)")
    return 1 if failures else 0


def list_chapters() -> int:
    for chapter, entry in sorted(load_checks()["chapters"].items()):
        tools = sorted({n for c in entry["checks"] for n in c.get("needs", [])})
        print(f"{chapter}  {entry['title']}  [{', '.join(tools) or 'shell'}]")
        for check in entry["checks"]:
            print(f"      {check['id']}: {check['run']}")
    return 0


def info(record: bool) -> int:
    data = {
        "schema": "math-env-build-info/1",
        "recorded": now(),
        "book_commit": git_head(Path("/opt/book")) or "unknown",
        "book_tracked_files_modified": git_dirty(Path("/opt/book")),
        "snapshot_manifest_sha256": sha256_file(HOME / "snapshot.sha256"),
        "tools_lock_sha256": sha256_file(HOME / "tools.lock.json"),
        "chapter_checks_sha256": sha256_file(HOME / "chapter-checks.json"),
        "versions": tool_versions(),
    }
    if not record:
        data = {"image": build_info(), "now": data}
    print(json.dumps(data, indent=2))
    return 0


def selftest() -> int:
    probes = [
        ("python packages", ["uv", "run", "python", "-c", PY_PROBE]),
        ("lean + mathlib", ["bash", "-c", "cd formal/lean && lake env lean LorentzInterval.lean"]),
        ("rocq", ["bash", "-c", "cd formal/rocq && rocq compile LorentzInterval.v && echo ok"]),
        ("isabelle", ["/opt/isabelle/bin/isabelle", "version"]),
        ("sage", ["/opt/sage/bin/sage", "-c", "print(factor(2026))"]),
        ("comparator", ["test", "-x", "/opt/p8/bin/comparator"]),
        ("lean4export", ["test", "-x", "/opt/p8/bin/lean4export"]),
        ("landrun", ["/opt/p8/bin/landrun", "--version"]),
    ]
    failed = 0
    for name, argv in probes:
        done = subprocess.run(argv, cwd=WORKSPACE, capture_output=True, text=True, check=False)
        ok = done.returncode == 0
        failed += not ok
        tail = (done.stdout or done.stderr).strip().splitlines()[-1:] or [""]
        print(f"{'ok  ' if ok else 'FAIL'} {name:16} {tail[0][:100]}")
    return 1 if failed else 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="mathenv")
    sub = parser.add_subparsers(dest="command", required=True)
    check = sub.add_parser("check-one")
    check.add_argument("--source", default="/opt/book")
    check.add_argument("chapter")
    for name in ("expand", "summary"):
        sub.add_parser(name).add_argument("chapters", nargs="+")
    sub.add_parser("list")
    info_parser = sub.add_parser("info")
    info_parser.add_argument("--record", action="store_true")
    sub.add_parser("selftest")
    args = parser.parse_args()
    if args.command == "check-one":
        return check_chapter(args.chapter, args.source)
    if args.command == "expand":
        print(" ".join(expand(args.chapters)))
        return 0
    if args.command == "summary":
        return summary(expand(args.chapters))
    if args.command == "list":
        return list_chapters()
    if args.command == "info":
        return info(args.record)
    return selftest()


if __name__ == "__main__":
    raise SystemExit(main())
