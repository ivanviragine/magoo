"""Magoo-owned model defaults for review profiles."""

from __future__ import annotations

_DEFAULT_MODELS = {
    "claude": "claude-sonnet-5.5",
    "codex": "gpt-6.2-sol",
    "antigravity-cli": "gemini-4-argon",
    "cursor": "composer-2.5",
    "copilot": "gpt-6.2-sol",
}

_PROFILE_MODELS = {
    "deep": {"claude": "claude-opus-5.5"},
    "paranoid": {"claude": "claude-opus-5.5", "codex": "gpt-6.2-astra"},
}


def default_model(recipe: str, tool: str) -> str | None:
    """Return a concrete catalog ID; custom recipes use the standard defaults."""
    from crossby.data import get_models_for_tool

    model = _PROFILE_MODELS.get(recipe, {}).get(tool) or _DEFAULT_MODELS.get(tool)
    return model if model and model in get_models_for_tool(tool) else None


def default_model_effort(tool: str, model: str, effort: str | None) -> str | None:
    """Retain an inherited effort if the default model and tool can use it."""
    if not effort:
        return None

    from crossby.ai_tools import AbstractAITool
    from crossby.api import AIToolID

    from magoo.engine.catalog import cursor_efforts

    if tool == "cursor":
        return effort if effort in cursor_efforts(model) else None
    caps = AbstractAITool.get(AIToolID(tool)).capabilities()
    return effort if caps.supports_effort and effort in caps.supported_efforts else None
