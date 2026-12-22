"""Statuses and approvals: the runner's rules, applied to six situations (standard library only).

The order of the rules and the four conditions on an approval are those of
`math-engine proof`; the situations are made up to exercise them.
"""
APPROVING_ROLES = {"user", "human"}
CONTRACT_SHA = "ef384bbf…"            # the contract a run used (shortened)
CORR = "N1-CORR-01"


def valid_approvals(records):
    return [a for a in records
            if a.get("reviewer_role") in APPROVING_ROLES
            and a.get("decision") == "approve"
            and a.get("correspondence") == CORR
            and a.get("contract_sha256") == CONTRACT_SHA]


def status(all_passed, all_systems, pinned, records, prefix="kernel_checked"):
    if not all_passed:
        return "run_failed"
    if not all_systems:
        return "partial_run"
    if not pinned:
        return "checked_unpinned"
    return f"{prefix}_correspondence_{'approved' if valid_approvals(records) else 'pending'}"


author = {"reviewer_role": "user", "decision": "approve", "correspondence": CORR, "contract_sha256": CONTRACT_SHA}
cases = [
    ("Fermat, before approval", True, True, True, []),
    ("Fermat, after the author approves", True, True, True, [author]),
    ("approval written by an AI assistant", True, True, True, [{**author, "reviewer_role": "assistant"}]),
    ("approval of an older contract", True, True, True, [{**author, "contract_sha256": "0b7c41…"}]),
    ("approved, but a control failed", False, True, True, [author]),
    ("approved, but rehearsed on other tools", True, True, False, [author]),
    ("approved, but only Lean was run", True, False, True, [author]),
]
for name, passed, systems, pinned, records in cases:
    print(f"{name:40} -> {status(passed, systems, pinned, records)}")
print("\nThe first rule that applies wins: an approval never outweighs a failure or upgrades a rehearsal.")
