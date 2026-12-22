"""Failure controls: a check that cannot fail proves nothing (standard library only).

The 'proof file' is a list of lines; the checker evaluates each claimed equation exactly,
like Lean's `decide`, and reports the line that failed.
"""
PROOF = [
    "# Euler's witness against Fermat",
    "2 ** (2 ** 5) + 1 == 641 * 6700417",
    "(2 ** (2 ** 5) + 1) % 641 == 0",
]


def check(lines):
    for number, line in enumerate(lines, 1):
        if line.startswith("#"):
            continue
        if not eval(line, {"__builtins__": {}}):
            return f"line {number}: proposition is false: {line}"
    return "accepted"


def mutate(old, new):
    return [line.replace(old, new) for line in PROOF]


print(f"the proof:            {check(PROOF)}")
CONTROLS = {
    "wrong-divisor 643": (mutate("641", "643"), "line 2"),
    "wrong-cofactor":     (mutate("6700417", "6700419"), "line 2"),
    "wrong-index n=4":    (mutate("2 ** 5", "2 ** 4"), "line 2"),
}
print("\ncontrols must be rejected, at the line that was changed:")
for name, (lines, where) in CONTROLS.items():
    verdict = check(lines)
    right_reason = verdict.startswith(where)
    print(f"  {name:18} right place: {right_reason!s:5} {verdict}")


def run_control(lines, checker, expect_text=None):
    """A control 'passes' if the run fails (and, when given, says the expected thing)."""
    try:
        verdict = checker(lines)
    except Exception as e:
        verdict = f"crashed: {type(e).__name__}: {e}"
    failed = verdict != "accepted"
    ok = failed and (expect_text is None or expect_text in verdict)
    return ("passed" if ok else "FAILED"), verdict


def chekc(lines):                                    # a mistyped checker: it can never run
    return chekc_impl(lines)                         # noqa: F821


print("\na control that reassures falsely (the checker is misspelt, so it crashes):")
print("  expecting failure only:      ", run_control(CONTROLS["wrong-divisor 643"][0], chekc))
print("  expecting 'proposition is false':", run_control(CONTROLS["wrong-divisor 643"][0], chekc, "proposition is false"))
print("\nand the real checker under the strict control:")
print("  ", run_control(CONTROLS["wrong-divisor 643"][0], check, "proposition is false"))
