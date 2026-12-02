"""``magoo check`` — preflight and preview the exact review plan without invoking models."""

from __future__ import annotations

import json
import shlex
from pathlib import Path
from typing import Annotated, Any

import typer

from magoo.cli import options as opt
from magoo.ui.console import console

check_app = typer.Typer(
    help="Preview a review plan (seats, companies, restrictions, plan ID). Starts no agent.",
    no_args_is_help=True,
)

_SCALAR_FLAGS: tuple[tuple[str, str], ...] = (
    ("tool", "--tool"),
    ("model", "--model"),
    ("effort", "--effort"),
    ("baseline_tool", "--baseline-tool"),
    ("baseline_model", "--baseline-model"),
    ("baseline_effort", "--baseline-effort"),
    ("challenge_tool", "--challenge-tool"),
    ("challenge_model", "--challenge-model"),
    ("challenge_effort", "--challenge-effort"),
    ("synthesizer_tool", "--synthesizer-tool"),
    ("synthesizer_model", "--synthesizer-model"),
    ("synthesizer_effort", "--synthesizer-effort"),
    ("final_challenge_tool", "--final-challenge-tool"),
    ("final_challenge_model", "--final-challenge-model"),
    ("final_challenge_effort", "--final-challenge-effort"),
    ("rigor", "--rigor"),
    ("release_context", "--release-context"),
    ("min_priority", "--min-priority"),
    ("confidence", "--confidence"),
    ("max_findings", "--max-findings"),
    ("verbosity", "--verbosity"),
    ("post", "--post"),
    ("max_comments", "--max-comments"),
    ("timeout", "--timeout"),
)

_LIST_FLAGS: tuple[tuple[str, str], ...] = (
    ("seat", "--seat"),
    ("seat_options", "--seat-options"),
    ("lens", "--lens"),
    ("weight", "--weight"),
    ("instruction", "--instruction"),
    ("context", "--context"),
    ("providers", "--providers"),
    ("extra_repos", "--repo"),
)


def _build_run_command(
    cmd_parts: list[str],
    *,
    repo: Path,
    recipe: str | None,
    overrides: dict[str, Any],
    prior: int | None,
    plan_id: str,
) -> str:
    """Reconstruct the exact ``magoo`` invocation that reproduces ``plan_id``."""
    parts = ["magoo", *cmd_parts]
    if repo != Path("."):
        parts += ["-C", str(repo)]
    if recipe:
        parts += ["-r", recipe]
    for key, flag in _SCALAR_FLAGS:
        if key in overrides and overrides[key] is not None:
            parts += [flag, str(overrides[key])]
    if overrides.get("no_baseline"):
        parts.append("--no-baseline")
    if overrides.get("no_auto_context"):
        parts.append("--no-auto-context")
    if overrides.get("keep_worktree"):
        parts.append("--keep-worktree")
    if overrides.get("require_baseline_isolation") is True:
        parts.append("--require-baseline-isolation")
    elif overrides.get("require_baseline_isolation") is False:
        parts.append("--no-require-baseline-isolation")
    for key, flag in _LIST_FLAGS:
        values = overrides.get(key)
        if values:
            for item in values:
                parts += [flag, str(item)]
    if prior is not None:
        parts += ["--prior", str(prior)]
    parts += ["--plan", plan_id]
    return shlex.join(parts)


