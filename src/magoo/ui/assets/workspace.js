"use strict";

const $ = id => document.getElementById(id);
const nav = [...document.querySelectorAll("nav button")];
const launch = $("launch");
const parameters = new URLSearchParams(location.hash.slice(1));
const incoming = parameters.get("token");
if (incoming) {
  sessionStorage.setItem("magoo-token", incoming);
  history.replaceState(null, "", location.pathname);
}
const token = sessionStorage.getItem("magoo-token") || "";
let config;
let currentJob;
let jobKey;
let runKey;
let dirty = false;
let loadedRecipe;
let commentRun;
let comments;
let draftRows = [];
let approval;
let noticeTimeout;

async function api(path, body) {
  const options = {headers: {"X-Magoo-Token": token}};
  if (body !== undefined) {
    options.method = "POST";
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body);
  }
  const response = await fetch("/api/" + path, options);
  const content = response.headers.get("Content-Type") || "";
  const result = content.startsWith("application/json") ? await response.json() : await response.text();
  if (!response.ok) throw new Error(result.error || "Magoo did not respond.");
  return result;
}

function notify(message) {
  clearTimeout(noticeTimeout);
  $("notice").hidden = false;
  $("notice").textContent = message;
  noticeTimeout = setTimeout(() => { $("notice").hidden = true; }, 9000);
}

function command(button, action) {
  button.addEventListener("click", async () => {
    button.disabled = true;
    try {
      await action();
    } catch (error) {
      notify(error.message);
    } finally {
      button.disabled = false;
    }
  });
}

function makeButton(label, action, primary = false) {
  const button = document.createElement("button");
  button.type = "button";
  button.textContent = label;
  if (primary) button.classList.add("primary");
  command(button, action);
  return button;
}

function page(name) {
  for (const section of $("main").children) section.hidden = section.id !== name;
  for (const button of nav) {
    if (button.dataset.page === name) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  }
}

for (const button of nav) button.addEventListener("click", () => page(button.dataset.page));

async function copy(value) {
  try {
    await navigator.clipboard.writeText(value);
    notify("Copied.");
  } catch {
    const dialog = $("copy-fallback");
    const area = dialog.querySelector("textarea");
    area.value = value;
    dialog.showModal();
    area.focus();
    area.select();
  }
}

$("close-copy").onclick = () => $("copy-fallback").close();

function recipeOptions() {
  const groups = {project: "Committed", user: "Personal", starters: "Built-in", drafts: "Project drafts"};
  for (const select of [$("review-recipe"), $("read-recipe")]) {
    const selected = select.value;
    select.replaceChildren();
    if (select === $("review-recipe")) select.add(new Option("Use project default", ""));
    const seen = new Set();
    for (const [key, label] of Object.entries(groups)) {
      const names = config.recipes[key].filter(name => !seen.has(name));
      if (!names.length) continue;
      const group = document.createElement("optgroup");
      group.label = label;
      for (const name of names) {
        seen.add(name);
        group.append(new Option(name, name));
      }
      select.append(group);
    }
    if ([...select.options].some(option => option.value === selected)) select.value = selected;
    else if (select === $("read-recipe")) select.value = "standard";
  }
}

function toolControls() {
  const tool = config.tools.find(item => item.id === $("tool").value);
  $("model-field").hidden = !tool?.takes_model;
  $("model").value = "";
  $("models").replaceChildren(...(tool?.models || []).map(model => new Option(model.id, model.id)));
  $("effort-field").hidden = !tool?.efforts.length;
  $("effort").replaceChildren(new Option("Recipe default", ""),
    ...(tool?.efforts || []).map(effort => new Option(effort, effort)));
}

$("tool").addEventListener("change", toolControls);

const statuses = {
  checking: "Checking the PR and recipe",
  ready: "Plan ready",
  refused: "Plan refused",
  starting: "Starting review",
  running: "Review running",
  failed: "Review incomplete",
  stopped: "Review stopped",
  done: "Review complete",
  empty: "No changes to review",
};

function showJob(job) {
  currentJob = job;
  $("job").hidden = job.status === "idle";
  $("preview").disabled = ["checking", "starting", "running"].includes(job.status);
  $("start").disabled = dirty || job.status !== "ready";
  $("stop").hidden = !["running", "starting"].includes(job.status);
  const label = statuses[job.status] || job.status;
  if ($("job-status").textContent !== label) $("job-status").textContent = label;
  const progress = dirty && job.status === "ready"
    ? "Settings changed. Preview the new plan."
    : (job.message || (job.status === "running" ? job.progress : ""));
  $("progress").textContent = progress || "";
  $("progress").hidden = !progress;
  $("plan").textContent = job.plan || "";
  $("plan").hidden = !job.plan || job.status === "done" || job.status === "running";
  const key = JSON.stringify([job.status, job.run]);
  if (key !== jobKey) {
    jobKey = key;
    const finished = ["done", "failed", "stopped"].includes(job.status);
    $("job-actions").replaceChildren(...(finished && job.run
      ? runActions({id: job.run, status: job.status, target: "pr:"})
      : []));
  }
}

