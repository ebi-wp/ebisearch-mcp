// Draws the dashboard from the data the builder placed in the page (see
// page.py). Text from result files is only ever inserted as text, never as
// HTML. Colours come from dashboard.css, so charts follow light and dark mode.
"use strict";

const data = JSON.parse(document.getElementById("dashboard-data").textContent);
const css = getComputedStyle(document.documentElement);
const colour = (name) => css.getPropertyValue(`--${name}`).trim();

Chart.defaults.color = colour("muted");
Chart.defaults.borderColor = colour("grid");
Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;
Chart.defaults.maintainAspectRatio = false;

// ---------- Small helpers ----------

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (key === "class") node.className = value;
    else node.setAttribute(key, value);
  }
  for (const child of children) {
    if (child === null || child === undefined) continue;
    node.append(child instanceof Node ? child : String(child));
  }
  return node;
}

const day = (iso) =>
  new Date(iso).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
const dayTime = (iso) =>
  new Date(iso).toLocaleString("en-GB", {
    day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", timeZone: "UTC",
  }) + " UTC";
const seconds = (ms) => (ms === null || ms === undefined ? "–" : `${(ms / 1000).toFixed(ms < 1000 ? 2 : 1)} s`);
const percent = (rate) => (rate === null || rate === undefined ? "–" : `${Math.round(rate * 100)}%`);
const version = (meta) => meta.server_version || "unknown";
const label = (meta) => `${day(meta.run_at)} · v${version(meta)}`;
const chip = (text, status) => el("span", { class: `chip ${status}` }, text);

function metaLine(meta) {
  return `${dayTime(meta.run_at)} · v${version(meta)} · ${meta.environment}`;
}

// A table from column definitions: [heading, (row) => cell content, class?].
function fillTable(table, caption, rows, columns) {
  table.replaceChildren();
  table.append(el("caption", { class: "explain" }, caption));
  if (!rows.length) {
    table.append(el("tr", {}, el("td", { class: "empty" }, "No results yet.")));
    return;
  }
  table.append(el("thead", {}, el("tr", {}, ...columns.map(([heading]) => el("th", { scope: "col" }, heading)))));
  const body = el("tbody");
  for (const row of [...rows].reverse()) {
    body.append(el("tr", {}, ...columns.map(([, cell, cls]) => el("td", cls ? { class: cls } : {}, cell(row)))));
  }
  table.append(body);
}

// Tooltip lines naming where a point came from.
const sourceFooter = (metas) => (items) => {
  const meta = metas[items[0].dataIndex];
  return meta ? [metaLine(meta), meta.source] : [];
};

// ---------- Header, tiles and warnings ----------

document.getElementById("built").textContent =
  `Built ${dayTime(data.built_at)} from ${data.sources.kept} (kept by hand) ` +
  `and ${data.sources.saved} (saved by CI).`;

const tiles = document.getElementById("tiles");
for (const tile of data.tiles) {
  tiles.append(
    el("div", { class: `tile ${tile.status}`, title: tile.meta ? tile.meta.source : "" },
      el("div", { class: "level" }, tile.level),
      el("div", { class: "title" }, tile.title),
      el("div", { class: "value" }, tile.value),
      el("div", { class: "note" }, tile.note),
      tile.meta ? el("div", { class: "meta" }, metaLine(tile.meta)) : null),
  );
}
if (!data.tiles.length) tiles.append(el("p", { class: "empty" }, "No results yet."));

if (data.warnings.length) {
  const box = document.getElementById("warnings");
  box.hidden = false;
  box.append(el("strong", {}, `${data.warnings.length} result file(s) could not be read:`));
  box.append(el("ul", {}, ...data.warnings.map((warning) => el("li", {}, warning))));
}

// ---------- Protocol ----------

