"""structlog setup.

Logs are diagnostics, not user output: they go to stderr and stay silent unless
asked for. Everything the user is meant to read goes through
:mod:`magoo.ui.console`. Mixing the two produces a CLI that is noisy in normal
use and useless when something actually breaks.
"""

from __future__ import annotations

import logging
import sys

import structlog


def configure(*, verbose: bool = False) -> None:
    """Configure structlog for CLI use."""
    level = logging.DEBUG if verbose else logging.WARNING

    logging.basicConfig(format="%(message)s", stream=sys.stderr, level=level)
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="%H:%M:%S"),
            structlog.dev.ConsoleRenderer(colors=sys.stderr.isatty()),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(level),
        logger_factory=structlog.PrintLoggerFactory(sys.stderr),
        cache_logger_on_first_use=True,
    )
