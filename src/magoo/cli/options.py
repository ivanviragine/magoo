"""Shared CLI flags across target review commands, ``check``, and ``explain``."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any

import typer

from magoo.method.lenses import LENSES
from magoo.recipes.loader import starter_names

RepoOpt = Annotated[
    Path,
    typer.Option("--repo-path", "-C", help="Repository to read from. Never written to."),
]


def _pr_reference(value: str) -> str:
    from magoo.targets.pr import GhError, normalize_pr_reference

    try:
        return normalize_pr_reference(value)
    except GhError as exc:
        raise typer.BadParameter(str(exc)) from exc


PullRequestRef = Annotated[
    str,
    typer.Argument(metavar="PR", help="PR number or full GitHub PR URL.", callback=_pr_reference),
]


# --- Recipe & Seat Overrides ----------------------------------------------

RecipeOpt = Annotated[
    str | None,
    typer.Option(
        "--recipe",
        "-r",
        "--preset",
        "-p",
        help=f"Recipe name or YAML path. Built-in starters: {', '.join(starter_names())}.",
    ),
]

Tool = Annotated[
    str | None,
    typer.Option(
        "--tool",
        "-t",
        help="Override tool for recipe seats. Set tools on ad-hoc reviewers with --seat.",
    ),
]
Model = Annotated[
    str | None,
    typer.Option(
        "--model",
        "-m",
        help="Override model for recipe seats. Set models on ad-hoc reviewers with --seat.",
    ),
]
Effort = Annotated[
    str | None,
    typer.Option("--effort", "-e", help="Reasoning effort: low, medium, high, xhigh, max."),
]

BaselineTool = Annotated[
    str | None,
    typer.Option("--baseline-tool", help="Override AI tool for the blind baseline pass."),
]
BaselineModel = Annotated[
    str | None,
    typer.Option("--baseline-model", help="Override model for the blind baseline pass."),
]
BaselineEffort = Annotated[
    str | None,
    typer.Option("--baseline-effort", help="Override reasoning effort for the blind baseline."),
]
NoBaseline = Annotated[
    bool | None,
    typer.Option("--no-baseline", hidden=True),
]

ChallengeTool = Annotated[
    str | None,
    typer.Option("--challenge-tool", help="Override AI tool for the fresh adversarial challenger."),
]
ChallengeModel = Annotated[
    str | None,
    typer.Option("--challenge-model", help="Override model for the adversarial challenger."),
]
ChallengeEffort = Annotated[
    str | None,
    typer.Option("--challenge-effort", help="Override effort for the adversarial challenger."),
]
SynthesizerTool = Annotated[
    str | None,
    typer.Option("--synthesizer-tool", help="Override AI tool for Stage 3 reconciler/synthesizer."),
]
SynthesizerModel = Annotated[
    str | None,
    typer.Option("--synthesizer-model", help="Override model for Stage 3 reconciler/synthesizer."),
]
SynthesizerEffort = Annotated[
    str | None,
    typer.Option(
        "--synthesizer-effort", help="Override effort for Stage 3 reconciler/synthesizer."
    ),
]
FinalChallengeTool = Annotated[
    str | None,
    typer.Option(
        "--final-challenge-tool", help="Override AI tool for the Phase 9 final challenge."
    ),
]
FinalChallengeModel = Annotated[
    str | None,
    typer.Option("--final-challenge-model", help="Override model for the Phase 9 final challenge."),
]
FinalChallengeEffort = Annotated[
    str | None,
    typer.Option(
        "--final-challenge-effort", help="Override effort for the Phase 9 final challenge."
    ),
]
SeatOptions = Annotated[
    list[str] | None,
    typer.Option(
        "--seat-options",
        help=(
            "Set seat resources as SEAT=JSON with instructions, skills, mcp, or "
            "search_commands. Repeatable."
        ),
    ),
]
ReviewerSeatOpt = Annotated[
    list[str] | None,
    typer.Option(
        "--seat",
        "--reviewer",
        help=(
            "Ad-hoc reviewer seat LENSES:TOOL[:MODEL[:EFFORT]] "
            "(replaces recipe reviewers). Repeatable."
        ),
    ),
]
ProvidersOpt = Annotated[
    list[str] | None,
    typer.Option(
        "--providers",
        help=(
            "Restrict allowed provider companies (comma-separated or repeatable), "
            "e.g. openai,anthropic (or `any`)."
        ),
    ),
]
RequireBaselineIsolation = Annotated[
    bool | None,
    typer.Option(
        "--require-baseline-isolation/--no-require-baseline-isolation",
        help="Require the Phase 0 baseline backend to block reads outside its workspace.",
    ),
]
Rigor = Annotated[
    str | None,
    typer.Option(
        "--rigor",
        help=(
            "standard | strict. Strict requires a concrete code trigger "
            "for every confirmed finding."
        ),
    ),
]

# --- Scope & Context ------------------------------------------------------

Lens = Annotated[
    list[str] | None,
    typer.Option(
        "--lens",
        help=f"Scope review to specific lens(es). Repeatable. One of: {', '.join(LENSES)}.",
    ),
]
Weight = Annotated[
    list[str] | None,
    typer.Option(
        "--weight",
        "-w",
        help=f"Weight lenses more heavily (additive). Repeatable. One of: {', '.join(LENSES)}.",
    ),
]
Instruction = Annotated[
    list[str] | None,
    typer.Option(
        "--instruction",
        "-i",
        help="Extra focus during review, both challenges, and synthesis. Repeatable.",
    ),
]
Context = Annotated[
    list[str] | None,
    typer.Option(
        "--context",
        help="Explicit team conventions: literal text or host file path. Repeatable.",
    ),
]
NoAutoContext = Annotated[
    bool,
    typer.Option("--no-auto-context", help="Skip automatic discovery of trusted REVIEW.md files."),
]
ExtraRepos = Annotated[
    list[Path] | None,
    typer.Option(
        "--repo",
        help="Sibling Git repository root exposed as a read-only snapshot. Repeatable.",
    ),
]
ReleaseContextOpt = Annotated[
    str | None,
    typer.Option("--release-context", help="hotfix | routine | low-stakes."),
]

# --- Reporting & Delivery -------------------------------------------------

MinPriority = Annotated[
    str | None,
    typer.Option("--min-priority", help="Lowest priority to report: P0, P1, P2, P3."),
]
Confidence = Annotated[
    int | None,
    typer.Option(
        "--confidence", min=0, max=100, help="Hold back findings scored below this (0-100)."
    ),
]
MaxFindings = Annotated[
    int | None,
    typer.Option(
        "--max-findings",
        min=0,
        help="Cap reported findings (0 = uncapped; P0 never dropped).",
    ),
]
VerbosityOpt = Annotated[
    str | None,
    typer.Option("--verbosity", help="concise | standard | detailed."),
]
Post = Annotated[
    str | None,
    typer.Option("--post", help="never | draft | walk | auto."),
]
MaxComments = Annotated[
    int | None,
    typer.Option("--max-comments", min=1, help="Cap comments in a posted PR review."),
]

# --- Iteration & Execution ------------------------------------------------

Prior = Annotated[
    str | None,
    typer.Option("--prior", help="Earlier run to check against: run number or `last`."),
]
PlanId = Annotated[
    str | None,
    typer.Option("--plan", help="Verify plan ID matches `magoo check` before running."),
]
Timeout = Annotated[
    int | None,
    typer.Option("--timeout", min=1, max=21600, help="Per-turn timeout in seconds."),
]
KeepWorktree = Annotated[
    bool | None,
    typer.Option("--keep-worktree", help="Retain the disposable worktree on disk for inspection."),
]
Json = Annotated[
    bool,
    typer.Option("--json", help="Emit one JSON document on stdout. Implies --post never."),
]


def collect(**kwargs: Any) -> dict[str, Any]:
    """Drop unset CLI options so project/user/recipe layers remain intact."""
    out: dict[str, Any] = {}
    for key, value in kwargs.items():
        if value is None:
            continue
        if isinstance(value, list) and not value:
            continue
        out[key] = value
    return out
