"""What Lean's kernel certified about the Grasshopper artifact, re-derived from its axioms.

The data below is what `#print axioms` reported for each declaration in the five
variants of the 2026-11-13 audit (Lean 4.28.0), plus the number of error lines in
each log. Declaration names and axiom lists only: the artifact itself is not
reproduced. Standard library only.
"""
STANDARD = {"propext", "Classical.choice", "Quot.sound"}
CLEAN = sorted(STANDARD)
SORRY = CLEAN + ["sorryAx"]
HELPERS = ["PS_last", "PS_swap", "PS_swap_eq", "maximizer_swap_in_M"]

RECORDED = {   # variant: (error lines, {declaration: axioms})
    "original": (0, {**{h: CLEAN for h in HELPERS}, "grasshopper": SORRY, "n3_bind_grasshopper": SORRY}),
    "without_main": (0, {h: CLEAN for h in HELPERS}),
    "hidden_sorry": (0, {"PS_last": CLEAN, "PS_swap": CLEAN, "PS_swap_eq": SORRY,
                         "maximizer_swap_in_M": SORRY, "grasshopper": SORRY}),
    "changed_statement": (2, {"PS_last": CLEAN, "PS_swap": CLEAN, "PS_swap_eq": SORRY,
                              "maximizer_swap_in_M": SORRY, "grasshopper": SORRY}),
    "substitution": (1, {**{h: CLEAN for h in HELPERS}, "grasshopper": CLEAN, "n3_bind_grasshopper": SORRY}),
}


def clean(axioms):
    return set(axioms) <= STANDARD


for variant, (errors, decls) in RECORDED.items():
    on_sorry = [d for d, ax in decls.items() if "sorryAx" in ax]
    print(f"{variant:18} errors {errors}  resting on sorryAx: {', '.join(on_sorry) or 'none'}")

o_err, o = RECORDED["original"]
h_err, h = RECORDED["hidden_sorry"]
c_err, _ = RECORDED["changed_statement"]
s_err, s = RECORDED["substitution"]
findings = {
    "original: the four helpers are axiom-clean": all(clean(o[x]) for x in HELPERS),
    "original: the main theorem rests on sorryAx": "sorryAx" in o["grasshopper"],
    "hidden gap reaches PS_swap_eq and maximizer_swap_in_M only":
        [x for x in HELPERS if not clean(h[x])] == ["PS_swap_eq", "maximizer_swap_in_M"],
    "changed helper statement is refused by the kernel": c_err > 0,
    "substituted main theorem is clean but does not bind": clean(s["grasshopper"]) and s_err > 0,
}
print()
for name, ok in findings.items():
    print(f"  {'yes' if ok else 'NO ':3}  {name}")
print()
# Failure control: the claim 'the artifact proves its main theorem' must be refused.
print(f"control: main theorem axiom-clean in the original? {clean(o['grasshopper'])} -> claim refused")
