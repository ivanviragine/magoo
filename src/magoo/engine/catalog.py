"""Crossby tool/model catalog discovery (lazy-loaded to keep CLI startup fast)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

CURSOR_COMPOSER_MODELS = frozenset({"composer-2.5", "composer-2.5-fast"})

_DEFAULT_PREFERENCE: tuple[str, ...] = (
    "claude",
    "codex",
    "antigravity-cli",
    "cursor",
    "copilot",
    "opencode",
)


def model_supports_effort(tool: str | None, model: str | None) -> bool:
    """Whether the model can use the tool's ordinary effort setting."""
    return tool != "cursor" or model not in CURSOR_COMPOSER_MODELS


def tools() -> list[dict[str, Any]]:
    """Every headless tool supported by Crossby, with install status, models, and efforts."""
    from crossby.ai_tools import AbstractAITool
    from crossby.api import AIToolID

    from magoo.engine import routes

    found: list[dict[str, Any]] = []
    for tool in AIToolID:
        try:
            adapter = AbstractAITool.get(tool)
            caps = adapter.capabilities()
            if not caps.supports_headless:
                continue
            models = [
                {
                    "id": model.id,
                    "tier": model.tier.value if model.tier else None,
                    "family": routes.family_of(model.id),
                    "takes_effort": caps.supports_effort
                    and model_supports_effort(tool.value, model.id),
                }
                for model in adapter.get_models()
            ]
            found.append(
                {
                    "id": tool.value,
                    "name": caps.display_name,
                    "installed": shutil.which(caps.binary) is not None,
                    "models": models if caps.supports_model_flag else [],
                    "takes_model": bool(caps.supports_model_flag),
                    "efforts": [e.value for e in caps.supported_efforts]
                    if caps.supports_effort
                    else [],
                }
            )
        except Exception:
            continue
    return found


def default_tool() -> str:
    """Return the first installed headless Crossby tool in preference order, else ``claude``."""
    available = {item["id"]: bool(item["installed"]) for item in tools()}
    for candidate in _DEFAULT_PREFERENCE:
        if available.get(candidate):
            return candidate
    for tool_id, installed in available.items():
        if installed:
            return str(tool_id)
    return "claude"


def skills(root: Path) -> list[str]:
    """Skill folders inside ``root`` containing a ``SKILL.md``."""
    found: set[str] = set()
    for pattern in ("skills/*", "*/skills/*", ".claude/skills/*", ".agents/skills/*"):
        for path in root.glob(f"{pattern}/SKILL.md"):
            found.add(path.parent.relative_to(root).as_posix())
    return sorted(found)


def mcp(root: Path) -> list[str]:
    """Names of MCP servers defined in the project's ``.mcp.json``."""
    try:
        declared = json.loads((root / ".mcp.json").read_text(encoding="utf-8"))["mcpServers"]
    except (OSError, ValueError, KeyError, TypeError):
        return []
    return sorted(declared) if isinstance(declared, dict) else []