launch.addEventListener("input", () => {
  dirty = true;
  if (currentJob) showJob(currentJob);
});

launch.addEventListener("submit", async event => {
  event.preventDefault();
  $("preview").disabled = true;
  $("start").disabled = true;
  try {
    const result = await api("preview", Object.fromEntries(new FormData(launch)));
    dirty = false;
    showJob(result);
  } catch (error) {
    dirty = true;
    $("preview").disabled = false;
    notify(error.message);
  }
});

$("start").onclick = async () => {
  if (dirty || currentJob?.status !== "ready") return;
  $("start").disabled = true;
  try {
    showJob(await api("start", {preview: currentJob.preview}));
  } catch (error) {
    notify(error.message);
    poll();
  }
};

command($("stop"), async () => { showJob(await api("stop", {})); });

async function readReport(id) {
  const {url} = await api("open-report", {run: id});
  // Keep the launch form and any comment edits in place when the report opens.
  const link = document.createElement("a");
  link.href = url;
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  document.body.append(link);
  link.click();
  link.remove();
}

function runActions(run) {
  const buttons = [makeButton(run.status === "done" ? "Read report" : "Inspect run",
    () => readReport(run.id), run.status === "done")];
  if (run.status === "done" && run.target.startsWith("pr:")) {
    buttons.push(makeButton("Review comments", () => openComments(run.id)));
  }
  return buttons;
}

function showRuns(runs) {
  const key = JSON.stringify(runs);
  if (key === runKey) return;
  runKey = key;
  const container = $("run-list");
  container.replaceChildren();
  if (!runs.length) container.textContent = "No saved runs for this repository.";
  for (const run of runs) {
    const row = document.createElement("div");
    row.className = "run-row";
    const info = document.createElement("div");
    const heading = document.createElement("strong");
    heading.textContent = `Run ${run.id} · ${run.target || "Target unavailable"}`;
    const detail = document.createElement("p");
    detail.className = "muted";
    detail.textContent = [run.recipe, run.status, run.ended].filter(Boolean).join(" · ");
    info.append(heading, detail);
    const actions = document.createElement("div");
    actions.className = "actions";
    actions.append(...runActions(run));
    row.append(info, actions);
    container.append(row);
  }
}

let polling = false;
async function poll(restore = false) {
  if (polling) return;
  polling = true;
  try {
    const {job, runs} = await api("status");
    if (restore && job.options) {
      const options = job.options;
      launch.elements.target.value = options.target;
      $("review-recipe").value = options.recipe;
      $("tool").value = options.tool;
      toolControls();
      $("model").value = options.model;
      $("effort").value = options.effort;
      $("customize").open = Boolean(options.tool);
    }
    showJob(job);
    showRuns(runs);
  } catch (error) {
    notify(error.message);
  } finally {
    polling = false;
  }
}

async function openRecipe(template) {
  const ref = $("read-recipe").value;
  const recipe = await api("recipe?ref=" + encodeURIComponent(ref));
  loadedRecipe = template ? {...recipe, draft: "", revision: "", ref: ""} : {...recipe, ref};
  const edit = template || Boolean(recipe.draft);
  $("recipe-editor").hidden = false;
  $("recipe-heading").textContent = template ? "New project recipe draft" : recipe.name;
  $("recipe-source").textContent = recipe.source;
  $("recipe-name").value = template ? "" : recipe.name;
  $("recipe-name-field").hidden = !template;
  $("recipe-name").required = template;
  $("recipe-yaml").value = recipe.text;
  $("recipe-yaml").readOnly = !edit;
  $("save-recipe").hidden = !edit;
  $("use-recipe").hidden = template;
  if (template) $("recipe-name").focus();
}

command($("open-recipe"), () => openRecipe(false));
command($("new-recipe"), () => openRecipe(true));

$("recipe-editor").addEventListener("submit", async event => {
  event.preventDefault();
  if ($("save-recipe").hidden) return;
  $("save-recipe").disabled = true;
  try {
    const {reference, recipes} = await api("recipe", {
      name: $("recipe-name").value,
      text: $("recipe-yaml").value,
      draft: loadedRecipe.draft,
      revision: loadedRecipe.revision,
    });
    config.recipes = recipes;
    recipeOptions();
    if (![...$("read-recipe").options].some(option => option.value === reference)) {
      notify("Recipe saved. It now matches the committed version.");
      $("recipe-editor").hidden = true;
      return;
    }
    $("read-recipe").value = reference;
    await openRecipe(false);
    notify("Project recipe draft saved.");
  } catch (error) {
    notify(error.message);
  } finally {
    $("save-recipe").disabled = false;
  }
});

$("use-recipe").onclick = () => {
  $("review-recipe").value = loadedRecipe.ref;
  dirty = true;
  if (currentJob) showJob(currentJob);
  page("review");
  launch.elements.target.focus();
};