def _check_target(
    *,
    repo: Path,
    resolve_target: Any,
    cmd_parts: list[str],
    recipe: str | None,
    overrides: dict[str, Any],
    prior: str | None,
    as_json: bool,
) -> None:
    from magoo import store
    from magoo.engine.plan import PlanError, build_plan, render_plan
    from magoo.git.repo import GitError, get_repo_root
    from magoo.recipes.loader import ConfigError, resolve_run_config
    from magoo.targets.pr import GhError

    with console.json_mode(as_json):
        try:
            repo_root = get_repo_root(repo.resolve())
            target = resolve_target(repo_root)
            config = resolve_run_config(
                repo_root=repo_root,
                trusted_source=target.trusted_source,
                recipe_ref=recipe,
                overrides=overrides,
            )
            plan, _inputs = build_plan(
                repo_root=repo_root,
                target=target,
                config=config,
                prior=prior,
            )
        except (ConfigError, PlanError, GitError, GhError, OSError) as exc:
            console.error(str(exc))
            if as_json:
                console.raw(json.dumps({"error": str(exc)}, indent=2))
            raise typer.Exit(3) from exc

        run_command = _build_run_command(
            cmd_parts,
            repo=repo,
            recipe=recipe,
            overrides=overrides,
            prior=plan.prior,
            plan_id=plan.plan_id,
        )

        data = plan.dump()
        data["run_command"] = run_command

        if plan.refusals:
            if as_json:
                console.raw(json.dumps(data, indent=2))
            else:
                console.untrusted(render_plan(plan))
            raise typer.Exit(2)

        store.record_shown(repo_root, plan.plan_id)
        if as_json:
            console.raw(json.dumps(data, indent=2))
        else:
            console.untrusted(render_plan(plan))
            console.empty()
            console.hint(f"To run this exact plan: {run_command}")


@check_app.command("local")
def check_local(
    staged: Annotated[bool, typer.Option("--staged", help="Staged changes only.")] = False,
    repo: opt.RepoOpt = Path("."),
    recipe: opt.RecipeOpt = None,
    tool: opt.Tool = None,
    model: opt.Model = None,
    effort: opt.Effort = None,
    baseline_tool: opt.BaselineTool = None,
    baseline_model: opt.BaselineModel = None,
    baseline_effort: opt.BaselineEffort = None,
    no_baseline: opt.NoBaseline = None,
    challenge_tool: opt.ChallengeTool = None,
    challenge_model: opt.ChallengeModel = None,
    challenge_effort: opt.ChallengeEffort = None,
    synthesizer_tool: opt.SynthesizerTool = None,
    synthesizer_model: opt.SynthesizerModel = None,
    synthesizer_effort: opt.SynthesizerEffort = None,
    final_challenge_tool: opt.FinalChallengeTool = None,
    final_challenge_model: opt.FinalChallengeModel = None,
    final_challenge_effort: opt.FinalChallengeEffort = None,
    seat: opt.ReviewerSeatOpt = None,
    seat_options: opt.SeatOptions = None,
    providers: opt.ProvidersOpt = None,
    require_baseline_isolation: opt.RequireBaselineIsolation = None,
    rigor: opt.Rigor = None,
    lens: opt.Lens = None,
    weight: opt.Weight = None,
    instruction: opt.Instruction = None,
    context: opt.Context = None,
    no_auto_context: opt.NoAutoContext = False,
    extra_repos: opt.ExtraRepos = None,
    release_context: opt.ReleaseContextOpt = None,
    min_priority: opt.MinPriority = None,
    confidence: opt.Confidence = None,
    max_findings: opt.MaxFindings = None,
    verbosity: opt.VerbosityOpt = None,
    post: opt.Post = None,
    max_comments: opt.MaxComments = None,
    timeout: opt.Timeout = None,
    keep_worktree: opt.KeepWorktree = False,
    prior: opt.Prior = None,
    as_json: opt.Json = False,
) -> None:
    """Preview plan for uncommitted local changes."""
    from magoo.targets import local as local_target

    parts = ["local", *(["--staged"] if staged else [])]
    _check_target(
        repo=repo,
        resolve_target=lambda root: local_target.resolve(root, staged_only=staged),
        cmd_parts=parts,
        recipe=recipe,
        overrides=opt.collect(
            tool=tool,
            model=model,
            effort=effort,
            baseline_tool=baseline_tool,
            baseline_model=baseline_model,
            baseline_effort=baseline_effort,
            no_baseline=no_baseline,
            challenge_tool=challenge_tool,
            challenge_model=challenge_model,
            challenge_effort=challenge_effort,
            synthesizer_tool=synthesizer_tool,
            synthesizer_model=synthesizer_model,
            synthesizer_effort=synthesizer_effort,
            final_challenge_tool=final_challenge_tool,
            final_challenge_model=final_challenge_model,
            final_challenge_effort=final_challenge_effort,
            seat=seat,
            seat_options=seat_options,
            providers=providers,
            require_baseline_isolation=require_baseline_isolation,
            rigor=rigor,
            lens=lens,
            weight=weight,
            instruction=instruction,
            context=context,
            no_auto_context=no_auto_context,
            extra_repos=extra_repos,
            release_context=release_context,
            min_priority=min_priority,
            confidence=confidence,
            max_findings=max_findings,
            verbosity=verbosity,
            post=post,
            max_comments=max_comments,
            timeout=timeout,
            keep_worktree=keep_worktree,
        ),
        prior=prior,
        as_json=as_json,
    )


