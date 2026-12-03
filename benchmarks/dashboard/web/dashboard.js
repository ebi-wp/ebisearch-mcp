// Draws the dashboard from the data the builder placed in the page (page.py).
//
// Every section is drawn from whatever results exist, one or thousands; a
// section with none says so in place of its chart. Text from result files is
// only ever inserted as text, never as HTML. Colours come from dashboard.css,
// so everything follows the light or dark theme.
"use strict";

const data = JSON.parse(document.getElementById("dashboard-data").textContent);

// The speed test's tools (results saved under their old names are shown under
// these; summary.py): matching domains first (most answers in our agent runs
// start with it), then the others in the speed test's own order; any other
// tool a result names follows.
const TOOL_ORDER = ["get_matching_domains", "get_matching_entries", "get_entries_by_id", "get_cross_references"];
const TOOL_NAMES = {
  get_matching_domains: "Matching domains",
  get_matching_entries: "Matching entries",
  get_entries_by_id: "Entries by ID",
  get_cross_references: "Cross-references",
};
// Parts of a request's time, as the speed and load tests split them:
// [key, name, colour, short name for one-line summaries].
const PARTS = [
  ["ebi_search", "EBI Search", "accent", "EBI Search"],
  ["queue", "Waiting in the queue", "part-2", "queue"],
  ["our_server", "MCP server", "part-3", "MCP server"],
  ["network", "Network", "part-4", "network"],
];
// How many recent conformance runs the strip shows and the headline counts;
// every run stays in the table.
const RECENT_RUNS = 10;
// Rows per page in the tables.
const PAGE_SIZE = 20;

// ---------- Helpers ----------

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value === null || value === undefined) continue;
    if (key === "class") node.className = value;
    else node.setAttribute(key, value);
  }
  for (const child of children) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child instanceof Node ? child : String(child));
  }
  return node;
}

function svg(tag, attrs = {}, ...children) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
  node.append(...children);
  return node;
}

const css = () => getComputedStyle(document.documentElement);
const colour = (name) => css().getPropertyValue(`--${name}`).trim();

const day = (iso) => new Date(iso).toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" });
const dayTime = (iso) =>
  new Date(iso).toLocaleString("en-GB", {
    day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", timeZone: "UTC",
  }) + " UTC";
const shortDayTime = (iso) =>
  new Date(iso).toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", timeZone: "UTC" });

// Milliseconds as a readable time: 7 ms, 0.68 s, 22.1 s.
function duration(ms) {
  if (ms === null || ms === undefined) return "–";
  if (ms < 100) return `${Math.round(ms)} ms`;
  if (ms < 10000) return `${(ms / 1000).toFixed(2)} s`;
  return `${(ms / 1000).toFixed(1)} s`;
}
// A round axis value: 10 ms, 100 ms, 1 s, 10 s.
const axisTime = (ms) => (ms < 1000 ? `${ms} ms` : `${ms / 1000} s`);
const percent = (rate) => (rate === null || rate === undefined ? "–" : `${Math.round(rate * 100)}%`);
const version = (meta) => (meta.server_version ? `v${meta.server_version}` : "unknown version");
const metaLine = (meta) => `${version(meta)} · ${meta.environment} · ${shortDayTime(meta.run_at)}`;
const prettyType = (name) => name.replaceAll("_", " ").replace(/\bid\b/g, "ID");
// An example question of each type (from questions.json), shown on hover.
const TYPE_EXAMPLES = {
  ambiguous_organism: "What does the Zbed4 gene do? (no species given)",
  chat: "hello",
  complex: "Give the Ensembl gene ID and the HGNC ID of the human insulin gene.",
  drug: "Find amprenavir in ChEMBL.",
  entry_name: "What is P53_HUMAN?",
  general_knowledge: "What is DNA?",
  known_id: "What is P69905?",
  known_id_not_found: "What is UniProt entry Q9ZZZ9? (does not exist)",
  links_between_entries: "Which 3D structures exist for protein P42212?",
  misspelt: "green flourescent protein",
  no_results: "xqzvbnwplk",
  person: "Who was John Sulston? Find an obituary.",
  recent_data: "What is the EverGreen fluorescent protein?",
  simple: "What is green fluorescent protein?",
  tool_lookup: "Where can I find Clustal Omega?",
  very_long: "A long question of several sentences, e.g. preparing a teaching session",
};

// The newest row on prod, or the newest of any environment if none is.
function latest(rows) {
  const prod = rows.filter((row) => row.meta.environment === "prod");
  return (prod.length ? prod : rows).at(-1) || null;
}

