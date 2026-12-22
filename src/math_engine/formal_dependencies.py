"""Exact standard-library dependency policies for the MATH01 proofs."""

from __future__ import annotations

EXPECTED_LEAN_DEPENDENCIES = {
    "lorentzIntervalInvariantAlgebraic": frozenset(
        {"propext", "Classical.choice", "Quot.sound"}
    ),
    "gammaRelationOfDefinition": frozenset(
        {"propext", "Classical.choice", "Quot.sound"}
    ),
}

EXPECTED_ROCQ_DEPENDENCIES = {
    "lorentz_interval_invariant_algebraic": frozenset(
        {
            "ClassicalDedekindReals.sig_forall_dec",
            "FunctionalExtensionality.functional_extensionality_dep",
        }
    ),
    "gamma_relation_of_definition": frozenset(
        {
            "ClassicalDedekindReals.sig_forall_dec",
            "ClassicalDedekindReals.sig_not_dec",
            "FunctionalExtensionality.functional_extensionality_dep",
        }
    ),
}


def dependency_errors(
    system: str, theorem: str, observed: list[str]
) -> tuple[str, ...]:
    policies = (
        EXPECTED_LEAN_DEPENDENCIES
        if system == "lean"
        else EXPECTED_ROCQ_DEPENDENCIES
    )
    expected = policies.get(theorem)
    if expected is None:
        return (f"{system}: no expected dependency policy for {theorem!r}",)
    observed_set = set(observed)
    errors: list[str] = []
    missing = sorted(expected - observed_set)
    unexpected = sorted(observed_set - expected)
    if missing:
        errors.append(f"{system} {theorem}: missing expected dependencies {missing}")
    if unexpected:
        errors.append(f"{system} {theorem}: unexpected dependencies {unexpected}")
    return tuple(errors)


def expected_dependency_sets() -> dict[str, dict[str, list[str]]]:
    return {
        "lean": {
            theorem: sorted(dependencies)
            for theorem, dependencies in EXPECTED_LEAN_DEPENDENCIES.items()
        },
        "rocq": {
            theorem: sorted(dependencies)
            for theorem, dependencies in EXPECTED_ROCQ_DEPENDENCIES.items()
        },
    }
