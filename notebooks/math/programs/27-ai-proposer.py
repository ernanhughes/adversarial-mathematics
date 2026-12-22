"""AI as proposer, not authority: every proposal goes through an exact check (standard library only).

The 'proposals' are a fixed list standing in for an assistant's suggestions, written to
show the failure modes the book records: confident and wrong, right, and duplicated.
"""
import hashlib
import re

PROPOSALS = [
    ("F5 = 2^32 + 1 is divisible by 641", lambda: (2 ** 32 + 1) % 641 == 0),
    ("F5 = 2^32 + 1 is divisible by 643", lambda: (2 ** 32 + 1) % 643 == 0),
    ("F6 = 2^64 + 1 = 274177 × 67280421310721", lambda: 2 ** 64 + 1 == 274177 * 67280421310721),
    ("65537 = 2^16 + 1 is composite", lambda: any(65537 % d == 0 for d in range(2, 257))),
    ("every Fermat number up to F4 is prime",
     lambda: all(all((2 ** 2 ** n + 1) % d for d in range(2, int((2 ** 2 ** n + 1) ** 0.5) + 1)) for n in range(5))),
]

print("Each proposal is accepted only if the exact check agrees:")
for text, check in PROPOSALS:
    print(f"  {'ACCEPT' if check() else 'reject'}  {text}")

print("\nMeasuring the wrong thing: three 'distinct proofs' that are one text")
proofs = [
    "theorem t : 0 + n = n := Nat.zero_add n",
    "theorem t : 0 + n = n :=  Nat.zero_add n",
    "theorem t :\n  0 + n = n := Nat.zero_add n",
]
norm = lambda s: re.sub(r"\s+", " ", s).strip()
raw = {hashlib.sha256(p.encode()).hexdigest()[:12] for p in proofs}
canonical = {hashlib.sha256(norm(p).encode()).hexdigest()[:12] for p in proofs}
print(f"  distinct by raw hash: {len(raw)}; distinct after collapsing whitespace: {len(canonical)}")
print("\nThe rule: a proposal is evidence only after a check that could have rejected it.")