// A conformance run's state (summary.py): its name, and how it is drawn. A check
// that EBI Search couldn't answer, or whose request timed out before the server
// answered, did not complete: it is shown as such, never as failed.
const STATUS = {
  ok: { label: "All passed", kind: "good" },
  problems: { label: "Failed", kind: "bad" },
  ebi_search: { label: "Not completed: EBI Search unavailable", kind: "warn" },
  no_reply: { label: "Not completed: no reply", kind: "warn" },
};

// The conformance test's two numbers: the official MCP test (the scenarios for
// features this server offers) and our tool checks.
function conformanceScores(row) {
  const scenarios = row.scenarios_passed + row.scenarios_failed;
  return {
    standard: `${row.scenarios_passed}/${scenarios}`,
    tools: `${row.tool_checks_passed}/${row.tool_checks}`,
  };
}

// What did not pass, one short line each: what failed, and what did not
// complete and why (with the time it took).
function conformanceLines(row) {
  const scenarios = row.problems.filter((p) => p.startsWith("MCP scenario: "));
  const tools = row.problems.filter((p) => !p.startsWith("MCP scenario: "));
  const lines = [];
  if (scenarios.length) lines.push(`MCP standard failed: ${scenarios.map((p) => p.replace("MCP scenario: ", "")).join(", ")}`);
  if (tools.length) lines.push(`Tool check failed: ${tools.join(", ")}`);
  // "multi search: EBI Search didn't answer in time": counted per reason.
  const reasons = new Map();
  for (const item of row.not_counted) {
    const why = item.slice(item.indexOf(": ") + 2);
    reasons.set(why, (reasons.get(why) || 0) + 1);
  }
  for (const [why, count] of reasons) lines.push(`${count} not completed: ${why}`);
  if (!lines.length) lines.push(`The MCP standard and all ${row.tool_checks} tool checks passed`);
  return lines;
}

// A status mark: good (tick), bad (cross), warn (!, EBI Search's fault) or
// neutral (dash, never reached our server). Also takes true / false.
function statusIcon(kind, size = 26) {
  if (kind === true) kind = "good";
  if (kind === false) kind = "bad";
  const stroke = { fill: "none", "stroke-width": "2.6", "stroke-linecap": "round", "stroke-linejoin": "round" };
  const marks = {
    good: () => svg("path", { d: "M8 14.5l4 4 8-9", stroke: "#fff", ...stroke }),
    bad: () => svg("path", { d: "M9.5 9.5l9 9M18.5 9.5l-9 9", stroke: "#fff", ...stroke }),
    warn: () => svg("path", { d: "M14 7.5v8M14 20.5v.1", stroke: "#0b0b0b", ...stroke }),
    neutral: () => svg("path", { d: "M9 14h10", stroke: "#fff", ...stroke }),
  };
  return svg("svg", { width: size, height: size, viewBox: "0 0 28 28", class: "status-icon", "aria-hidden": "true" },
    svg("circle", { cx: "14", cy: "14", r: "14", fill: `var(--mark-${kind})` }), marks[kind]());
}

function empty(text) {
  return el("div", { class: "empty" }, text);
}

// A small tooltip for marks drawn without Chart.js; also shown on keyboard focus.
const tip = document.getElementById("tip");
function withTip(node, lines) {
  const show = (x, y) => {
    tip.replaceChildren(el("b", {}, lines[0]), ...lines.slice(1).map((line) => el("span", {}, line)));
    tip.hidden = false;
    const box = tip.getBoundingClientRect();
    tip.style.left = `${Math.min(Math.max(8, x - box.width / 2), window.innerWidth - box.width - 8)}px`;
    tip.style.top = `${Math.max(8, y - box.height - 12)}px`;
  };
  node.addEventListener("pointermove", (event) => show(event.clientX, event.clientY));
  node.addEventListener("focus", () => {
    const box = node.getBoundingClientRect();
    show(box.left + box.width / 2, box.top);
  });
  for (const type of ["pointerleave", "blur"]) node.addEventListener(type, () => (tip.hidden = true));
  node.setAttribute("aria-label", lines.join(", "));
  return node;
}

// A table from columns: [heading, (row) => cell, class?]; newest row first,
// PAGE_SIZE rows a page.
function fillTable(id, rows, columns, page = 0) {
  const box = document.getElementById(id);
  if (!rows.length) {
    box.replaceChildren(empty("No results yet."));
    return;
  }
  const newestFirst = [...rows].reverse();
  const pages = Math.ceil(newestFirst.length / PAGE_SIZE);
  const shown = newestFirst.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE);
  const head = el("thead", {}, el("tr", {}, ...columns.map(([heading]) => el("th", { scope: "col" }, heading))));
  const body = el("tbody", {}, ...shown.map((row) =>
    el("tr", {}, ...columns.map(([, cell, cls]) => el("td", cls ? { class: cls } : {}, cell(row))))));
  const parts = [el("div", { class: "table-scroll" }, el("table", {}, head, body))];
  if (pages > 1) {
    const turn = (label, to, disabled) => {
      const button = el("button", { type: "button", class: "page-button" }, label);
      button.disabled = disabled;
      button.addEventListener("click", () => fillTable(id, rows, columns, to));
      return button;
    };
    const first = page * PAGE_SIZE + 1;
    parts.push(el("div", { class: "pager" },
      el("span", {}, `Runs ${first}–${first + shown.length - 1} of ${newestFirst.length}, newest first`),
      el("div", {}, turn("Newer", page - 1, page === 0), turn("Older", page + 1, page === pages - 1))));
  }
  box.replaceChildren(...parts);
}

