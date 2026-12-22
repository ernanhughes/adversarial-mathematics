"""Mathematical research memory: append-only, hash-chained, evidence-graded.

Stores strategies, routes, failures, corrections, lemmas, counterexamples, decisions
and open questions - never chat transcripts. Every record carries a standing; only
evidence-backed records are retrievable as verified knowledge. Proof source text is
never returned into a generation context (only representations, lemma names and
diagnoses), so sealed references cannot leak through memory.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from math_engine.ap.records import sealed, sha, unseal
from math_engine.ap02.routes import compare
from math_engine.canonical import derived_id

STANDINGS = (
    "proposed_observation",  # model said it
    "structurally_supported",  # deterministic analysis supports it
    "kernel_verified",  # a kernel accepted it against the frozen statement
    "solver_supported_counterexample",  # exact re-evaluation validated a witness
    "independently_qualified_correspondence",
    "human_reviewed",
)
KINDS = (
    "strategy",
    "route",
    "attempt",
    "failure",
    "correction",
    "lemma",
    "counterexample",
    "observation",
    "decision",
    "open_question",
    "promotion",
    "supersession",
)
VERIFIED = {
    "kernel_verified",
    "solver_supported_counterexample",
    "independently_qualified_correspondence",
    "human_reviewed",
}


class MemoryIntegrityError(ValueError):
    pass


class ResearchMemory:
    def __init__(self, directory: Path):
        self.directory = directory
        self.path = directory / "records.jsonl"
        directory.mkdir(parents=True, exist_ok=True)
        self.records = self._load()

    def _load(self) -> list[dict]:
        if not self.path.is_file():
            return []
        records, previous = [], None
        for number, line in enumerate(self.path.read_text(encoding="utf-8").splitlines(), 1):
            try:
                record = unseal(json.loads(line))
            except (ValueError, json.JSONDecodeError) as exc:
                raise MemoryIntegrityError(f"record {number}: {exc}") from exc
            if record.get("previous") != previous:
                raise MemoryIntegrityError(f"record {number}: hash chain broken")
            previous = json.loads(line)["content_sha256"]
            records.append(record)
        return records

    def append(
        self,
        kind: str,
        claim: str | None,
        standing: str,
        payload: dict,
        evidence: list[dict] | None = None,
        source: str = "",
    ) -> dict:
        if kind not in KINDS or standing not in STANDINGS:
            raise ValueError(f"invalid kind/standing {kind}/{standing}")
        for item in evidence or []:
            path = Path(item["path"])
            if path.is_file() and item.get("sha256") and sha(path) != item["sha256"]:
                raise ValueError(f"evidence changed: {path}")
        if standing in VERIFIED and not evidence:
            raise ValueError("verified standing requires evidence references")
        previous = None
        if self.path.is_file() and self.records:
            last = self.path.read_text(encoding="utf-8").splitlines()[-1]
            previous = json.loads(last)["content_sha256"]
        body = {
            "kind": kind,
            "claim": claim,
            "standing": standing,
            "payload": payload,
            "evidence": evidence or [],
            "source": source,
        }
        record = {
            "record_id": derived_id(f"mem-{kind}", body),
            **body,
            "recorded_at": datetime.now(UTC).isoformat(),
            "previous": previous,
        }
        if any(r["record_id"] == record["record_id"] for r in self.records):
            return next(r for r in self.records if r["record_id"] == record["record_id"])
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(sealed(record), ensure_ascii=False) + "\n")
        self.records.append(record)
        return record

    # ------------------------------------------------------------- retrieval
    def query(
        self, *, kind=None, claim=None, standing=None, verified_only=False, where=None
    ) -> list[dict]:
        out = []
        for r in self.records:
            if kind and r["kind"] != kind:
                continue
            if claim and r["claim"] != claim:
                continue
            if standing and r["standing"] != standing:
                continue
            if verified_only and r["standing"] not in VERIFIED:
                continue
            if where and not where(r):
                continue
            out.append(r)
        return out

    def tried(self, claim: str) -> list[dict]:
        return self.query(kind="strategy", claim=claim)

    def verified_routes(self, claim: str) -> list[dict]:
        return self.query(kind="route", claim=claim, verified_only=True)

    def failures(self, claim: str | None = None, category: str | None = None) -> list[dict]:
        return self.query(
            kind="failure",
            claim=claim,
            where=(
                None if category is None else lambda r: r["payload"].get("category") == category
            ),
        )

    def lemmas(self, claim: str | None = None) -> list[dict]:
        return self.query(kind="lemma", claim=claim, verified_only=True)

    def duplicates_of(self, claim: str, route_features: dict) -> list[dict]:
        hits = []
        for r in self.verified_routes(claim):
            verdict = compare(route_features, r["payload"]["features"])
            if verdict["classification"] == "same_route":
                hits.append({"record_id": r["record_id"], **verdict})
        return hits

    def related(self, route_features: dict, exclude_claim: str | None = None) -> list[dict]:
        """Routes on other claims sharing factor basis or library lemmas."""
        basis = set(route_features.get("factor_basis", []))
        lemmas = set(route_features.get("library_lemmas", []))
        out = []
        for r in self.query(kind="route", verified_only=True):
            if r["claim"] == exclude_claim:
                continue
            f = r["payload"]["features"]
            shared_b, shared_l = basis & set(f["factor_basis"]), lemmas & set(f["library_lemmas"])
            if shared_b or shared_l:
                out.append(
                    {
                        "record_id": r["record_id"],
                        "claim": r["claim"],
                        "shared_factor_basis": sorted(shared_b),
                        "shared_lemmas": sorted(shared_l),
                    }
                )
        return out

    def context(self, claim: str, limit: int = 12) -> tuple[str, list[str]]:
        """Bounded prompt context: representations and diagnoses, never proof source."""
        used, lines = [], []
        for r in self.verified_routes(claim)[:limit]:
            f = r["payload"]["features"]
            used.append(r["record_id"])
            lines.append(
                f"- VERIFIED ROUTE {r['record_id'][:20]}: passes through "
                f"{f['intermediate_expressions'] or 'no explicit intermediate'}; factor basis "
                f"{f['factor_basis']}; lemmas {f['library_lemmas'][:6]}. Another proof through "
                f"the same representation will NOT count as a new route."
            )
        for r in self.failures(claim)[:limit]:
            used.append(r["record_id"])
            p = r["payload"]
            lines.append(
                f"- FAILED ({p.get('category')}): strategy '{p.get('family')}' - "
                f"{p.get('summary', '')[:200]}"
            )
        seen: set[str] = set()
        for r in self.query(kind="counterexample", claim=claim, verified_only=True):
            p = r["payload"]
            if p.get("description") in seen or len(seen) >= limit:
                continue  # same obstruction re-validated by a later run: cite it once
            seen.add(p.get("description"))
            used.append(r["record_id"])
            lines.append(
                f"- OBSTRUCTION: {p.get('description')} (validated witness "
                f"{p.get('witness')}). A route relying only on that premise set fails."
            )
        for r in self.query(
            kind="observation",
            claim=claim,
            where=lambda r: r["payload"].get("type") == "route_collapse",
        )[:limit]:
            used.append(r["record_id"])
            lines.append(f"- COLLAPSE: {r['payload'].get('summary')}")
        return ("\n".join(lines) or "- (no prior records for this claim)"), used
