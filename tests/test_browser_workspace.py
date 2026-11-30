"""Exercise the connected workflow with real run artifacts and simulated providers."""

from __future__ import annotations

import json
from collections.abc import Iterator
from functools import partial
from http.client import HTTPConnection
from pathlib import Path
from threading import Thread
from typing import Any

import pytest
from crossby.api import AskRequest, AskResult
from tests.test_pipeline_and_receipts import (
    _baseline_payload,
    _challenge_payload,
    _final_challenge_payload,
    _ok_result,
    _preflight,
    _reconcile_payload,
    _reviewer_payload,
)

from magoo import store
from magoo.engine import pipeline
from magoo.findings.evidence import load_outcome
from magoo.method.lenses import LENSES
from magoo.report import walk
from magoo.targets import branch
from magoo.targets.base import PullRequestIdentity
from magoo.ui import workspace
from magoo.ui.server import ReviewServer


def _ask(request: AskRequest, **kwargs: Any) -> AskResult:
    prompt = request.prompt
    if "blind baseline code review" in prompt:
        payload = _baseline_payload()
    elif "Final Challenge (Phase 9)" in prompt:
        payload = _final_challenge_payload(prompt)
    elif "Phases 2-4" in prompt:
        payload = _reviewer_payload(list(LENSES))
    elif "Phase 5 (Adversarial Challenge)" in prompt:
        payload = _challenge_payload(["F1"])
    else:
        assert "Phases 7-8" in prompt
        payload = _reconcile_payload(finding_ids=["F1"])
    return _ok_result(request, payload)