for (const button of document.querySelectorAll(".toggle[aria-controls]")) {
  button.addEventListener("click", () => {
    const box = document.getElementById(button.getAttribute("aria-controls"));
    box.hidden = !box.hidden;
    button.setAttribute("aria-expanded", String(!box.hidden));
    button.textContent = box.hidden ? "Show table" : "Hide table";
  });
}

// ---------- Theme: Auto follows the system; the choice is remembered here only ----------

const THEME_KEY = "ebisearch-mcp-dashboard-theme";
function storedTheme() {
  try {
    return localStorage.getItem(THEME_KEY) || "auto";
  } catch {
    return "auto";
  }
}
function applyTheme(choice) {
  if (choice === "auto") delete document.documentElement.dataset.theme;
  else document.documentElement.dataset.theme = choice;
  for (const button of document.querySelectorAll("#theme button")) {
    button.setAttribute("aria-pressed", String(button.dataset.themeChoice === choice));
  }
}
document.getElementById("theme").addEventListener("click", (event) => {
  const choice = event.target.closest("button")?.dataset.themeChoice;
  if (!choice) return;
  try {
    localStorage.setItem(THEME_KEY, choice);
  } catch {
    // Storage blocked (e.g. a private window): the choice lasts for this visit.
  }
  applyTheme(choice);
  drawCharts();
});
applyTheme(storedTheme());
window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => drawCharts());

// ---------- Header, warnings, footer ----------

const newest = [...data.conformance, ...data.speed_runs, ...data.load, ...data.agent]
  .map((row) => row.meta.run_at).sort().at(-1);
const total = data.conformance.length + data.speed_runs.length + data.load.length + data.agent.length;
document.getElementById("updated").textContent = newest
  ? `${total} saved ${total === 1 ? "result" : "results"} · newest ${dayTime(newest)}`
  : "No saved results yet";
document.getElementById("sources").textContent =
  `Built ${dayTime(data.built_at)} from ${data.sources.kept} (kept by hand) and ${data.sources.saved} (saved by CI).`;

if (data.warnings.length) {
  const box = document.getElementById("warnings");
  box.hidden = false;
  box.append(
    el("strong", {}, `${data.warnings.length} result file(s) could not be read and are left out:`),
    el("ul", {}, ...data.warnings.map((warning) => el("li", {}, warning))),
  );
}

// ---------- Headline tiles ----------

function tile(label, valueNode, details, meta) {
  return el("div", { class: "tile" },
    el("span", { class: "label" }, label),
    valueNode,
    ...details,
    el("span", { class: "meta" }, meta ? `Ran ${shortDayTime(meta.run_at)} · ${version(meta)} · ${meta.environment}` : ""));
}
const noneTile = (label, text) => tile(label, el("span", { class: "value none" }, text), [], null);