@check_app.command("pr")
def check_pr(
    number: opt.PullRequestRef,
    base: Annotated[str | None, typer.Option("--base", "-b")] = None,
    repo: opt.RepoOpt = Path("."),
    recipe: opt.RecipeOpt = None,
    tool: opt.Tool = None,
    model: opt.Model = None,
    effort: opt.Effort = None,
    baseline_tool: opt.BaselineTool = None,
    baseline_model: opt.BaselineModel = None,
    baseline_effort: opt.BaselineEffort = None,
    no_baseline: opt.NoBaseline = None,
    challenge_tool: opt.ChallengeTool = None,
    challenge_model: opt.ChallengeModel = None,
    challenge_effort: opt.ChallengeEffort = None,
    synthesizer_tool: opt.SynthesizerTool = None,
    synthesizer_model: opt.SynthesizerModel = None,
    synthesizer_effort: opt.SynthesizerEffort = None,
    final_challenge_tool: opt.FinalChallengeTool = None,
    final_challenge_model: opt.FinalChallengeModel = None,
    final_challenge_effort: opt.FinalChallengeEffort = None,
    seat: opt.ReviewerSeatOpt = None,
    seat_options: opt.SeatOptions = None,
    providers: opt.ProvidersOpt = None,
    require_baseline_isolation: opt.RequireBaselineIsolation = None,
    rigor: opt.Rigor = None,
    lens: opt.Lens = None,
    weight: opt.Weight = None,
    instruction: opt.Instruction = None,
    context: opt.Context = None,
    no_auto_context: opt.NoAutoContext = False,
    extra_repos: opt.ExtraRepos = None,
    release_context: opt.ReleaseContextOpt = None,
    min_priority: opt.MinPriority = None,
    confidence: opt.Confidence = None,
    max_findings: opt.MaxFindings = None,
    verbosity: opt.VerbosityOpt = None,
    post: opt.Post = None,
    max_comments: opt.MaxComments = None,
    timeout: opt.Timeout = None,
    keep_worktree: opt.KeepWorktree = False,
    prior: opt.Prior = None,
    as_json: opt.Json = False,
) -> None:
    """Preview plan for a GitHub pull request."""
    from magoo.targets import pr as pr_target

    parts = ["pr", str(number), *(["--base", base] if base else [])]
    _check_target(
        repo=repo,
        resolve_target=lambda root: pr_target.resolve(root, number, base),
        cmd_parts=parts,
        recipe=recipe,
        overrides=opt.collect(
            tool=tool,
            model=model,
            effort=effort,
            baseline_tool=baseline_tool,
            baseline_model=baseline_model,
            baseline_effort=baseline_effort,
            no_baseline=no_baseline,
            challenge_tool=challenge_tool,
            challenge_model=challenge_model,
            challenge_effort=challenge_effort,
            synthesizer_tool=synthesizer_tool,
            synthesizer_model=synthesizer_model,
            synthesizer_effort=synthesizer_effort,
            final_challenge_tool=final_challenge_tool,
            final_challenge_model=final_challenge_model,
            final_challenge_effort=final_challenge_effort,
            seat=seat,
            seat_options=seat_options,
            providers=providers,
            require_baseline_isolation=require_baseline_isolation,
            rigor=rigor,
            lens=lens,
            weight=weight,
            instruction=instruction,
            context=context,
            no_auto_context=no_auto_context,
            extra_repos=extra_repos,
            release_context=release_context,
            min_priority=min_priority,
            confidence=confidence,
            max_findings=max_findings,
            verbosity=verbosity,
            post=post,
            max_comments=max_comments,
            timeout=timeout,
            keep_worktree=keep_worktree,
        ),
        prior=prior,
        as_json=as_json,
    )


