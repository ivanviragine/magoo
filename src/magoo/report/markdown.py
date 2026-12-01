"""Render review Markdown for the browser without executing HTML or loading images."""

from __future__ import annotations

from collections.abc import Sequence
from html import escape

from markdown_it import MarkdownIt
from markdown_it.renderer import RendererHTML
from markdown_it.token import Token
from markdown_it.utils import EnvType, OptionsDict


class _ReviewRenderer(RendererHTML):
    def link_open(
        self, tokens: Sequence[Token], idx: int, options: OptionsDict, env: EnvType
    ) -> str:
        token = tokens[idx]
        href = str(token.attrGet("href") or "")
        if href.lower().startswith(("https://", "http://")):
            token.attrSet("target", "_blank")
            token.attrSet("rel", "noopener noreferrer")
        elif not href.startswith("#"):
            token.attrs.pop("href", None)
        return self.renderToken(tokens, idx, options, env)

    def image(self, tokens: Sequence[Token], idx: int, options: OptionsDict, env: EnvType) -> str:
        return escape(self.renderInlineAsText(tokens[idx].children, options, env))

    def td_open(self, tokens: Sequence[Token], idx: int, options: OptionsDict, env: EnvType) -> str:
        # The table rule emits inline styles, which the report's CSP blocks.
        token = tokens[idx]
        align = token.attrs.pop("style", None)
        if align in ("text-align:left", "text-align:center", "text-align:right"):
            token.attrSet("class", f"align-{str(align).removeprefix('text-align:')}")
        return self.renderToken(tokens, idx, options, env)

    th_open = td_open


_PARSER = MarkdownIt(
    "commonmark", {"html": False, "breaks": True}, renderer_cls=_ReviewRenderer
).enable(("table", "strikethrough"))


def render_markdown(source: str) -> str:
    return f"<div class='markdown'>{_PARSER.render(source)}</div>"