function drawTiles() {
  const tiles = [];

  const conformance = latest(data.conformance);
  if (conformance) {
    const status = STATUS[conformance.status];
    const scores = conformanceScores(conformance);
    tiles.push(tile("Latest conformance test",
      el("span", { class: "value small-value" }, statusIcon(status.kind, 22), status.label.split(":")[0]),
      [
        el("div", { class: "scores" },
          el("div", {}, el("b", {}, scores.standard), el("span", {}, "MCP standard")),
          el("div", {}, el("b", {}, scores.tools), el("span", {}, "Our tools"))),
        ...conformanceLines(conformance).map((line) => el("span", { class: "detail" }, line)),
      ],
      conformance.meta));
  } else tiles.push(noneTile("Latest conformance test", "No results yet"));

  const run = latest(data.speed_runs);
  if (run) {
    // Each tool's median time for a new search in that run, and its change
    // since the run before.
    const rows = toolNames().map((tool) => {
      const points = (data.speed[tool] || {}).first || [];
      const index = points.findIndex((p) => p.meta.source === run.meta.source);
      const point = points[index];
      const before = index > 0 ? points[index - 1] : null;
      const change = point && before && point.p50 !== null && before.p50 !== null ? point.p50 - before.p50 : null;
      return el("div", { class: "tool-row" },
        el("span", { class: "name" }, TOOL_NAMES[tool] || tool),
        el("b", {}, point ? duration(point.p50) : "–"),
        el("span", { class: change === null ? "change" : change > 0 ? "change worse" : "change better" },
          change === null ? "" : `${change > 0 ? "▲" : "▼"} ${duration(Math.abs(change))}`));
    });
    // How many new searches each median time is from: the same for every tool
    // unless some failed, which are left out.
    const counts = toolNames()
      .map((tool) => (((data.speed[tool] || {}).first || []).find((p) => p.meta.source === run.meta.source) || {}).count)
      .filter((n) => n !== null && n !== undefined);
    const fewest = Math.min(...counts);
    const sameCount = counts.every((n) => n === fewest);
    // The arrows are only explained once there is a run before to compare with.
    const anyChange = rows.some((row) => row.lastChild.textContent !== "");
    const notOk = unsuccessful(run);
    tiles.push(tile("Latest speed test",
      el("span", { class: "value small-value" }, statusIcon(failureKind(run), 22), notOk ? `${notOk} of ${run.requests} requests did not succeed` : `All ${run.requests} requests succeeded`),
      [
        el("span", { class: "rows-head" }, "Median time per tool"),
        el("div", { class: "tool-rows" }, ...rows),
        notOk ? el("span", { class: "detail" }, causesRecorded(run) ? failureText(run) : "Cause not recorded: saved before failures carried a cause") : null,
        el("span", { class: "detail" }, `From ${sameCount ? "" : "at least "}${fewest} new searches per tool`),
        anyChange ? el("span", { class: "detail" }, "▲ slower, ▼ faster than the run before") : null,
      ],
      run.meta));
  } else tiles.push(noneTile("Latest speed test", "No results yet"));

  const load = data.load.at(-1);
  if (load) {
    const label = load.passed ? "Passed" : load.stopped_early ? "Stopped" : "Failed";
    tiles.push(tile(`Latest load test (${load.test})`,
      el("span", { class: "value" }, statusIcon(load.passed), label),
      [el("span", { class: "detail" }, `${load.requests_per_second} requests a second got through · ${failureText(load)}`)],
      load.meta));
  } else tiles.push(noneTile("Latest load test", "No results yet"));

  const agent = latest(data.agent);
  if (agent) {
    const gain = agent.with_tools_rate !== null && agent.without_tools_rate !== null
      ? Math.round((agent.with_tools_rate - agent.without_tools_rate) * 100) : null;
    const bar = (rate, name) => el("div", { class: "track" }, (() => {
      const fill = el("span", {});
      fill.style.width = `${Math.round((rate || 0) * 100)}%`;
      fill.style.background = `var(--${name})`;
      return fill;
    })());
    tiles.push(tile("Latest agent benchmark: AI answers passed with our tools",
      el("span", { class: "value" }, percent(agent.with_tools_rate)),
      [
        el("span", { class: "detail" }, `vs ${percent(agent.without_tools_rate)} without tools`,
          gain === null ? null : el("span", { class: gain >= 0 ? "better" : "worse" }, ` · ${gain >= 0 ? "+" : ""}${gain} points`)),
        el("div", { class: "bars" }, bar(agent.with_tools_rate, "accent"), bar(agent.without_tools_rate, "deemph")),
      ],
      agent.meta));
  } else tiles.push(noneTile("Latest agent benchmark", "No results yet"));

  document.getElementById("tiles").replaceChildren(...tiles);
}

// ---------- Protocol: one mark per run ----------

function drawConformance() {
  const box = document.getElementById("conformance-strip");
  const rows = data.conformance;
  if (!rows.length) {
    box.replaceChildren(empty("No conformance results yet. CI saves one every Monday."));
    return;
  }
  const recent = rows.slice(-RECENT_RUNS);
  // Each run: its mark, with its date and version underneath.
  const strip = el("div", { class: "strip" }, ...recent.map((row) =>
    el("div", { class: "run" },
      withTip(el("button", { type: "button", class: STATUS[row.status].kind }), [
        `${STATUS[row.status].label} · ${shortDayTime(row.meta.run_at)}`,
        `MCP standard ${conformanceScores(row).standard} · our tools ${conformanceScores(row).tools}`,
        ...conformanceLines(row),
        `${version(row.meta)} · ${row.meta.environment}`,
      ]),
      el("span", {}, day(row.meta.run_at)),
      el("span", {}, version(row.meta)))));
  const problems = rows.filter((row) => row.status === "problems").length;
  const axis = el("p", { class: "strip-note" },
    `Last ${recent.length} of ${rows.length} runs · ${problems} failed in all · every run is in the table`);
  box.replaceChildren(strip, axis);
}

// ---------- Service: speed ----------

let speedCall = "first";
const charts = [];

