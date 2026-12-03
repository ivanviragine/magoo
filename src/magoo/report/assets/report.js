"use strict";

document.documentElement.classList.add("js");

const copyStatus = document.getElementById("copy-status");
const fallback = document.getElementById("copy-fallback");
const textBox = fallback.querySelector("textarea");
fallback.querySelector("button").addEventListener("click", () => fallback.close());

for (const button of document.querySelectorAll("[data-copy]")) {
  button.hidden = false;
  button.addEventListener("click", async () => {
    const value = JSON.parse(button.dataset.copy);
    copyStatus.textContent = "";
    try {
      await navigator.clipboard.writeText(value);
      button.textContent = "Copied";
      copyStatus.textContent = button.getAttribute("aria-label") + " copied";
      clearTimeout(button.copyTimeout);
      button.copyTimeout = setTimeout(() => {
        button.textContent = button.getAttribute("aria-label").split(" for ")[0];
      }, 1400);
    } catch {
      textBox.value = value;
      if (!fallback.open) fallback.showModal();
      textBox.focus();
      textBox.select();
    }
  });
}

for (const details of document.querySelectorAll("details[data-turn]")) {
  details.addEventListener("toggle", () => {
    const pre = details.querySelector("pre");
    if (details.open && !pre.textContent) {
      pre.textContent = document.getElementById(details.dataset.turn).content.textContent;
    }
  });
}

if (window.parent !== window && document.body.hasAttribute("data-posting-available")) {
  window.parent.postMessage({
    type: "magoo-report-post-available",
    run: Number(document.body.dataset.run),
  }, "*");
}

for (const button of document.querySelectorAll("[data-post-finding]")) {
  if (window.parent !== window) {
    button.hidden = false;
    button.addEventListener("click", () => {
      // The workspace owns the authenticated preview and confirmation.
      window.parent.postMessage({
        type: "magoo-preview-finding",
        run: Number(document.body.dataset.run),
        id: button.dataset.postFinding,
      }, "*");
    });
  }
}

const filters = document.getElementById("filters");
const search = document.getElementById("search");
const priority = document.getElementById("priority");
const file = document.getElementById("file");
const historyView = document.getElementById("history");
const openView = document.getElementById("open-findings");
const openButton = document.getElementById("view-open");
const historyButton = document.getElementById("view-history");
const rows = [...document.querySelectorAll(".finding")];

function clearFilters() {
  search.value = "";
  priority.value = "";
  file.value = "";
}

function filterRows() {
  const query = search.value.trim().toLowerCase().split(/\s+/);
  const active = historyView.hidden ? openView : historyView;
  const items = [...active.querySelectorAll(".finding")];
  let visible = 0;
  for (const row of items) {
    const matches = query.every(term => row.dataset.search.toLowerCase().includes(term))
      && (!priority.value || row.dataset.priority === priority.value)
      && (!file.value || row.dataset.file === file.value);
    row.hidden = !matches;
    if (matches) visible++;
  }
  document.getElementById("result-count").textContent = items.length && !visible
    ? "No findings match these filters."
    : `Showing ${visible} of ${items.length}`;
}

function showHistory(show) {
  openView.hidden = show;
  historyView.hidden = !show;
  openButton.setAttribute("aria-pressed", String(!show));
  historyButton.setAttribute("aria-pressed", String(show));
  filterRows();
}

if (filters) {
  const paths = [...new Set(rows.map(row => row.dataset.file).filter(Boolean))].sort();
  for (const path of paths) file.add(new Option(path, path));
  filters.hidden = false;
  search.addEventListener("input", filterRows);
  priority.addEventListener("change", filterRows);
  file.addEventListener("change", filterRows);
  document.getElementById("clear-filters").addEventListener("click", () => {
    clearFilters();
    filterRows();
    search.focus();
  });
  openButton.addEventListener("click", () => showHistory(false));
  historyButton.addEventListener("click", () => showHistory(true));
  showHistory(false);
}

function followFragment() {
  let id;
  try {
    id = decodeURIComponent(location.hash.slice(1));
  } catch {
    return;
  }
  const target = document.getElementById(id);
  for (let ancestor = target?.parentElement; ancestor; ancestor = ancestor.parentElement) {
    if (ancestor.tagName === "DETAILS") ancestor.open = true;
  }
  if (target?.classList.contains("finding")) {
    clearFilters();
    showHistory(historyView.contains(target));
    const details = target.querySelector("details");
    details.open = true;
    details.querySelector("summary").focus({preventScroll: true});
    target.scrollIntoView();
  } else if (target?.tagName === "DETAILS") {
    target.open = true;
    target.querySelector("summary").focus({preventScroll: true});
    target.scrollIntoView();
  }
  const section = target?.closest(".report-section")?.id || "findings";
  for (const link of document.querySelectorAll("nav a")) {
    if (link.hash === "#" + section) link.setAttribute("aria-current", "location");
    else link.removeAttribute("aria-current");
  }
}

for (const link of document.querySelectorAll("nav a")) {
  link.addEventListener("click", () => {
    if (link.hash === location.hash) followFragment();
  });
}

window.addEventListener("hashchange", followFragment);
followFragment();
