"""Bind a run to its source revision and detect relevant mid-run repository movement.

Dependency-scope changes invalidate the run (it stops and keeps completed evidence).
HEAD movement with an unchanged dependency scope is recorded, not treated as failure:
other authorised workflows may commit concurrently.
"""

from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path

DEFAULT_SCOPE = (
    "src/math_engine",
    "formal/lean/lake-manifest.json",
    "experiments/investigations/math-ap-01/protection.json",
)


class SourceChanged(RuntimeError):
    def __init__(self, paths):
        super().__init__(f"source_changed: {sorted(paths)[:8]}")
        self.paths = sorted(paths)


def _git(root: Path, *args) -> str | None:
    try:
        return subprocess.run(
            ["git", *args], cwd=root, capture_output=True, text=True, timeout=30, check=True
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None


class SourceSnapshot:
    def __init__(self, root: Path, extra: tuple[str, ...] = ()):
        self.root = root
        # Empty or root-level entries would hash the whole checkout (.venv, .lake): refuse.
        entries = [e for e in (*DEFAULT_SCOPE, *extra) if e and e.strip("./\\")]
        self.scope = tuple(dict.fromkeys(entries))
        self.events: list[dict] = []
        self.files = self._fingerprint()
        self.head = _git(root, "rev-parse", "HEAD")
        self.record = {
            "head": self.head,
            "branch": _git(root, "rev-parse", "--abbrev-ref", "HEAD"),
            "dirty_in_scope": (
                _git(root, "status", "--porcelain", "--", *self.scope) or ""
            ).splitlines(),
            "scope": list(self.scope),
            "tree_fingerprint": hashlib.sha256(
                "\n".join(f"{k}:{v}" for k, v in sorted(self.files.items())).encode()
            ).hexdigest(),
            "files": len(self.files),
        }

    def _fingerprint(self) -> dict[str, str]:
        out = {}
        for entry in self.scope:
            path = self.root / entry
            paths = sorted(path.rglob("*.py")) if path.is_dir() else [path]
            for p in paths:
                if p.is_file() and "__pycache__" not in p.parts:
                    out[p.relative_to(self.root).as_posix()] = hashlib.sha256(
                        p.read_bytes()
                    ).hexdigest()
        return out

    def guard(self, where: str) -> None:
        now = self._fingerprint()
        changed = {k for k in set(now) | set(self.files) if now.get(k) != self.files.get(k)}
        if changed:
            self.events.append(
                {"where": where, "type": "dependency_scope_changed", "paths": sorted(changed)}
            )
            raise SourceChanged(changed)
        head = _git(self.root, "rev-parse", "HEAD")
        if head != self.head:
            self.events.append(
                {
                    "where": where,
                    "type": "repository_moved_outside_scope",
                    "from": self.head,
                    "to": head,
                }
            )
            self.head = head
