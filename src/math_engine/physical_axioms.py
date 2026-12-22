"""Exact kernel axiom policies for the R4 composed physical theorem."""

from __future__ import annotations

EXPECTED_LEAN_PHYSICAL_AXIOMS = {
    "lorentzIntervalInvariantPhysical": frozenset(
        {"propext", "Classical.choice", "Quot.sound"}
    ),
}

EXPECTED_ROCQ_PHYSICAL_AXIOMS = {
    "lorentz_interval_invariant_physical": frozenset(
        {
            "ClassicalDedekindReals.sig_not_dec",
            "ClassicalDedekindReals.sig_forall_dec",
            "FunctionalExtensionality.functional_extensionality_dep",
        }
    ),
}


def physical_axiom_errors(
    system: str, theorem: str, observed: list[str]
) -> tuple[str, ...]:
    policies = (
        EXPECTED_LEAN_PHYSICAL_AXIOMS
        if system == "lean"
        else EXPECTED_ROCQ_PHYSICAL_AXIOMS
    )
    expected = policies.get(theorem)
    if expected is None:
        return (f"{system}: no physical kernel-axiom policy for {theorem!r}",)
    observed_set = set(observed)
    errors: list[str] = []
    missing = sorted(expected - observed_set)
    unexpected = sorted(observed_set - expected)
    if missing:
        errors.append(f"{system} {theorem}: missing expected axioms {missing}")
    if unexpected:
        errors.append(f"{system} {theorem}: unexpected axioms {unexpected}")
    return tuple(errors)


def expected_physical_axiom_sets() -> dict[str, dict[str, list[str]]]:
    return {
        "lean": {
            theorem: sorted(axioms)
            for theorem, axioms in EXPECTED_LEAN_PHYSICAL_AXIOMS.items()
        },
        "rocq": {
            theorem: sorted(axioms)
            for theorem, axioms in EXPECTED_ROCQ_PHYSICAL_AXIOMS.items()
        },
    }
