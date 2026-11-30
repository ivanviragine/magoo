"""Terminal output for magoo.

Deliberately standalone rather than reusing ``crossby.ui.console``: magoo prints
a lot of **untrusted, caller-controlled text** — target labels, branch names, PR
titles, config values a user typed on the CLI or in ``.magoo.yml`` — and every
method here treats its content arguments as such by default.

Rich parses ``[style]`` markup in any string handed to ``print()`` unless told
otherwise, so a branch named ``feat/foo[/]bar`` or a PR titled with a stray
``[bold]`` crashes the run with ``MarkupError`` — after all the expensive work
is done, at the very last step. Every method here escapes its content before
interpolating it into the (hardcoded, trusted) style wrapper, so a caller never
has to remember to opt out of markup parsing — the earlier design put that
burden on each call site via an ``markup=False`` flag, and most call sites
predictably forgot it. ``untrusted()`` is the one exception worth keeping
separate: it prints multi-paragraph model output and skips syntax highlighting
too, which the escaped methods below still apply.
"""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING

from rich.console import Console as RichConsole
from rich.markup import escape as rich_escape
from rich.theme import Theme

if TYPE_CHECKING:
    from collections.abc import Generator

_theme = Theme(
    {
        "success": "#2ecc71 bold",
        "error": "#e74c3c bold",
        "warning": "#f39c12 bold",
        "info": "dim",
        "step": "#7c8aff",
        "hint": "dim italic",
        "header.rule": "#6366f1",
        "header.title": "#6366f1 bold",
        "panel.border": "#6366f1",
        "panel.title": "#6366f1 bold",
        "git.branch": "#e67e22",
        "git.path": "dim",
        # Priority badges — the review's whole output vocabulary.
        "p0": "#e74c3c bold",
        "p1": "#e67e22 bold",
        "p2": "#f39c12",
        "p3": "#95a5a6",
    }
)


class Console:
    """Unified CLI output. Content arguments are escaped by default."""

    OK = "✓"
    ERR = "✗"
    WARN = "!"
    ARROW = "→"
    INFO = "·"
    STEP = "▸"

    def __init__(self) -> None:
        self.out = RichConsole(theme=_theme, stderr=False)
        self.err = RichConsole(theme=_theme, stderr=True)
        self._machine_output = False

    def _progress_console(self) -> RichConsole:
        """Return stdout normally and stderr while a JSON document is reserved."""
        return self.err if self._machine_output else self.out

    @contextlib.contextmanager
    def json_mode(self, enabled: bool) -> Generator[None, None, None]:
        """Reserve stdout for one final JSON document.

        Review lifecycle output is still useful in CI logs, but it must not
        contaminate the stream a caller passes to ``json.loads``. The final
        ``raw()`` call deliberately remains on stdout.
        """
        previous = self._machine_output
        self._machine_output = previous or enabled
        try:
            yield
        finally:
            self._machine_output = previous

    def success(self, message: str) -> None:
        """Green checkmark line to stdout."""
        self._progress_console().print(f"  [success]{self.OK}[/] {rich_escape(message)}")

    def error(self, message: str) -> None:
        """Red error line to stderr."""
        self.err.print(f"  [error]{self.ERR} Error:[/] {rich_escape(message)}")

    def warn(self, message: str) -> None:
        """Yellow warning line to stderr."""
        self.err.print(f"  [warning]{self.WARN}[/] {rich_escape(message)}")

    def info(self, message: str) -> None:
        """Dim info line to stdout."""
        self._progress_console().print(f"  [info]{self.INFO}[/] {rich_escape(message)}")

    def step(self, message: str) -> None:
        """Step indicator to stdout."""
        self._progress_console().print(f"  [step]{self.STEP}[/] {rich_escape(message)}")

    def hint(self, message: str) -> None:
        """Dim hint with a leading arrow."""
        self._progress_console().print(f"[hint]    {self.ARROW} {rich_escape(message)}[/]")

    def detail(self, message: str) -> None:
        """Indented continuation line under an info/step."""
        self._progress_console().print(f"[dim]      {rich_escape(message)}[/]")

    def kv(self, key: str, value: str) -> None:
        """Aligned key-value metadata pair."""
        self._progress_console().print(f"    [dim]{rich_escape(key):<16}[/] {rich_escape(value)}")

    def empty(self) -> None:
        """Blank line."""
        self._progress_console().print()

    def rule(self, title: str = "") -> None:
        """Horizontal separator."""
        from rich.rule import Rule

        progress = self._progress_console()
        progress.print()
        progress.print(Rule(title=rich_escape(title), style="header.rule", characters="─"))

    def untrusted(self, text: str) -> None:
        """Print model-authored text verbatim — no markup parsing, no highlighting.

        The one method whose input is expected to be long, structured,
        multi-paragraph text (a rendered review). Escaping it the way the other
        methods do would show the reader literal backslash-escapes; disabling
        markup parsing outright is the correct treatment here, not a shortcut.
        """
        self._progress_console().print(text, markup=False, highlight=False)

    def raw(self, text: str) -> None:
        """Built-in ``print`` — used for JSON, where Rich would insert wraps."""
        print(text)

    @contextlib.contextmanager
    def status(self, message: str) -> Generator[None, None, None]:
        """Spinner for long operations; plain line when not a TTY."""
        progress = self._progress_console()
        if not progress.is_terminal:
            progress.print(f"  [info]{self.INFO}[/] {rich_escape(message)}")
            yield
            return
        from rich.status import Status

        with Status(f"  {rich_escape(message)}", console=progress, spinner="dots"):
            yield


console = Console()
