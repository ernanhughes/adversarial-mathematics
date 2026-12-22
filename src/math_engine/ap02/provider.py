"""Stage 02 provider: Stage 01's PiProvider with a configurable request timeout.

Stage 01's source is identity-hashed and stays unchanged; this subclass swaps only the
subprocess timeout and charges a timed-out request its enforced reservation (the
pi-budget extension's hard cap) instead of the whole remaining budget.
"""

from __future__ import annotations

import json
import subprocess
import threading

import math_engine.ap.provider as stage01
from math_engine.ap.provider import PiProvider

_LOCK = threading.Lock()


class ProviderTimeout(ValueError):
    """The provider did not answer within the request timeout; usage was reserved."""


class _Subprocess:
    TimeoutExpired = subprocess.TimeoutExpired

    def __init__(self, provider):
        self.provider = provider

    def run(self, argv, **kwargs):
        if kwargs.get("cwd") is not None and argv and argv[0] == "node" and "--print" in argv:
            kwargs["timeout"] = max(
                1, min(self.provider.request_seconds, self.provider.remaining_seconds)
            )
        return subprocess.run(argv, **kwargs)


class Ap02Provider(PiProvider):
    def __init__(self, *args, request_seconds: int = 600, **kwargs):
        super().__init__(*args, **kwargs)
        self.request_seconds = request_seconds

    def generate(self, *, system: str, prompt: str) -> str:
        tokens, cost = self.tokens, self.cost
        with _LOCK:
            original = stage01.subprocess
            stage01.subprocess = _Subprocess(self)
            try:
                return super().generate(system=system, prompt=prompt)
            except subprocess.TimeoutExpired as exc:
                reservation = self.output / f"model-{self.calls:03}" / "reservation.json"
                if reservation.is_file():
                    r = json.loads(reservation.read_text(encoding="utf-8"))
                    self.tokens = tokens + int(r["reserved_tokens"])
                    self.cost = cost + float(r["estimated_cost_upper_bound"])
                # else: parent already reserved the entire remaining allowance
                raise ProviderTimeout(
                    f"provider_timeout_after_{self.request_seconds}s_usage_reserved"
                ) from exc
            finally:
                stage01.subprocess = original