function toolNames() {
  const known = TOOL_ORDER.filter((tool) => data.speed[tool]);
  return [...known, ...Object.keys(data.speed).filter((tool) => !known.includes(tool)).sort()];
}

// A log axis from the decade below the fastest time to the decade above the slowest.
function logRange(values) {
  const real = values.filter((v) => v !== null && v > 0);
  if (!real.length) return { min: 10, max: 10000 };
  return {
    min: 10 ** Math.floor(Math.log10(Math.min(...real))),
    max: 10 ** Math.ceil(Math.log10(Math.max(...real))),
  };
}

function tooltipStyle() {
  return {
    backgroundColor: colour("card"),
    titleColor: colour("ink"),
    bodyColor: colour("ink-2"),
    footerColor: colour("muted"),
    borderColor: colour("ring"),
    borderWidth: 1,
    padding: 10,
    cornerRadius: 10,
    boxPadding: 4,
    usePointStyle: true,
    titleFont: { weight: "600" },
    footerFont: { weight: "400", size: 11 },
  };
}

function drawSpeed() {
  const box = document.getElementById("speed-multiples");
  const tools = toolNames();
  if (!tools.length) {
    box.replaceChildren(empty("No speed results yet. CI runs the speed test on prod every Monday."));
    return;
  }
  const all = tools.flatMap((tool) => Object.values(data.speed[tool]).flat());
  const range = logRange(all.flatMap((point) => [point.p50, point.p95]));
  box.replaceChildren();
  for (const tool of tools) {
    const points = data.speed[tool][speedCall] || [];
    const now = points.at(-1);
    const canvas = el("canvas", { role: "img", "aria-label": `${TOOL_NAMES[tool] || tool}: median and slow answer times per speed run` });
    box.append(el("div", { class: "multiple" },
      el("span", { class: "name" }, TOOL_NAMES[tool] || tool),
      el("span", { class: "now" }, now ? duration(now.p50) : "–", el("small", {}, now ? `median${speedCall === "repeat" ? " (same search again)" : ""}, ${day(now.meta.run_at)}` : "no runs")),
      el("div", { class: "chart-frame" }, canvas)));
    const metas = points.map((point) => point.meta);
    charts.push(new Chart(canvas, {
      type: "line",
      data: {
        labels: metas.map((meta) => day(meta.run_at)),
        datasets: [
          {
            label: "1 in 20 (p95)",
            data: points.map((point) => point.p95),
            borderWidth: 0,
            pointRadius: 0,
            pointHoverRadius: 0,
            backgroundColor: colour("wash"),
            fill: "+1",
            spanGaps: true,
          },
          {
            label: "Median (p50)",
            data: points.map((point) => point.p50),
            borderColor: colour("accent"),
            backgroundColor: colour("accent"),
            borderWidth: 2,
            pointRadius: 4.5,
            pointHoverRadius: 6,
            pointBorderColor: colour("sunk"),
            pointBorderWidth: 2,
            tension: 0,
            spanGaps: true,
          },
        ],
      },
      options: {
        animation: false,
        interaction: { mode: "index", intersect: false },
        layout: { padding: { right: 6, top: 4 } },
        scales: {
          x: { grid: { display: false }, ticks: { maxRotation: 0, autoSkip: true, maxTicksLimit: 4, font: { size: 10 } } },
          y: {
            type: "logarithmic",
            min: range.min,
            max: range.max,
            grid: { color: colour("grid") },
            border: { display: false },
            ticks: {
              font: { size: 10 },
              // Only the powers of ten: 10 ms, 100 ms, 1 s, 10 s, 100 s.
              callback: (value) => (Math.abs(Math.log10(value) % 1) < 1e-9 ? axisTime(value) : null),
            },
          },
        },
        plugins: {
          legend: { display: false },
          tooltip: {
            ...tooltipStyle(),
            itemSort: (a, b) => b.datasetIndex - a.datasetIndex,
            callbacks: {
              title: (items) => shortDayTime(metas[items[0].dataIndex].run_at),
              label: (item) => ` ${item.dataset.label}: ${duration(item.raw)}`,
              footer: (items) => [`${version(metas[items[0].dataIndex])} · ${metas[items[0].dataIndex].environment}`],
            },
          },
        },
      },
    }));
  }
}

for (const button of document.querySelectorAll("#speed-call button")) {
  button.addEventListener("click", () => {
    speedCall = button.dataset.call;
    for (const other of document.querySelectorAll("#speed-call button")) {
      other.setAttribute("aria-pressed", String(other === button));
    }
    drawCharts();
  });
}

const swatch = (colourName) => {
  const dot = el("i", { class: "swatch" });
  dot.style.background = `var(--${colourName})`;
  return dot;
};

