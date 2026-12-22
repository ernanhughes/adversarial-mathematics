"""Assemble the public repository `adversarial-mathematics` from permitted files.

    python scripts/build_reproduction_package.py --out out/adversarial-mathematics

The working repository holds material that is not ours to redistribute: third-party
papers and reviews, an unlicensed proof artifact and logs that quote it. This script
copies only what is named below, from the current commit, refuses anything that looks
like a credential, adds the licences and notes in
editorial/math/publication/public-repository/, and writes MANIFEST.sha256.
It publishes nothing.
"""

from __future__ import annotations

import argparse
import hashlib
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INV = "experiments/investigations"
TEMPLATES = ROOT / "editorial/math/publication/public-repository"
ALLOW = [
    "pyproject.toml", "uv.lock", "src/", "docker/", "formal/",
    "notebooks/math/", "content/examples/math/",
    f"{INV}/n1-fermat/", f"{INV}/n2-abel-f1/", f"{INV}/p03-haraux/", f"{INV}/p04-wrong-theorem/",
    f"{INV}/n3-grasshopper/", f"{INV}/p06-kempe/", f"{INV}/p07-simpson/", f"{INV}/p08-gabriel/",
    f"{INV}/t1-cube-tutorial/", f"{INV}/math-inv-02/reader_events.py",
    "experiments/feasibility/n2-cauchy/",
    "scripts/heawood_plate_check.py", "scripts/build_reproduction_package.py",
]
# Never copied, whatever ALLOW says.
DENY = (
    r"\.(pdf|zip|t?gz|tar|epub|jpe?g|png)$",
    r"^docs/",
    r"n3-grasshopper/kernel-runs/",
)
SECRET = re.compile(
    rb"sk-[A-Za-z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|AKIA[0-9A-Z]{16}"
    rb"|hf_[A-Za-z0-9]{20,}|xox[bp]-[A-Za-z0-9-]{10,}|-----BEGIN [A-Z ]*PRIVATE KEY-----"
)
def read_blobs(names: list[str]) -> dict[str, bytes]:
    """Committed bytes, whatever the line endings of the checkout."""
    asked = "".join(f"HEAD:{n}\n" for n in names).encode()
    data = subprocess.run(["git", "cat-file", "--batch"], cwd=ROOT, input=asked, capture_output=True, check=True).stdout
    blobs, at = {}, 0
    for name in names:
        end = data.index(b"\n", at)
        size = int(data[at:end].split()[2])
        blobs[name] = data[end + 1:end + 1 + size]
        at = end + 2 + size
    return blobs


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, default=ROOT / "out" / "adversarial-mathematics")
    out = parser.parse_args().out.resolve()
    if out.exists():
        parser.error(f"{out} already exists; choose another directory")

    def git(*a: str) -> str:
        return subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True, check=True).stdout

    tracked = git("ls-tree", "-r", "--name-only", "-z", "HEAD").split("\0")[:-1]
    chosen, denied = [], []
    for name in tracked:
        if any(name == a or (a.endswith("/") and name.startswith(a)) for a in ALLOW):
            (denied if any(re.search(p, name) for p in DENY) else chosen).append(name)
    missing = [a for a in ALLOW if not any(n == a or n.startswith(a) for n in tracked)]
    if missing:
        raise SystemExit(f"not tracked by git: {missing}")
    blobs = read_blobs(chosen)
    leaks = [n for n in chosen if SECRET.search(blobs[n])]
    if leaks:
        raise SystemExit(f"possible credentials in {leaks}")
    for name in chosen:
        (out / name).parent.mkdir(parents=True, exist_ok=True)
        (out / name).write_bytes(blobs[name])
    commit = git("rev-parse", "HEAD").strip()
    for note in sorted(TEMPLATES.iterdir()):
        text = note.read_text(encoding="utf-8").replace("{commit}", commit).replace("{inv}", INV)
        name = {"gitattributes": ".gitattributes", "gitignore": ".gitignore"}.get(note.name, note.name)
        (out / name).write_text(text, encoding="utf-8", newline="\n")
    files = sorted(p for p in out.rglob("*") if p.is_file())
    lines = [f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.relative_to(out).as_posix()}" for p in files]
    (out / "MANIFEST.sha256").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(f"{len(files)} files, {sum(p.stat().st_size for p in files) / 1e6:.1f} MB, {len(denied)} withheld -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
