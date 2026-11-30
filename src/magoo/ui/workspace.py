"""Project-scoped operations for the local review workspace."""

from __future__ import annotations

import contextlib
import re
import secrets
import tempfile
from dataclasses import dataclass
from pathlib import Path
from threading import Event, Lock, Thread
from typing import Any

from magoo import store
from magoo.engine import catalog, pipeline
from magoo.engine.plan import Plan, PlanInputs, build_plan, render_plan
from magoo.engine.receipts import RunReceipts
from magoo.findings.evidence import FindingError, load_completed_outcome
from magoo.recipes import loader
from magoo.recipes.models import ResolvedRunConfig
from magoo.report import post, walk
from magoo.report.browser import render_html
from magoo.targets import pr
from magoo.targets.base import ReviewTarget


@dataclass(frozen=True, slots=True)
class PreparedReview:
    target: ReviewTarget
    config: ResolvedRunConfig
    plan: Plan
    inputs: PlanInputs


@dataclass(frozen=True, slots=True)
class PostPreview:
    token: str
    run_id: int
    bodies: dict[str, str]
    digest: str


class Workspace:
    """Own one active review and one pending delivery preview for a fixed repo."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.tools = {tool["id"]: tool for tool in catalog.tools() if tool["installed"]}
        self.lock = Lock()
        self.delivery_lock = Lock()
        self.recipe_lock = Lock()
        self.cancel = Event()
        self.closed = False
        self.worker: Thread | None = None
        self.prepared: PreparedReview | None = None
        self.pending: PostPreview | None = None
        self.job: dict[str, Any] = {"status": "idle"}

    def recipes(self) -> dict[str, list[str]]:
        return loader.list_recipes(self.root, trusted_tree=loader.trusted_tree_for_head(self.root))

    def _recipes_include(self, reference: str) -> bool:
        return any(reference in group for group in self.recipes().values())

    def recipe(self, reference: str) -> dict[str, Any]:
        if not self._recipes_include(reference):
            raise ValueError("Choose a recipe from this repository's list.")
        # Pass explicit drafts as absolute paths within this root. The CLI loader
        # also falls back to its cwd for relative paths.
        is_draft = reference.startswith(f"{loader.PROJECT_RECIPES_DIR}/")
        ref = str(self._draft_path(Path(reference).name)) if is_draft else reference
        loaded = loader.load_recipe(
            self.root, ref, trusted_tree=loader.trusted_tree_for_head(self.root)
        )
        return {
            "name": loaded.name,
            "source": loaded.source,
            "text": loaded.text,
            "draft": reference if is_draft else "",
            "revision": store.sha256(loaded.text.encode()),
        }

    def _draft_path(self, filename: str) -> Path:
        folder = self.root / loader.PROJECT_RECIPES_DIR
        path = folder / filename
        if folder.parent.is_symlink() or folder.is_symlink() or path.is_symlink():
            raise ValueError("Recipe drafts must be regular files in .magoo/recipes.")
        return path

    def save_recipe(self, name: str, text: str, draft: str, revision: str) -> str:
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,31}", name):
            raise ValueError("Use 1-32 lowercase letters, digits, hyphens or underscores.")
        loader.parse_recipe(text, name=name)
        filename = Path(draft).name if draft else f"{name}.yml"
        if draft and draft not in (
            f"{loader.PROJECT_RECIPES_DIR}/{name}.yml",
            f"{loader.PROJECT_RECIPES_DIR}/{name}.yaml",
        ):
            raise ValueError("Save a renamed recipe as a new draft.")
        with self.recipe_lock:
            path = self._draft_path(filename)
            if draft:
                if not path.is_file() or store.sha256(path.read_text().encode()) != revision:
                    raise ValueError("This recipe changed on disk. Reload it before saving.")
                with tempfile.NamedTemporaryFile(
                    mode="w", encoding="utf-8", dir=path.parent, delete=False
                ) as temp:
                    temp.write(text)
                try:
                    Path(temp.name).replace(path)
                finally:
                    Path(temp.name).unlink(missing_ok=True)
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                try:
                    with path.open("x", encoding="utf-8") as target:
                        target.write(text)
                except FileExistsError:
                    raise ValueError("That project recipe already exists.") from None
        return path.relative_to(self.root).as_posix()

    def _run(self, run_id: int) -> store.RunFolder:
        run = store.find_run(self.root, run_id)
        expected = store.home().resolve() / "projects" / store.project_store(self.root).name
        if run.path.resolve() != expected / "runs" / str(run_id):
            raise ValueError("The run folder moved outside its recorded location.")
        return run

    def runs(self) -> list[dict[str, Any]]:
        latest = []
        for run_id in reversed(store.run_ids(self.root)[-30:]):
            with contextlib.suppress(store.StoreError, ValueError):
                state = self._run(run_id).read_state()
                latest.append(
                    {
                        "id": run_id,
                        "target": state.get("target", ""),
                        "recipe": state.get("recipe", ""),
                        "status": state.get("status", "unknown"),
                        "ended": state.get("ended"),
                    }
                )
        return latest

    def current(self) -> dict[str, Any]:
        with self.lock:
            return dict(self.job)

    def _update(self, **changes: Any) -> None:
        with self.lock:
            self.job.update(changes)

    def preview(self, *, target: str, recipe: str, tool: str, model: str, effort: str) -> None:
        reference = pr.normalize_pr_reference(target)
        if recipe and not self._recipes_include(recipe):
            raise ValueError("Choose a recipe from this repository's list.")
        options = {
            "target": reference,
            "recipe": recipe,
            "tool": tool,
            "model": model,
            "effort": effort,
        }
        if recipe.startswith(f"{loader.PROJECT_RECIPES_DIR}/"):
            recipe = str(self._draft_path(Path(recipe).name))
        capability = self.tools.get(tool)
        if tool and capability is None:
            raise ValueError("Choose an installed AI tool.")
        if model and (not capability or not capability["takes_model"]):
            raise ValueError("The selected tool does not take a model override.")
        if effort and (not capability or effort not in capability["efforts"]):
            raise ValueError("The selected tool does not support that effort.")
        overrides = {k: v for k, v in {"tool": tool, "model": model, "effort": effort}.items() if v}
        overrides["post"] = "draft"
        with self.lock:
            if self.closed:
                raise ValueError("Magoo is shutting down.")
            if self.worker and self.worker.is_alive():
                raise ValueError("A review or preflight is already running.")
            self.prepared = None
            self.job = {
                "status": "checking",
                "preview": secrets.token_urlsafe(16),
                "options": options,
            }
            self._spawn(self._preflight, reference, recipe, overrides)

    def _spawn(self, task: Any, *args: Any) -> None:
        self.worker = Thread(target=task, args=args, daemon=False)
        self.worker.start()

    def _preflight(self, reference: str, recipe: str, overrides: dict[str, str]) -> None:
        try:
            target = pr.resolve(self.root, reference)
            config = loader.resolve_run_config(
                repo_root=self.root,
                trusted_source=target.trusted_source,
                recipe_ref=recipe or None,
                overrides=overrides,
            )
            if target.is_empty():
                self._update(status="empty", message="No changes to review.")
                return
            plan, inputs = build_plan(repo_root=self.root, target=target, config=config)
            with self.lock:
                if plan.refusals:
                    self.job.update(status="refused", plan=render_plan(plan))
                else:
                    self.prepared = PreparedReview(target, config, plan, inputs)
                    self.job.update(status="ready", plan=render_plan(plan))
        except (RuntimeError, OSError, ValueError) as exc:
            self._update(status="failed", message=str(exc))

    def start(self, preview: str) -> None:
        with self.lock:
            if self.closed:
                raise ValueError("Magoo is shutting down.")
            if self.prepared is None or self.job.get("preview") != preview:
                raise ValueError("Preview the review plan before starting.")
            prepared, self.prepared = self.prepared, None
            self.cancel = Event()
            self.job.update(status="starting", progress="Preparing the reviewed snapshot")
            self._spawn(self._review, prepared)

    def _review(self, prepared: PreparedReview) -> None:
        try:
            folder = pipeline.prepare_run(
                repo_root=self.root,
                target=prepared.target,
                config=prepared.config,
                plan=prepared.plan,
                inputs=prepared.inputs,
            )
            self._update(status="running", run=folder.id)
            result = pipeline.execute_run(
                folder,
                cancel=self.cancel,
                target=prepared.target,
                config=prepared.config,
                on_progress=lambda message: self._update(progress=message),
            )
            state = folder.read_state()
            self._update(
                status="done" if result.trustworthy else state.get("status", "failed"),
                message=state.get("reason") or "",
                exit_code=result.exit_code,
            )
        except (RuntimeError, OSError, ValueError) as exc:
            self._update(status="failed", message=str(exc))

    def stop(self) -> None:
        with self.lock:
            if self.job["status"] not in {"starting", "running"}:
                raise ValueError("No review is running.")
            self.cancel.set()

    def close(self) -> None:
        with self.lock:
            self.closed = True
            self.cancel.set()
        if self.worker is not None:
            self.worker.join()
        with self.delivery_lock:
            self.pending = None

    def report(self, run_id: int) -> str:
        run = self._run(run_id)
        plan = Plan.model_validate(store.read_json(run.plan))
        receipts = None
        with contextlib.suppress(store.StoreError, ValueError):
            receipts = RunReceipts.model_validate(store.read_json(run.receipts))
        state = run.read_state()
        try:
            outcome = load_completed_outcome(run)
        except FindingError as exc:
            return render_html(
                run, plan, receipts, None, incomplete_reason=str(state.get("reason") or exc)
            )
        return render_html(run, plan, receipts, outcome, usage=pipeline.session_usage_summary(run))

    def drafts(self, run_id: int) -> dict[str, Any]:
        run = self._run(run_id)
        cap, items = post.load_draft_review(run)
        identity = post.pr_identity_from_run(run)
        assert identity is not None
        delivery = run.read_state().get("delivery")
        warning = (
            "A submission could not be confirmed. Check the PR before retrying."
            if isinstance(delivery, dict) and delivery.get("status") == "unconfirmed"
            else ""
        )
        return {
            "cap": cap,
            "destination": f"{identity.base_nwo}#{identity.number}",
            "head": identity.reviewed_head_sha,
            "posting_available": identity.comparison_base_sha is None,
            "warning": warning,
            "comments": [
                {
                    "id": finding.id,
                    "title": finding.title,
                    "priority": finding.priority,
                    "placement": f"{item.path}:{item.line}"
                    if isinstance(item, walk.DraftComment)
                    else "Review body note",
                    "body": item.body,
                }
                for finding, item in items
            ],
        }

    def preview_post(self, run_id: int, bodies: dict[str, str]) -> dict[str, Any]:
        with self.delivery_lock:
            if self.closed:
                raise ValueError("Magoo is shutting down.")
            self.pending = None
            result = self._post(run_id, bodies, preview_only=True)
            if result.get("needs_confirmation"):
                token = secrets.token_urlsafe(24)
                self.pending = PostPreview(token, run_id, bodies, result["digest"])
                return {**result, "approval": token}
            return result

    def confirm_post(self, token: str) -> dict[str, Any]:
        with self.delivery_lock:
            if self.closed:
                raise ValueError("Magoo is shutting down.")
            if self.pending is None or self.pending.token != token:
                raise ValueError("Preview the current batch before posting.")
            preview, self.pending = self.pending, None
            return self._post(preview.run_id, preview.bodies, confirm_digest=preview.digest)

    def cancel_post(self, token: str) -> None:
        with self.delivery_lock:
            if self.pending is not None and self.pending.token == token:
                self.pending = None

    def _post(
        self,
        run_id: int,
        bodies: dict[str, str],
        *,
        preview_only: bool = False,
        confirm_digest: str | None = None,
    ) -> dict[str, Any]:
        run = self._run(run_id)
        try:
            result = post.execute_post(
                run,
                repo_root=self.root,
                finding_ids=list(bodies),
                edited_bodies=bodies,
                preview_only=preview_only,
                confirm_digest=confirm_digest,
            )
            if result.get("posted"):
                with contextlib.suppress(OSError, store.StoreError):
                    run.update_state(
                        delivery={
                            "at": store.now(),
                            "mode": "browser",
                            "status": "posted",
                            "audit_error": result.get("audit_error"),
                        }
                    )
            return result
        except post.PostServiceError as exc:
            if exc.status == "unconfirmed":
                # Preserve the warning on refresh and in the portable report.
                with contextlib.suppress(OSError, store.StoreError):
                    run.update_state(
                        delivery={
                            "at": store.now(),
                            "mode": "browser",
                            "status": exc.status,
                            "error": str(exc),
                        }
                    )
                return {"status": exc.status, "message": str(exc)}
            raise