function drawParts() {
  const box = document.getElementById("speed-parts");
  const rows = toolNames()
    .map((tool) => [tool, ((data.speed[tool] || {}).first || []).at(-1)])
    .filter(([, point]) => point);
  if (!rows.length) {
    box.replaceChildren(empty("No speed results yet."));
    return;
  }
  const totalOf = (point) => PARTS.reduce((sum, [key]) => sum + (point.parts[key] || 0), 0);
  const longest = Math.max(...rows.map(([, point]) => totalOf(point)), 1);
  // A table: the column headings carry the colours, so no separate legend.
  const head = el("div", { class: "part-row part-head", "aria-hidden": "true" },
    el("span", {}, ""), el("span", {}, ""),
    ...PARTS.map(([, name, colourName, short]) => el("span", { class: "num", title: name }, swatch(colourName), short[0].toUpperCase() + short.slice(1))));
  box.replaceChildren(head, ...rows.map(([tool, point]) => {
    const stack = el("div", { class: "stack" });
    stack.style.width = `${Math.max((totalOf(point) / longest) * 100, 2)}%`;
    for (const [key, name, colourName] of PARTS) {
      const ms = point.parts[key];
      if (!ms) continue; // Nothing measured, or zero: nothing to draw.
      const part = withTip(el("span", { tabindex: "0" }), [`${name}: ${duration(ms)}`, `${TOOL_NAMES[tool] || tool} · ${shortDayTime(point.meta.run_at)}`]);
      part.style.flex = `${ms} 1 0`;
      part.style.background = `var(--${colourName})`;
      stack.append(part);
    }
    return el("div", { class: "part-row" },
      el("span", { class: "name" }, TOOL_NAMES[tool] || tool),
      el("div", {}, stack),
      ...PARTS.map(([key, name]) => el("span", { class: "num", "data-label": name },
        point.parts[key] === null ? "–" : duration(point.parts[key]))));
  }));

  const run = latest(data.speed_runs);
  const note = document.getElementById("speed-note");
  note.replaceChildren();
  if (run) {
    const kind = failureKind(run);
    note.className = kind === "good" ? "note" : `note ${kind}`;
    if (kind !== "good") note.append(statusIcon(kind, 14));
    note.append(kind === "good"
      ? `${day(run.meta.run_at)} run: all ${run.requests} requests succeeded`
      : `${day(run.meta.run_at)} run, ${run.requests} requests: ${failureText(run)}`);
  }
}

// ---------- Service: load ----------

function drawLoad() {
  const box = document.getElementById("load-runs");
  const rows = [...data.load].reverse();
  if (!rows.length) {
    box.replaceChildren(empty("No load test results yet."));
    return;
  }
  const scale = Math.max(1, ...rows.map((row) => (row.total.p95 || 0) * 1.1));
  const width = (ms) => `${Math.min(((ms || 0) / scale) * 100, 100)}%`;
  const head = el("div", { class: "load-head" },
    el("span", {}, "Run"), el("span", {}, "Time per request"), el("span", {}, "Requests per second"));
  box.replaceChildren(head, ...rows.map((row) => {
    const bars = el("div", { class: "load-bars" });
    const p50 = withTip(el("span", { class: "p50", tabindex: "0" }), [`Median (p50): ${duration(row.total.p50)}`]);
    const p95 = withTip(el("span", { class: "p95", tabindex: "0" }), [`1 in 20 (p95): ${duration(row.total.p95)}`]);
    p50.style.width = width(row.total.p50);
    p95.style.width = width(row.total.p95);
    bars.append(p95, p50);
    const result = row.passed ? "Passed" : row.stopped_early ? "Stopped early" : "Failed";
    return el("div", { class: "load-row" },
      el("div", {},
        el("div", { class: "when" }, `${shortDayTime(row.meta.run_at)} · ${row.test}`),
        el("div", { class: `result ${row.passed ? "good" : "bad"}` }, statusIcon(row.passed, 13), `${result} · ${version(row.meta)} · ${row.meta.environment}`)),
      bars,
      el("div", { class: "rate" },
        el("b", {}, `${row.requests_per_second} req/s`),
        el("span", {}, row.busy ? `${failureText(row)} · ${row.busy} turned away as busy` : failureText(row))));
  }));
}

// ---------- Agent ----------

// Writes each bar's value above it: values are read without hovering.
const valueLabels = {
  id: "valueLabels",
  afterDatasetsDraw(chart) {
    const { ctx } = chart;
    ctx.save();
    ctx.fillStyle = colour("ink");
    ctx.font = `600 12px ${getComputedStyle(document.body).fontFamily}`;
    ctx.textAlign = "center";
    chart.data.datasets.forEach((dataset, i) => {
      chart.getDatasetMeta(i).data.forEach((bar, j) => {
        const value = dataset.data[j];
        if (value !== null && value !== undefined) ctx.fillText(percent(value), bar.x, bar.y - 6);
      });
    });
    ctx.restore();
  },
};