@check_app.command("branch")
def check_branch(
    branch: Annotated[str, typer.Argument(help="Branch or commit-ish.")],
    base: Annotated[str | None, typer.Option("--base", "-b")] = None,
    repo: opt.RepoOpt = Path("."),
    recipe: opt.RecipeOpt = None,
    tool: opt.Tool = None,
    model: opt.Model = None,
    effort: opt.Effort = None,
    baseline_tool: opt.BaselineTool = None,
    baseline_model: opt.BaselineModel = None,
    baseline_effort: opt.BaselineEffort = None,
    no_baseline: opt.NoBaseline = None,
    challenge_tool: opt.ChallengeTool = None,
    challenge_model: opt.ChallengeModel = None,
    challenge_effort: opt.ChallengeEffort = None,
    synthesizer_tool: opt.SynthesizerTool = None,
    synthesizer_model: opt.SynthesizerModel = None,
    synthesizer_effort: opt.SynthesizerEffort = None,
    final_challenge_tool: opt.FinalChallengeTool = None,
    final_challenge_model: opt.FinalChallengeModel = None,
    final_challenge_effort: opt.FinalChallengeEffort = None,
    seat: opt.ReviewerSeatOpt = None,
    seat_options: opt.SeatOptions = None,
    providers: opt.ProvidersOpt = None,
    require_baseline_isolation: opt.RequireBaselineIsolation = None,
    rigor: opt.Rigor = None,
    lens: opt.Lens = None,
    weight: opt.Weight = None,
    instruction: opt.Instruction = None,
    context: opt.Context = None,
    no_auto_context: opt.NoAutoContext = False,
    extra_repos: opt.ExtraRepos = None,
    release_context: opt.ReleaseContextOpt = None,
    min_priority: opt.MinPriority = None,
    confidence: opt.Confidence = None,
    max_findings: opt.MaxFindings = None,
    verbosity: opt.VerbosityOpt = None,
    post: opt.Post = None,
    max_comments: opt.MaxComments = None,
    timeout: opt.Timeout = None,
    keep_worktree: opt.KeepWorktree = False,
    prior: opt.Prior = None,
    as_json: opt.Json = False,
) -> None:
    """Preview plan for a branch against its base."""
    from magoo.targets import branch as branch_target

    parts = ["branch", branch, *(["--base", base] if base else [])]
    _check_target(
        repo=repo,
        resolve_target=lambda root: branch_target.resolve(root, branch, base),
        cmd_parts=parts,
        recipe=recipe,
        overrides=opt.collect(
            tool=tool,
            model=model,
            effort=effort,
            baseline_tool=baseline_tool,
            baseline_model=baseline_model,
            baseline_effort=baseline_effort,
            no_baseline=no_baseline,
            challenge_tool=challenge_tool,
            challenge_model=challenge_model,
            challenge_effort=challenge_effort,
            synthesizer_tool=synthesizer_tool,
            synthesizer_model=synthesizer_model,
            synthesizer_effort=synthesizer_effort,
            final_challenge_tool=final_challenge_tool,
            final_challenge_model=final_challenge_model,
            final_challenge_effort=final_challenge_effort,
            seat=seat,
            seat_options=seat_options,
            providers=providers,
            require_baseline_isolation=require_baseline_isolation,
            rigor=rigor,
            lens=lens,
            weight=weight,
            instruction=instruction,
            context=context,
            no_auto_context=no_auto_context,
            extra_repos=extra_repos,
            release_context=release_context,
            min_priority=min_priority,
            confidence=confidence,
            max_findings=max_findings,
            verbosity=verbosity,
            post=post,
            max_comments=max_comments,
            timeout=timeout,
            keep_worktree=keep_worktree,
        ),
        prior=prior,
        as_json=as_json,
    )