fillTable(
  document.getElementById("conformance-table"),
  "Newest first.",
  data.conformance,
  [
    ["Run", (row) => dayTime(row.meta.run_at)],
    ["Version", (row) => version(row.meta)],
    ["Environment", (row) => row.meta.environment],
    ["Result", (row) => chip(row.result, row.ok ? "good" : "bad")],
    ["MCP scenarios", (row) => `${row.scenarios_passed} passed, ${row.scenarios_expected_to_fail} expected to fail`],
    ["Tool checks", (row) => `${row.tool_checks_passed} of ${row.tool_checks}`],
    ["Problems", (row) => row.problems.join("; ") || "–", "wrap"],
    ["Source", (row) => row.meta.source, "source"],
  ],
);

// ---------- Speed ----------

const toolNames = Object.keys(data.speed).sort();
const pretty = (tool) => tool.replaceAll("_", " ");
let speedChart = null;
let partsChart = null;

function drawSpeed(tool) {
  for (const button of document.querySelectorAll("#speed-tools button")) {
    button.setAttribute("aria-pressed", String(button.dataset.tool === tool));
  }
  const first = data.speed[tool].first || [];
  const repeat = data.speed[tool].repeat || [];
  const metas = first.map((point) => point.meta);
  const line = (points, key, name, colourName, dashed = false) => ({
    label: name,
    data: points.map((point) => point[key]),
    borderColor: colour(colourName),
    backgroundColor: colour(colourName),
    borderDash: dashed ? [6, 4] : [],
    tension: 0.2,
    spanGaps: true,
  });
  speedChart?.destroy();
  speedChart = new Chart(document.getElementById("speed-chart"), {
    type: "line",
    data: {
      labels: metas.map(label),
      datasets: [
        line(first, "p50", "First call, p50", "p50"),
        line(first, "p95", "First call, p95", "p95", true),
        line(repeat, "p50", "Repeat, p50", "repeat"),
      ],
    },
    options: {
      interaction: { mode: "index", intersect: false },
      scales: { y: { beginAtZero: true, title: { display: true, text: "seconds" }, ticks: { callback: (v) => v / 1000 } } },
      plugins: {
        tooltip: {
          callbacks: { label: (item) => `${item.dataset.label}: ${seconds(item.raw)}`, footer: sourceFooter(metas) },
        },
      },
    },
  });

  const parts = [
    ["ebi_search", "EBI Search", "part-ebi-search"],
    ["queue", "Queue", "part-queue"],
    ["our_server", "Our server", "part-our-server"],
    ["network", "Network", "part-network"],
  ];
  partsChart?.destroy();
  partsChart = new Chart(document.getElementById("speed-parts-chart"), {
    type: "bar",
    data: {
      labels: metas.map(label),
      datasets: parts.map(([key, name, colourName]) => ({
        label: name,
        data: first.map((point) => point.parts[key]),
        backgroundColor: colour(colourName),
      })),
    },
    options: {
      scales: {
        x: { stacked: true },
        y: { stacked: true, beginAtZero: true, title: { display: true, text: "seconds" }, ticks: { callback: (v) => v / 1000 } },
      },
      plugins: {
        tooltip: {
          callbacks: {
            // Not measured (e.g. the queue before v0.24) is shown as such, not as 0.
            label: (item) => `${item.dataset.label}: ${item.raw === null ? "not measured" : seconds(item.raw)}`,
            footer: sourceFooter(metas),
          },
        },
      },
    },
  });
}

const toolButtons = document.getElementById("speed-tools");
for (const tool of toolNames) {
  toolButtons.append(el("button", { type: "button", "data-tool": tool, "aria-pressed": "false" }, pretty(tool)));
}
toolButtons.addEventListener("click", (event) => {
  const tool = event.target.closest("button")?.dataset.tool;
  if (tool) drawSpeed(tool);
});
if (toolNames.length) drawSpeed(toolNames.includes("global_search") ? "global_search" : toolNames[0]);

fillTable(
  document.getElementById("speed-table"),
  "Each speed run, newest first.",
  data.speed_runs,
  [
    ["Run", (row) => dayTime(row.meta.run_at)],
    ["Version", (row) => version(row.meta)],
    ["Environment", (row) => row.meta.environment],
    ["Requests", (row) => row.requests],
    ["Failed: EBI Search", (row) => row.failed_ebi_search],
    ["Failed: ours", (row) => chip(row.failed_ours, row.failed_ours ? "bad" : "good")],
    ["Source", (row) => row.meta.source, "source"],
  ],
);

