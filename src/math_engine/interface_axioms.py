"""Exact kernel axiom policies for the R3 interface theorems."""

from __future__ import annotations

EXPECTED_LEAN_INTERFACE_AXIOMS = {
    "lorentzIntervalInvariantCommRing": frozenset({"propext", "Quot.sound"}),
    "gammaRelationOfDefinitionAbstract": frozenset(
        {"propext", "Classical.choice", "Quot.sound"}
    ),
}

EXPECTED_ROCQ_INTERFACE_AXIOMS = {
    "lorentz_interval_invariant_cring": frozenset(),
    "gamma_relation_of_definition_abstract": frozenset(
        {
            "ClassicalDedekindReals.sig_forall_dec",
            "FunctionalExtensionality.functional_extensionality_dep",
        }
    ),
}


def interface_axiom_errors(
    system: str, theorem: str, observed: list[str]
) -> tuple[str, ...]:
    policies = (
        EXPECTED_LEAN_INTERFACE_AXIOMS
        if system == "lean"
        else EXPECTED_ROCQ_INTERFACE_AXIOMS
    )
    expected = policies.get(theorem)
    if expected is None:
        return (f"{system}: no interface kernel-axiom policy for {theorem!r}",)
    observed_set = set(observed)
    errors: list[str] = []
    missing = sorted(expected - observed_set)
    unexpected = sorted(observed_set - expected)
    if missing:
        errors.append(f"{system} {theorem}: missing expected axioms {missing}")
    if unexpected:
        errors.append(f"{system} {theorem}: unexpected axioms {unexpected}")
    return tuple(errors)


def expected_interface_axiom_sets() -> dict[str, dict[str, list[str]]]:
    return {
        "lean": {
            theorem: sorted(axioms)
            for theorem, axioms in EXPECTED_LEAN_INTERFACE_AXIOMS.items()
        },
        "rocq": {
            theorem: sorted(axioms)
            for theorem, axioms in EXPECTED_ROCQ_INTERFACE_AXIOMS.items()
        },
    }
