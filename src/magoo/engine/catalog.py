"""Crossby tool/model catalog discovery (lazy-loaded to keep CLI startup fast)."""

from __future__ import annotations

import json
import shutil
from functools import lru_cache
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


@lru_cache(maxsize=512)
def cursor_efforts(model: str | None) -> tuple[str, ...]:
    """Return the exact effort levels the bundled Cursor adapter can preserve."""
    if not model:
        return ()
    from crossby.ai_tools import AbstractAITool
    from crossby.ai_tools.headless import HeadlessRequestError
    from crossby.api import AIToolID
    from crossby.models.ai import HeadlessSessionRequest

    adapter = AbstractAITool.get(AIToolID.CURSOR)
    request = HeadlessSessionRequest(prompt="preflight", working_dir=Path.cwd(), model=model)
    efforts = []
    for effort in adapter.capabilities().supported_efforts:
        try:
            # Crossby 0.63 uses this same static check during preflight. Listing
            # a catalog does not need to probe the installed binary per model.
            adapter._validate_headless_requirements(request.model_copy(update={"effort": effort}))
        except HeadlessRequestError:
            continue
        efforts.append(effort.value)
    return tuple(efforts)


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
            efforts = [effort.value for effort in caps.supported_efforts]
            if not caps.supports_effort:
                efforts = []
            models = []
            if caps.supports_model_flag:
                for model in adapter.get_models():
                    choices = list(cursor_efforts(model.id)) if tool is AIToolID.CURSOR else efforts
                    models.append(
                        {
                            "id": model.id,
                            "tier": model.tier.value if model.tier else None,
                            "family": routes.family_of(model.id),
                            "takes_effort": bool(choices),
                            "efforts": choices,
                        }
                    )
            found.append(
                {
                    "id": tool.value,
                    "name": caps.display_name,
                    "installed": shutil.which(caps.binary) is not None,
                    "models": models,
                    "takes_model": bool(caps.supports_model_flag),
                    "efforts": efforts,
                }
            )
        except Exception:
            continue
    return found


def default_tool() -> str:
    """Return the first installed headless Crossby tool in preference order, else ``claude``."""
    available = installed_tools()
    return str(available[0]["id"]) if available else "claude"


def installed_tools() -> list[dict[str, Any]]:
    preferred = {name: index for index, name in enumerate(_DEFAULT_PREFERENCE)}
    return sorted(
        (item for item in tools() if item["installed"]),
        key=lambda item: preferred.get(item["id"], len(preferred)),
    )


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