@pytest.fixture
def services(
    repo_with_branch: Path, magoo_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[dict[str, str], list[dict[str, object]]]:
    target = branch.resolve(repo_with_branch, "feature")
    target.kind = "pr"
    target.label = "#123 Add div"
    target.pull_request = PullRequestIdentity(
        123, "acme/demo", target.checkout_ref, target.trusted_source.revision
    )
    monkeypatch.setattr(workspace.pr, "resolve", lambda root, ref: target)
    monkeypatch.setattr(
        workspace,
        "build_plan",
        partial(workspace.build_plan, preflight=_preflight, env={}, home=tmp_path),
    )
    monkeypatch.setattr(pipeline, "execute_run", partial(pipeline.execute_run, ask=_ask))
    monkeypatch.setattr(
        workspace.catalog,
        "tools",
        lambda: [
            {
                "id": "claude",
                "name": "Claude Code",
                "installed": True,
                "takes_model": True,
                "models": [{"id": "claude-sonnet-4"}],
                "efforts": ["high"],
            }
        ],
    )
    current = {"head": target.checkout_ref, "base": target.trusted_source.revision}
    posted: list[dict[str, object]] = []
    monkeypatch.setattr(
        walk,
        "fetch_delivery_snapshot",
        lambda root, identity: walk.DeliverySnapshot(current["head"], current["base"], []),
    )
    monkeypatch.setattr(walk, "post_review", lambda root, identity, payload: posted.append(payload))
    return current, posted


@pytest.fixture
def server(repo_with_branch: Path, services: object) -> Iterator[ReviewServer]:
    with ReviewServer(repo_with_branch) as web:
        thread = Thread(target=web.serve_forever)
        thread.start()
        try:
            yield web
        finally:
            web.shutdown()
            thread.join()
            web.workspace.close()


def _request(
    server: ReviewServer,
    path: str,
    body: dict[str, Any] | None = None,
    *,
    token: bool = True,
    origin: str | None = None,
    host: str | None = None,
) -> tuple[int, Any]:
    connection = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
    headers = {"Host": host or server.host}
    if token:
        headers["X-Magoo-Token"] = server.token
    if body is not None:
        headers.update({"Content-Type": "application/json", "Origin": origin or server.origin})
    try:
        connection.request(
            "POST" if body is not None else "GET",
            path,
            body=json.dumps(body) if body is not None else None,
            headers=headers,
        )
        response = connection.getresponse()
        payload = response.read().decode()
        if response.getheader("Content-Type", "").startswith("application/json"):
            return response.status, json.loads(payload)
        return response.status, payload
    finally:
        connection.close()


def _wait_for_worker(server: ReviewServer) -> None:
    worker = server.workspace.worker
    assert worker is not None
    worker.join(timeout=10)
    assert not worker.is_alive()


def test_browser_recipe_review_and_exact_post_workflow(
    server: ReviewServer,
    services: tuple[dict[str, str], list[dict[str, object]]],
) -> None:
    current, posted = services
    assert _request(server, "/api/status", token=False)[0] == 401
    assert _request(server, "/api/status", host="untrusted.example")[0] == 403
    assert _request(server, "/api/stop", {}, origin="https://untrusted.example")[0] == 403
    assert _request(server, "/report/unknown", token=False)[0] == 404
    assert _request(server, "/", token=False)[0] == 200

    status, starter = _request(server, "/api/recipe?ref=standard")
    assert status == 200
    save_recipe = {"name": "browser-review", "text": starter["text"]}
    status, saved = _request(server, "/api/recipe", save_recipe)
    assert status == 200, saved
    ref = saved["reference"]
    assert ref == ".magoo/recipes/browser-review.yml"
    assert ref in saved["recipes"]["drafts"]
    assert _request(server, "/api/recipe", save_recipe)[0] == 400
    assert _request(server, "/api/recipe", {**save_recipe, "name": "../outside"})[0] == 400

    options = {"target": "https://github.com/acme/demo/pull/123", "recipe": ref, "tool": "claude"}
    assert _request(server, "/api/preview", options)[0] == 202
    _wait_for_worker(server)
    job = _request(server, "/api/status")[1]["job"]
    assert job["status"] == "ready", job
    assert "GitHub delivery: draft" in job["plan"]
    assert server.workspace.runs() == []
    assert _request(server, "/api/start", {"preview": "outdated"})[0] == 400
    assert _request(server, "/api/start", {"preview": job["preview"]})[0] == 202
    assert _request(server, "/api/start", {"preview": job["preview"]})[0] == 400
    _wait_for_worker(server)
    job = _request(server, "/api/status")[1]["job"]
    assert job["status"] == "done", job
    assert job["exit_code"] == 1

    ticket = _request(server, "/api/open-report", {"run": job["run"]})[1]["url"]
    status, report = _request(server, ticket, token=False)
    assert status == 200
    assert "Final challenge <span>Confirmed</span>" in report
    status, drafts = _request(server, f"/api/drafts?run={job['run']}")
    assert status == 200, drafts
    assert drafts["comments"][0]["placement"] == "app.py:6"
    assert drafts["destination"] == "acme/demo#123"

    edit = "Please guard division by zero.\n\n```suggestion\n    return 0\n```"
    selection = {"run": job["run"], "bodies": {"F1": edit}}
    status, preview = _request(server, "/api/preview-post", selection)
    assert status == 200, preview
    assert edit in preview["markdown"]
    assert posted == []
    assert _request(server, "/api/cancel-post", {"approval": preview["approval"]})[0] == 200
    assert _request(server, "/api/post", {"approval": preview["approval"]})[0] == 400
    assert posted == []

    status, preview = _request(server, "/api/preview-post", selection)
    assert status == 200, preview
    head = current["head"]
    current["head"] = "changed"
    assert _request(server, "/api/post", {"approval": preview["approval"]})[0] == 400
    assert posted == []
    current["head"] = head

    status, preview = _request(server, "/api/preview-post", selection)
    assert status == 200, preview
    status, delivered = _request(server, "/api/post", {"approval": preview["approval"]})
    assert status == 200 and delivered["posted"] is True
    assert len(posted) == 1

    assert posted[0]["event"] == "COMMENT"
    assert posted[0]["commit_id"] == head
    assert posted[0]["comments"] == [{"path": "app.py", "line": 6, "side": "RIGHT", "body": edit}]
    assert _request(server, "/api/post", {"approval": preview["approval"]})[0] == 400
    assert len(posted) == 1


def test_browser_offers_inline_drafts_for_findings_beyond_the_saved_cap(
    server: ReviewServer,
) -> None:
    assert _request(server, "/api/preview", {"target": "123", "tool": "claude"})[0] == 202
    _wait_for_worker(server)
    job = server.workspace.current()
    assert _request(server, "/api/start", {"preview": job["preview"]})[0] == 202
    _wait_for_worker(server)
    run_id = server.workspace.current()["run"]
    run = store.find_run(server.workspace.root, run_id)
    plan = store.read_json(run.plan)
    plan["reporting"]["max_comments"] = 1
    store.write_json(run.plan, plan)
    outcome = load_outcome(run)
    later = outcome.findings[0].model_copy(
        update={"id": "F2", "location": "util.py:2", "suggestion": "    return None"}
    )
    outcome.findings.append(later)
    store.write_json(run.findings_json, outcome.model_dump(mode="json"))
    assert "F2" not in run.comments_draft_md.read_text(encoding="utf-8")

    status, drafts = _request(server, f"/api/drafts?run={run_id}")
    assert status == 200, drafts
    assert drafts["cap"] == 1
    draft = drafts["comments"][1]
    assert draft["placement"] == "util.py:2"
    assert "    return None" in draft["body"]
    status, preview = _request(
        server, "/api/preview-post", {"run": run_id, "bodies": {"F2": draft["body"]}}
    )
    assert status == 200, preview
    assert "#### `util.py:2` (RIGHT)" in preview["markdown"]
    assert "    return None" in preview["markdown"]
