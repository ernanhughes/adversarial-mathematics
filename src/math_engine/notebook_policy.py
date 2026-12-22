"""Neutral trusted-cell policy for P4 notebook rendering and execution."""

from __future__ import annotations

import ast
import re

CODE_ROLES = ("integrity", "summary")
ALLOWED_IMPORTS = frozenset(
    {
        "hashlib",
        "pathlib",
        "math_engine.external_sources",
        "math_engine.notebook_projection",
        "math_engine.reconstruction_notebook",
        "math_engine.repair_notebook",
        "math_engine.p8_notebook",
        "math_engine.p9_notebook",
        "math_engine.p10a_notebook",
        "math_engine.p10b_notebook",
    }
)
FORBIDDEN_MARKDOWN = (
    "<script",
    "<iframe",
    "javascript:",
)
FORBIDDEN_MARKDOWN_PATTERNS = (
    re.compile(r"<[^>]+\son(?:error|load)\s*="),
)


def fence_marker(line: str) -> str | None:
    stripped = line.strip()
    if not stripped:
        return None
    character = stripped[0]
    if character not in {"`", "~"}:
        return None
    count = 0
    while count < len(stripped) and stripped[count] == character:
        count += 1
    return character * count if count >= 3 else None


def without_fenced_blocks(source: str) -> str:
    """Remove fenced code blocks before checking for raw Markdown HTML."""

    lines: list[str] = []
    fence: str | None = None
    for line in source.splitlines():
        marker = fence_marker(line)
        if fence is None:
            if marker is not None:
                fence = marker
                continue
            lines.append(line)
            continue
        if marker is not None and marker[0] == fence[0] and len(marker) >= len(fence):
            fence = None
    return "\n".join(lines)


def audit_code_cells(notebook) -> tuple[str, ...]:
    """Statically reject code cells outside the engine-owned template policy."""

    errors: list[str] = []
    forbidden_names = {
        "subprocess",
        "socket",
        "requests",
        "urllib",
        "httpx",
        "aiohttp",
        "importlib",
        "os",
        "shutil",
        "eval",
        "exec",
        "compile",
        "__import__",
        "open",
        "input",
        "breakpoint",
        "globals",
        "locals",
        "vars",
        "setattr",
        "delattr",
        "getattr",
        "__builtins__",
    }
    forbidden_attributes = {
        "popen",
        "connect",
        "request",
        "urlopen",
        "run",
        "call",
        "check_output",
        "check_call",
        "write_text",
        "write_bytes",
        "unlink",
        "mkdir",
        "rename",
        "replace",
        "remove",
        "rmdir",
        "chmod",
        "chown",
        "spawn",
        "fork",
        "execv",
        "eval",
        "exec",
        "compile",
        "open",
        "socket",
        "send",
        "recv",
        "put",
        "post",
        "__class__",
        "__subclasses__",
        "__globals__",
        "__builtins__",
        "__getattribute__",
        "__dict__",
    }
    forbidden_strings = {
        "math_engine.adapters",
        "subprocess",
        "socket",
        "http://",
        "https://",
        "os.system",
        "__import__",
    }
    code_cells = [cell for cell in notebook.cells if cell.cell_type == "code"]
    roles = [cell.metadata.get("p4_role") for cell in code_cells]
    if roles != list(CODE_ROLES):
        errors.append("unexpected code-cell roles or count")
    for cell in notebook.cells:
        if cell.cell_type == "markdown":
            unfenced = without_fenced_blocks(cell.source)
            lowered = unfenced.lower()
            for marker in FORBIDDEN_MARKDOWN:
                if marker in lowered:
                    errors.append(f"{cell.id}: raw executable Markdown is forbidden")
            for pattern in FORBIDDEN_MARKDOWN_PATTERNS:
                if pattern.search(unfenced):
                    errors.append(f"{cell.id}: raw HTML event handler is forbidden")
            continue
        if cell.cell_type != "code":
            errors.append(f"{cell.id}: unsupported cell type")
            continue
        source = cell.source
        for line in source.splitlines():
            if line.lstrip().startswith(("!", "%", "?")):
                errors.append(f"{cell.id}: shell or magic syntax is forbidden")
        try:
            tree = ast.parse(source)
        except SyntaxError as exc:
            errors.append(f"{cell.id}: code cell does not parse: {exc}")
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name not in ALLOWED_IMPORTS:
                        errors.append(f"{cell.id}: import {alias.name!r} is forbidden")
            elif isinstance(node, ast.ImportFrom):
                module = node.module or ""
                if node.level or module not in ALLOWED_IMPORTS:
                    errors.append(f"{cell.id}: import from {module!r} is forbidden")
            elif isinstance(node, ast.Name) and node.id in forbidden_names:
                errors.append(f"{cell.id}: name {node.id!r} is forbidden")
            elif isinstance(node, ast.Attribute) and node.attr in forbidden_attributes:
                errors.append(f"{cell.id}: attribute {node.attr!r} is forbidden")
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                for marker in forbidden_strings:
                    if marker in node.value:
                        errors.append(f"{cell.id}: string {marker!r} is forbidden")
    return tuple(errors)
