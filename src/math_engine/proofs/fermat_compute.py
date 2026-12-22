"""Independent computation for N1-FERMAT-01.

Two routes that share no code with the proof kernels: plain Python integer
arithmetic, and SymPy's factorization and primality tests. Prints one JSON
object. Exit 0 when the divisor and cofactor are right, 1 when they are not.

    python -m math_engine.proofs.fermat_compute --divisor 641 --cofactor 6700417
"""

from __future__ import annotations

import argparse
import json
import sys


def fermat(n: int) -> int:
    return 2 ** (2**n) + 1


def check(divisor: int, cofactor: int) -> dict:
    import sympy

    f5 = fermat(5)
    divides = f5 % divisor == 0
    first_five = {n: bool(sympy.isprime(fermat(n))) for n in range(5)}
    factors = {str(p): e for p, e in sympy.factorint(f5).items()}
    record = {
        "schema": "n1-fermat-compute/1",
        "sympy": sympy.__version__,
        "python": sys.version.split()[0],
        "values": {str(n): fermat(n) for n in range(6)},
        "first_five_prime": {str(n): v for n, v in first_five.items()},
        "f5": f5,
        "divisor": divisor,
        "cofactor": cofactor,
        "remainder": f5 % divisor,
        "product_matches": divisor * cofactor == f5,
        "nontrivial": 1 < divisor < f5,
        "sympy_factorint": factors,
        "cofactor_prime": bool(sympy.isprime(cofactor)),
    }
    ok = (
        divides
        and record["product_matches"]
        and record["nontrivial"]
        and all(first_five.values())
        and factors == {"641": 1, "6700417": 1}
    )
    record["verdict"] = "refuted" if ok else "not_established"
    if not divides:
        record["message"] = f"{divisor} does not divide 2^(2^5) + 1 (remainder {f5 % divisor})"
    elif not record["product_matches"]:
        record["message"] = f"{divisor} * {cofactor} != 2^(2^5) + 1"
    return record


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="fermat_compute")
    parser.add_argument("--divisor", type=int, required=True)
    parser.add_argument("--cofactor", type=int, required=True)
    args = parser.parse_args(argv)
    record = check(args.divisor, args.cofactor)
    print(json.dumps(record, indent=2))
    return 0 if record["verdict"] == "refuted" else 1


if __name__ == "__main__":
    raise SystemExit(main())