@check_app.command("stash")
def check_stash(
    ref: Annotated[str, typer.Argument(help="Stash ref.")] = "stash@{0}",
    repo: opt.RepoOpt = Path("."),
    recipe: opt.RecipeOpt = None,
    tool: opt.Tool = None,
    model: opt.Model = None,
    effort: opt.Effort = None,
    baseline_tool: opt.BaselineTool = None,
    baseline_model: opt.BaselineModel = None,
    baseline_effort: opt.BaselineEffort = None,
    no_baseline: opt.NoBaseline = None,
    challenge_tool: opt.ChallengeTool = None,
    challenge_model: opt.ChallengeModel = None,
    challenge_effort: opt.ChallengeEffort = None,
    synthesizer_tool: opt.SynthesizerTool = None,
    synthesizer_model: opt.SynthesizerModel = None,
    synthesizer_effort: opt.SynthesizerEffort = None,
    final_challenge_tool: opt.FinalChallengeTool = None,
    final_challenge_model: opt.FinalChallengeModel = None,
    final_challenge_effort: opt.FinalChallengeEffort = None,
    seat: opt.ReviewerSeatOpt = None,
    seat_options: opt.SeatOptions = None,
    providers: opt.ProvidersOpt = None,
    require_baseline_isolation: opt.RequireBaselineIsolation = None,
    rigor: opt.Rigor = None,
    lens: opt.Lens = None,
    weight: opt.Weight = None,
    instruction: opt.Instruction = None,
    context: opt.Context = None,
    no_auto_context: opt.NoAutoContext = False,
    extra_repos: opt.ExtraRepos = None,
    release_context: opt.ReleaseContextOpt = None,
    min_priority: opt.MinPriority = None,
    confidence: opt.Confidence = None,
    max_findings: opt.MaxFindings = None,
    verbosity: opt.VerbosityOpt = None,
    post: opt.Post = None,
    max_comments: opt.MaxComments = None,
    timeout: opt.Timeout = None,
    keep_worktree: opt.KeepWorktree = False,
    prior: opt.Prior = None,
    as_json: opt.Json = False,
) -> None:
    """Preview plan for a stash entry."""
    from magoo.targets import stash as stash_target

    _check_target(
        repo=repo,
        resolve_target=lambda root: stash_target.resolve(root, ref),
        cmd_parts=["stash", ref],
        recipe=recipe,
        overrides=opt.collect(
            tool=tool,
            model=model,
            effort=effort,
            baseline_tool=baseline_tool,
            baseline_model=baseline_model,
            baseline_effort=baseline_effort,
            no_baseline=no_baseline,
            challenge_tool=challenge_tool,
            challenge_model=challenge_model,
            challenge_effort=challenge_effort,
            synthesizer_tool=synthesizer_tool,
            synthesizer_model=synthesizer_model,
            synthesizer_effort=synthesizer_effort,
            final_challenge_tool=final_challenge_tool,
            final_challenge_model=final_challenge_model,
            final_challenge_effort=final_challenge_effort,
            seat=seat,
            seat_options=seat_options,
            providers=providers,
            require_baseline_isolation=require_baseline_isolation,
            rigor=rigor,
            lens=lens,
            weight=weight,
            instruction=instruction,
            context=context,
            no_auto_context=no_auto_context,
            extra_repos=extra_repos,
            release_context=release_context,
            min_priority=min_priority,
            confidence=confidence,
            max_findings=max_findings,
            verbosity=verbosity,
            post=post,
            max_comments=max_comments,
            timeout=timeout,
            keep_worktree=keep_worktree,
        ),
        prior=prior,
        as_json=as_json,
    )