// ---------- Load ----------

fillTable(
  document.getElementById("load-table"),
  "Each kept load-test run, newest first.",
  data.load,
  [
    ["Run", (row) => dayTime(row.meta.run_at)],
    ["Test", (row) => row.test],
    ["Version", (row) => version(row.meta)],
    ["Environment", (row) => row.meta.environment],
    ["Result", (row) => chip(row.passed ? "Passed" : row.stopped_early ? "Stopped early" : "Failed", row.passed ? "good" : "bad")],
    ["Requests a second", (row) => row.requests_per_second],
    ["Answers", (row) => row.answers],
    ["Not started", (row) => row.answers_not_started],
    ["Failed: EBI Search", (row) => row.failed_ebi_search],
    ["Failed: ours", (row) => row.failed_ours],
    ["Busy", (row) => (row.busy === null ? "not counted" : row.busy)],
    ["Total p50 / p95", (row) => `${seconds(row.total.p50)} / ${seconds(row.total.p95)}`],
    ["Queue p50 / p95", (row) => (row.queue ? `${seconds(row.queue.p50)} / ${seconds(row.queue.p95)}` : "not measured")],
    ["Source", (row) => row.meta.source, "source"],
  ],
);

// ---------- Agent ----------

const agentMetas = data.agent.map((row) => row.meta);
const rateAxis = { min: 0, max: 1, ticks: { callback: (v) => `${Math.round(v * 100)}%` } };
const rateTooltip = (metas) => ({
  callbacks: { label: (item) => `${item.dataset.label}: ${percent(item.raw)}`, footer: metas ? sourceFooter(metas) : undefined },
});

new Chart(document.getElementById("agent-chart"), {
  type: "bar",
  data: {
    labels: agentMetas.map(label),
    datasets: [
      { label: "With our tools", data: data.agent.map((row) => row.with_tools_rate), backgroundColor: colour("with-tools") },
      { label: "Without tools", data: data.agent.map((row) => row.without_tools_rate), backgroundColor: colour("without-tools") },
    ],
  },
  options: { scales: { y: rateAxis }, plugins: { tooltip: rateTooltip(agentMetas) } },
});

const latestAgent = data.agent.at(-1);
const types = latestAgent ? latestAgent.by_type : [];
new Chart(document.getElementById("agent-types-chart"), {
  type: "bar",
  data: {
    labels: types.map((row) => pretty(row.question_type)),
    datasets: [
      { label: "With our tools", data: types.map((row) => row.with_tools), backgroundColor: colour("with-tools") },
      { label: "Without tools", data: types.map((row) => row.without_tools), backgroundColor: colour("without-tools") },
    ],
  },
  options: { indexAxis: "y", scales: { x: rateAxis }, plugins: { tooltip: rateTooltip(null) } },
});

const counts = (c) => `${c.passed} passed, ${c.failed} failed, ${c.not_attempted} did not know` +
  (c.not_counted ? `, ${c.not_counted} not counted` : "") + (c.errors ? `, ${c.errors} errors` : "");

fillTable(
  document.getElementById("agent-table"),
  "Each official run, newest first.",
  data.agent,
  [
    ["Run", (row) => dayTime(row.meta.run_at)],
    ["Version", (row) => version(row.meta)],
    ["Environment", (row) => row.meta.environment],
    ["Questions × repeats", (row) => `${row.questions} × ${row.repeats}`],
    ["With tools", (row) => `${percent(row.with_tools_rate)} (${counts(row.with_tools)})`, "wrap"],
    ["Without tools", (row) => `${percent(row.without_tools_rate)} (${counts(row.without_tools)})`, "wrap"],
    ["AI / judge", (row) => `${row.model} / ${row.judge || "–"}`],
    ["Source", (row) => row.meta.source, "source"],
  ],
);