function drawAgent() {
  const frame = document.getElementById("agent-frame");
  const rows = data.agent;
  if (!rows.length) {
    frame.replaceChildren(empty("No agent results yet."));
  } else {
    const canvas = el("canvas", { role: "img", "aria-label": "Pass rate with and without our tools, per official run" });
    frame.replaceChildren(canvas);
    const metas = rows.map((row) => row.meta);
    const bar = (name, values, colourName) => ({
      label: name,
      data: values,
      backgroundColor: colour(colourName),
      borderRadius: { topLeft: 4, topRight: 4 },
      borderSkipped: "start",
      maxBarThickness: 24,
      categoryPercentage: 0.5,
      barPercentage: 0.9,
    });
    charts.push(new Chart(canvas, {
      type: "bar",
      data: {
        labels: metas.map((meta) => `${day(meta.run_at)} · ${version(meta)}`),
        datasets: [
          bar("With our tools", rows.map((row) => row.with_tools_rate), "accent"),
          bar("Without tools", rows.map((row) => row.without_tools_rate), "deemph"),
        ],
      },
      options: {
        animation: false,
        layout: { padding: { top: 20 } },
        scales: {
          x: { grid: { display: false }, ticks: { maxRotation: 0, font: { size: 11 } } },
          y: { min: 0, max: 1, border: { display: false }, grid: { color: colour("grid") }, ticks: { callback: (v) => percent(v), stepSize: 0.25 } },
        },
        plugins: {
          legend: { display: false },
          tooltip: {
            ...tooltipStyle(),
            callbacks: {
              title: (items) => shortDayTime(metas[items[0].dataIndex].run_at),
              label: (item) => ` ${item.dataset.label}: ${percent(item.raw)}`,
              footer: (items) => {
                const row = rows[items[0].dataIndex];
                return [`${row.questions} questions × ${row.repeats} · ${row.model}`, version(row.meta)];
              },
            },
          },
        },
      },
      plugins: [valueLabels],
    }));
    if (rows.length < 2) frame.after(el("p", { class: "sub-note agent-note" }, "One run so far: a trend shows once there are more."));
  }

  const box = document.getElementById("agent-types");
  const run = latest(rows);
  if (!run || !run.by_type.length) {
    box.replaceChildren(empty("No question types yet."));
    return;
  }
  document.getElementById("types-title").textContent = `By question type, ${day(run.meta.run_at)} run`;
  const gain = (type) => (type.with_tools ?? 0) - (type.without_tools ?? 0);
  const types = [...run.by_type].sort((a, b) => gain(b) - gain(a) || a.question_type.localeCompare(b.question_type));
  const head = el("div", { class: "type-row type-head", "aria-hidden": "true" },
    el("span", {}, "Biggest gain first"), el("span", {}, ""),
    el("span", { class: "num" }, swatch("accent"), "With tools"),
    el("span", { class: "num" }, swatch("deemph"), "Without"));
  box.replaceChildren(head, ...types.map((type) => {
    const bars = el("div", { class: "type-bars" });
    for (const [rate, colourName, name] of [[type.with_tools, "accent", "With our tools"], [type.without_tools, "deemph", "Without tools"]]) {
      const line = withTip(el("span", { tabindex: "0" }), [`${name}: ${percent(rate)}`, prettyType(type.question_type)]);
      line.style.width = `${Math.max((rate || 0) * 100, 0.5)}%`;
      line.style.background = `var(--${colourName})`;
      bars.append(line);
    }
    const example = TYPE_EXAMPLES[type.question_type];
    const name = el("span", { class: "name", tabindex: example ? "0" : null }, prettyType(type.question_type));
    return el("div", { class: "type-row" },
      example ? withTip(name, [`e.g. ${example}`]) : name,
      bars,
      el("span", { class: "num strong" }, percent(type.with_tools)),
      el("span", { class: "num" }, percent(type.without_tools)));
  }));
}

// Requests that did not succeed: failed, or not completed (and why).
//
// Runs saved before failures carried a cause (no `failed_no_reply` count)
// sorted them by message only, counting a call that got no reply as failed in
// our server; their failures are shown as "cause not recorded", never as ours.
const causesRecorded = (row) => row.failed_no_reply !== null && row.failed_no_reply !== undefined;
const unsuccessful = (row) => row.failed_ours + row.failed_ebi_search + (row.failed_no_reply || 0);

// good (all succeeded), bad (our server answered wrongly), warn (not completed,
// with a recorded reason) or neutral (did not succeed, cause not recorded).
function failureKind(row) {
  if (!unsuccessful(row)) return "good";
  if (!causesRecorded(row)) return "neutral";
  return row.failed_ours ? "bad" : "warn";
}

