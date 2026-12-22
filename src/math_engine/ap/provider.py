"""Managed Pi CLI implementation of ModelProvider; credentials stay inside Pi."""

from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path

from math_engine.ap.records import Budget, sealed


def json_response(text: str):
    text = text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1].rsplit("```", 1)[0].strip()
    return json.loads(text)


class ModelOutputTruncated(ValueError):
    """Provider stopped on its output cap before emitting answer text; usage was counted."""


class PiProvider:
    """No provider selection override: route follows installed Pi settings."""

    def __init__(self, root: Path, output: Path, budget: Budget, thinking: str | None = None):
        self.root, self.output, self.budget = root, output, budget
        agent = Path(os.environ.get("PI_CODING_AGENT_DIR", Path.home() / ".pi/agent"))
        settings = json.loads((agent / "settings.json").read_text(encoding="utf-8"))
        self.provider_name = settings["defaultProvider"]
        self.model = settings["defaultModel"]
        self.launcher = agent / "bin/pi-launcher.js"
        self.tokens = 0
        self.cost = 0.0
        self.calls = 0
        self.remaining_seconds = budget.seconds
        if not self.launcher.is_file():
            raise ValueError("Managed Pi launcher unavailable")
        self.thinking = thinking
        if thinking is not None:
            # Only pass a reasoning level when this Pi build documents the flag.
            probe = subprocess.run(
                ["node", str(self.launcher), "--help"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=60,
                check=False,
            )
            if "--thinking" not in probe.stdout + probe.stderr:
                self.thinking = None
        self.thinking_requested = thinking

    def generate(self, *, system: str, prompt: str) -> str:
        if self.tokens >= self.budget.tokens or self.cost >= self.budget.cost:
            raise ValueError("model_budget_exhausted")
        if self.calls >= self.budget.model_calls:
            raise ValueError("model_call_budget_exhausted")
        self.calls += 1
        directory = self.output / f"model-{self.calls:03}"
        directory.mkdir(exist_ok=False)
        (directory / "system.txt").write_text(system, encoding="utf-8")
        (directory / "prompt.txt").write_text(prompt, encoding="utf-8")
        argv = [
            "node",
            str(self.launcher),
            "--print",
            "--mode",
            "json",
            "--no-session",
            "--no-tools",
            "--no-mcp",
            "--no-skills",
            "--no-prompt-templates",
            "--no-context-files",
            "--no-approve",
            "--offline",
            *(["--thinking", self.thinking] if self.thinking else []),
            "--extension",
            str(self.root / "experiments/investigations/math-ap-01/pi-budget.ts"),
            "--system-prompt",
            system,
            "--",
            prompt,
        ]
        env = {
            **os.environ,
            "AP01_REMAINING_TOKENS": str(self.budget.tokens - self.tokens),
            "AP01_REMAINING_COST": str(self.budget.cost - self.cost),
            "AP01_OUTPUT_TOKENS": str(self.budget.output_tokens),
            "AP01_RESERVATION_FILE": str(directory / "reservation.json"),
            "PI_TELEMETRY": "0",
        }
        started = time.monotonic()
        # No shell and no model tools. The provider alone handles its own authentication.
        try:
            result = subprocess.run(
                argv,
                cwd=directory,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=max(1, min(180, self.remaining_seconds)),
                check=False,
            )
        except subprocess.TimeoutExpired:
            # Reserve the entire remaining allowance: uncertain provider usage is never free.
            self.tokens = self.budget.tokens
            (directory / "failure.json").write_text(
                json.dumps({"status": "provider_timeout_usage_unknown"}), encoding="utf-8"
            )
            raise
        (directory / "events.jsonl").write_text(result.stdout, encoding="utf-8")
        # stderr may contain provider diagnostics; retain locally, never echo credentials.
        (directory / "stderr.txt").write_text(result.stderr, encoding="utf-8")
        messages = []
        for line in result.stdout.splitlines():
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            message = event.get("message", {})
            if event.get("type") == "message_end" and message.get("role") == "assistant":
                messages.append(message)
        text = "\n".join(
            block["text"]
            for m in messages
            for block in m.get("content", [])
            if block.get("type") == "text"
        )
        usages = [m["usage"] for m in messages if "usage" in m]
        if not usages or not (directory / "reservation.json").is_file():
            self.tokens = self.budget.tokens
            raise ValueError("Pi usage or enforced reservation unavailable; live execution blocked")
        used = sum(
            u.get("totalTokens", 0)
            or sum(u.get(k, 0) for k in ("input", "output", "cacheRead", "cacheWrite"))
            for u in usages
        )
        cost = sum(u.get("cost", {}).get("total", 0) for u in usages)
        self.tokens += used
        self.cost += cost
        record = sealed(
            {
                "generation": "live_pi",
                "provider": self.provider_name,
                "model": self.model,
                "tokens": used,
                "reported_cost": cost,
                "usage": usages,
                "returncode": result.returncode,
                "elapsed_seconds": time.monotonic() - started,
                "command_flags": argv[2 : argv.index("--system-prompt")],
                "stop_reasons": [m.get("stopReason") for m in messages],
                "thinking_requested": self.thinking_requested,
                "thinking_applied": self.thinking,
            }
        )
        (directory / "generation.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
        (directory / "response.txt").write_text(text, encoding="utf-8")
        if (
            not result.returncode
            and not text.strip()
            and any(m.get("stopReason") == "length" for m in messages)
        ):
            raise ModelOutputTruncated("model_output_truncated_before_answer")
        if result.returncode or not text or self.tokens > self.budget.tokens:
            raise ValueError("Pi generation failed or exceeded enforced token budget")
        if self.cost > self.budget.cost:
            raise ValueError("reported_cost_budget_exhausted")
        return text
