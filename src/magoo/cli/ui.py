"""Launch the local Magoo review workspace."""

from __future__ import annotations

import signal
import webbrowser
from pathlib import Path
from threading import Event
from typing import Annotated

import typer


def ui(
    repo: Annotated[
        Path, typer.Option("--repo-path", "-C", help="Git checkout for this workspace.")
    ] = Path("."),
    port: Annotated[
        int, typer.Option(min=0, max=65535, help="Loopback port (0 picks a free port).")
    ] = 0,
    no_open: Annotated[
        bool, typer.Option("--no-open", help="Print the URL without opening it.")
    ] = False,
) -> None:
    """Launch a local browser workspace for reviews, comments and recipes."""
    from magoo.git.repo import GitError, get_repo_root
    from magoo.ui.server import ReviewServer

    try:
        server = ReviewServer(get_repo_root(repo.resolve()), port)
    except (GitError, OSError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc

    stopped = Event()
    previous = signal.signal(signal.SIGTERM, lambda *_: stopped.set())
    with server:
        try:
            typer.echo(f"Magoo PR · {server.workspace.root.name}\n{server.url}")
            if not no_open:
                webbrowser.open(server.url)
            while not stopped.is_set():
                server.handle_request()
        except KeyboardInterrupt:
            pass
        finally:
            server.workspace.close()
            signal.signal(signal.SIGTERM, previous)
