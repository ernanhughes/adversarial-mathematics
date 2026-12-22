"""Deterministic, fail-closed adapter registry."""

from __future__ import annotations

from collections.abc import Iterable

from math_engine.adapters.protocol import Adapter, AdapterDescriptor, AdapterError
from math_engine.validation_profiles import CheckSystem, ValidationCheck


class AdapterRegistry:
    """An explicit registry; registration is not evidence and never executes code."""

    def __init__(self, adapters: Iterable[Adapter] = ()) -> None:
        self._adapters: dict[str, Adapter] = {}
        self._probe_systems: dict[str, str] = {}
        self._frozen = False
        for adapter in adapters:
            self.register(adapter)

    @property
    def frozen(self) -> bool:
        return self._frozen

    def freeze(self) -> None:
        """Prevent further registration for the duration of a run."""

        self._frozen = True

    def register(self, adapter: Adapter) -> None:
        if self._frozen:
            raise AdapterError("adapter registry is frozen")
        descriptor = getattr(adapter, "descriptor", None)
        if not isinstance(descriptor, AdapterDescriptor):
            raise AdapterError("adapter does not expose an AdapterDescriptor")
        if not callable(getattr(adapter, "probe", None)):
            raise AdapterError(f"{descriptor.adapter_id} has no probe()")
        if not callable(getattr(adapter, "execute", None)):
            raise AdapterError(f"{descriptor.adapter_id} has no execute()")
        if descriptor.adapter_id in self._adapters:
            raise AdapterError(f"duplicate adapter ID: {descriptor.adapter_id}")
        existing_system = self._probe_systems.get(descriptor.probe_key)
        if existing_system is not None and existing_system != descriptor.system:
            raise AdapterError(
                f"probe key {descriptor.probe_key!r} is shared by systems "
                f"{existing_system!r} and {descriptor.system!r}"
            )
        self._adapters[descriptor.adapter_id] = adapter
        self._probe_systems[descriptor.probe_key] = descriptor.system

    def resolve(self, adapter_id: str) -> Adapter:
        try:
            return self._adapters[adapter_id]
        except KeyError as exc:
            raise AdapterError(f"unknown adapter ID: {adapter_id}") from exc

    def descriptors(self) -> tuple[AdapterDescriptor, ...]:
        return tuple(
            self._adapters[key].descriptor for key in sorted(self._adapters)
        )

    def list_summary(self) -> list[dict[str, object]]:
        return [descriptor.summary() for descriptor in self.descriptors()]

    def probe_system(self, probe_key: str) -> str:
        try:
            return self._probe_systems[probe_key]
        except KeyError as exc:
            raise AdapterError(f"unknown probe key: {probe_key}") from exc

    @staticmethod
    def validate_check_binding(
        adapter: Adapter,
        check: ValidationCheck,
        claim_id: str,
    ) -> None:
        """Validate declarative compatibility without executing the adapter."""

        descriptor = adapter.descriptor
        if check.system is not CheckSystem.ANY and descriptor.system != check.system.value:
            raise AdapterError(
                f"{descriptor.adapter_id}: adapter system {descriptor.system!r} "
                f"does not match check system {check.system.value!r}"
            )
        if descriptor.dependency_family is not check.dependency_family:
            raise AdapterError(
                f"{descriptor.adapter_id}: dependency family "
                f"{descriptor.dependency_family.value!r} does not match check "
                f"{check.dependency_family.value!r}"
            )
        if check.purpose not in descriptor.supported_purposes:
            raise AdapterError(
                f"{descriptor.adapter_id}: unsupported validation purpose "
                f"{check.purpose.value!r}"
            )
        if claim_id not in descriptor.supported_claim_ids:
            raise AdapterError(
                f"{descriptor.adapter_id}: claim {claim_id!r} is not supported"
            )

    def __len__(self) -> int:
        return len(self._adapters)
