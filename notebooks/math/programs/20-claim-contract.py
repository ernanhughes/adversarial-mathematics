"""The claim contract: statements pinned, and pinned by hash (standard library only).

A cut-down contract in the shape of the laboratory's investigation.json. The real
runner records sha256 of the contract file's bytes; so does this program.
"""
import hashlib
import json

contract = {
    "id": "DEMO-01",
    "contract_version": 1,
    "claim": "For every natural number n, 2^(2^n) + 1 is prime.",
    "statements": {"P01": "2 ^ (2 ^ 5) + 1 = 641 * 6700417", "P02": "¬ Nat.Prime (2 ^ (2 ^ 5) + 1)"},
    "checks": [{"id": "compute", "expect_stdout": "refuted"}],
    "controls": [{"id": "wrong-divisor", "change": "641 -> 643", "expect": "rejected"}],
    "correspondence": {"id": "DEMO-CORR-01", "status": "pending"},
}


def file_bytes(c):
    return (json.dumps(c, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def sha(c):
    return hashlib.sha256(file_bytes(c)).hexdigest()


h1 = sha(contract)
print(f"contract version 1, sha256 {h1}")

approval = {"reviewer_role": "user", "decision": "approve", "correspondence": "DEMO-CORR-01", "contract_sha256": h1}
print(f"an approval recorded against it applies: {approval['contract_sha256'] == h1}")

edited = json.loads(json.dumps(contract))
edited["statements"]["P02"] = "¬ Nat.Prime (2 ^ (2 ^ 4) + 1)"           # n = 4: 65537, which IS prime
h2 = sha(edited)
print(f"\nedit one statement: sha256 {h2}")
print(f"the old approval applies to the edited contract: {approval['contract_sha256'] == h2}  -> status falls back to pending")

spaced = file_bytes(contract).replace(b'"id": "DEMO-01"', b'"id":  "DEMO-01"')
print(f"\nadd one space: sha256 {hashlib.sha256(spaced).hexdigest()}")
print("a hash pins the bytes, not the meaning: any change at all is a new version.")

print("\nWhat a contract cannot do: the hash shows which contract a run used, not that it is right.")
print("The edited P02 says 65537 is not prime. It has no divisor from 2 to 256:",
      all(65537 % d for d in range(2, 257)), "-- so 65537 is prime, and P02 would be refuted.")