function keptBodies() {
  return Object.fromEntries(draftRows.filter(row => row.keep.checked)
    .map(row => [row.id, row.editor.value]));
}

function updateCommentCount() {
  const count = Object.keys(keptBodies()).length;
  $("comment-count").textContent = `${count} kept · ${comments.cap} maximum`;
  $("copy-batch").disabled = !count;
  $("preview-post").disabled = !comments.posting_available || !count || count > comments.cap;
}

async function openComments(id) {
  if (commentRun === id && comments) {
    page("comments");
    return;
  }
  const result = await api("drafts?run=" + id);
  commentRun = id;
  comments = result;
  draftRows = [];
  $("comment-target").textContent = `Run ${id} · ${comments.destination} · ${comments.head}`;
  const container = $("comment-list");
  container.replaceChildren();
  if (!comments.comments.length) container.textContent = "No open findings to post.";
  if (!comments.posting_available) {
    const reason = document.createElement("p");
    reason.textContent = comments.posting_reason || "Review the PR against its current base to post.";
    container.append(reason);
  }
  if (comments.warning) {
    const warning = document.createElement("p");
    warning.textContent = comments.warning;
    container.append(warning);
  }
  for (const [index, item] of comments.comments.entries()) {
    const article = document.createElement("article");
    article.className = "draft";
    const header = document.createElement("div");
    header.className = "draft-heading";
    const keep = document.createElement("input");
    keep.type = "checkbox";
    keep.checked = index < comments.cap;
    keep.addEventListener("change", updateCommentCount);
    const label = document.createElement("label");
    label.className = "keep";
    label.append(keep, `Keep ${item.priority} ${item.id} · ${item.title}`);
    const editor = document.createElement("textarea");
    editor.setAttribute("aria-label", "Draft " + item.id);
    editor.value = item.body;
    editor.rows = 5;
    editor.spellcheck = false;
    const copyButton = makeButton("Copy", () => copy(editor.value));
    copyButton.setAttribute("aria-label", "Copy draft " + item.id);
    header.append(label, copyButton);
    const placement = document.createElement("p");
    placement.className = "muted";
    placement.textContent = item.placement;
    article.append(header, placement, editor);
    container.append(article);
    draftRows.push({id: item.id, keep, editor});
  }
  updateCommentCount();
  page("comments");
}

command($("comment-report"), () => readReport(commentRun));
command($("copy-batch"), () => copy(Object.values(keptBodies()).join("\n\n---\n\n")));

$("comment-form").addEventListener("submit", async event => {
  event.preventDefault();
  const bodies = keptBodies();
  if ($("preview-post").disabled) return;
  $("preview-post").disabled = true;
  try {
    const result = await api("preview-post", {run: commentRun, bodies});
    if (!result.approval) {
      notify(result.message || "No comments are ready to post.");
      return;
    }
    approval = result.approval;
    $("payload").textContent = result.markdown;
    $("confirm-target").textContent = `${result.items} comments · reviewed commit ${comments.head}`;
    $("confirm-error").textContent = (result.warnings || []).join(" ");
    $("send-review").disabled = false;
    $("confirm-post").showModal();
  } catch (error) {
    notify(error.message);
  } finally {
    updateCommentCount();
  }
});

command($("copy-preview"), () => copy($("payload").textContent));
$("cancel-post").onclick = () => $("confirm-post").close();
$("confirm-post").addEventListener("close", () => {
  const token = approval;
  approval = undefined;
  if (token) api("cancel-post", {approval: token}).catch(error => notify(error.message));
});
$("confirm-post").addEventListener("cancel", event => {
  if ($("cancel-post").disabled) event.preventDefault();
});
$("send-review").onclick = async () => {
  if (!approval) return;
  $("send-review").disabled = true;
  $("cancel-post").disabled = true;
  try {
    const token = approval;
    approval = undefined;
    const result = await api("post", {approval: token});
    $("confirm-post").close();
    if (result.posted || result.status === "unconfirmed" || result.status === "duplicate") {
      comments.posting_available = false;
      updateCommentCount();
    }
    notify(result.posted
      ? ["Posted one review to GitHub.", result.audit_error].filter(Boolean).join(" ")
      : result.message || "No comments were posted.");
  } catch (error) {
    $("confirm-error").textContent = error.message;
  } finally {
    approval = undefined;
    $("cancel-post").disabled = false;
  }
};

async function connect() {
  try {
    config = await api("config");
    $("project").textContent = config.project;
    recipeOptions();
    $("tool").replaceChildren(new Option("Use recipe tool, model, and effort", ""),
      ...config.tools.map(tool => new Option(tool.name, tool.id)));
    toolControls();
    $("startup").hidden = true;
    $("main").hidden = false;
    await poll(true);
    setInterval(poll, 1100);
  } catch (error) {
    $("startup").textContent = error.message;
  }
}

connect();