function failureText(row) {
  if (!causesRecorded(row)) {
    const total = unsuccessful(row);
    return total ? `${total} did not succeed; cause not recorded` : "none failed";
  }
  const parts = [`${row.failed_ours} failed`];
  if (row.failed_ebi_search) parts.push(`${row.failed_ebi_search} not completed: EBI Search unavailable`);
  if (row.failed_no_reply) parts.push(`${row.failed_no_reply} not completed: no reply`);
  return parts.join(" · ");
}

// ---------- Tables: every value, readable without hovering ----------

const chip = (text, good) => el("span", { class: `chip ${good ? "good" : "bad"}` }, text);
const counts = (c) => `${c.passed} passed, ${c.failed} failed, ${c.not_attempted} did not know` +
  (c.not_counted ? `, ${c.not_counted} not counted` : "") + (c.errors ? `, ${c.errors} errors` : "");

function drawTables() {
  fillTable("conformance-table", data.conformance, [
    ["Run", (row) => dayTime(row.meta.run_at)],
    ["Version", (row) => version(row.meta)],
    ["Environment", (row) => row.meta.environment],
    ["Result", (row) => el("span", { class: `chip ${STATUS[row.status].kind}` }, STATUS[row.status].label)],
    ["MCP standard", (row) => `${conformanceScores(row).standard} passed (${row.scenarios_expected_to_fail} features not offered, not counted)`],
    ["Our tools", (row) => `${conformanceScores(row).tools} passed`],
    ["Failed", (row) => row.problems.join("; ") || "–", "wrap"],
    ["Not completed (why)", (row) => row.not_counted.join("; ") || "–", "wrap"],
    ["Source", (row) => row.meta.source, "source"],
  ]);

  const tools = toolNames();
  const point = (tool, call, run) => ((data.speed[tool] || {})[call] || []).find((p) => p.meta.source === run.meta.source);
  fillTable("speed-table", data.speed_runs, [
    ["Run", (row) => dayTime(row.meta.run_at)],
    ["Version", (row) => version(row.meta)],
    ...tools.map((tool) => [`${TOOL_NAMES[tool] || tool} p50 / p95 (new · same again)`, (row) => {
      const first = point(tool, "first", row);
      const repeat = point(tool, "repeat", row);
      return `${first ? `${duration(first.p50)} / ${duration(first.p95)}` : "–"} · ${repeat ? `${duration(repeat.p50)} / ${duration(repeat.p95)}` : "–"}`;
    }]),
    ["Requests", (row) => row.requests],
    ["Did not succeed", (row) => failureText(row), "wrap"],
    ["Source", (row) => row.meta.source, "source"],
  ]);

  fillTable("load-table", data.load, [
    ["Run", (row) => dayTime(row.meta.run_at)],
    ["Test", (row) => row.test],
    ["Version", (row) => version(row.meta)],
    ["Environment", (row) => row.meta.environment],
    ["Result", (row) => chip(row.passed ? "Passed" : row.stopped_early ? "Stopped early" : "Failed", row.passed)],
    ["Requests a second", (row) => row.requests_per_second],
    ["Answers (not started)", (row) => `${row.answers} (${row.answers_not_started})`],
    ["Did not succeed", (row) => failureText(row), "wrap"],
    ["Busy", (row) => (row.busy === null ? "not counted" : row.busy)],
    ["Total p50 / p95", (row) => `${duration(row.total.p50)} / ${duration(row.total.p95)}`],
    ["Queue p50 / p95", (row) => (row.queue ? `${duration(row.queue.p50)} / ${duration(row.queue.p95)}` : "not measured")],
    ["Source", (row) => row.meta.source, "source"],
  ]);

  fillTable("agent-table", data.agent, [
    ["Run", (row) => dayTime(row.meta.run_at)],
    ["Version", (row) => version(row.meta)],
    ["Questions × repeats", (row) => `${row.questions} × ${row.repeats}`],
    ["With tools", (row) => `${percent(row.with_tools_rate)} (${counts(row.with_tools)})`, "wrap"],
    ["Without tools", (row) => `${percent(row.without_tools_rate)} (${counts(row.without_tools)})`, "wrap"],
    ["AI / judge", (row) => `${row.model} / ${row.judge || "–"}`],
    ["Source", (row) => row.meta.source, "source"],
  ]);
}

// ---------- Drawing: everything that uses theme colours is redrawn on a theme change ----------

function drawCharts() {
  while (charts.length) charts.pop().destroy();
  Chart.defaults.color = colour("muted");
  Chart.defaults.borderColor = colour("grid");
  Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;
  // Charts fill their frame (whose height is set in dashboard.css).
  Chart.defaults.maintainAspectRatio = false;
  drawSpeed();
  drawAgent();
}

drawTiles();
drawConformance();
drawParts();
drawLoad();
drawTables();
drawCharts();
