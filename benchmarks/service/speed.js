// Service-level speed test: how long each tool takes to answer.
//
// Calls each tool through the MCP endpoint, one request at a time with a pause
// in between, so the extra traffic is about one person's worth: every
// environment calls the same EBI Search, so it must never be strained. Each
// search is asked twice in a row, to see what the server's cache saves.
//
// Every answer says how long the server took and how much of that it waited
// for EBI Search (`source.timing`), so each request's time is split into
// EBI Search's part, our server's part and the network's part (the rest).
// A slow EBI Search then never shows up as a slow server.
//
// From the project folder (k6 must be installed, e.g. `brew install k6`); k6
// does not create folders, so make the results folder first:
//
//     mkdir -p benchmarks/service/results/local
//     k6 run benchmarks/service/speed.js                 # practice run, on prod
//     k6 run -e KEEP=1 benchmarks/service/speed.js       # a run to commit
//     k6 run -e URL=https://wwwdev.ebi.ac.uk/ebisearch/mcp benchmarks/service/speed.js
//
// Practice runs are saved in benchmarks/service/results/local/ (not
// committed); kept runs in benchmarks/service/results/.

import { sleep } from "k6";
import http from "k6/http";
import { Rate, Trend } from "k6/metrics";

const URL = __ENV.URL || "https://www.ebi.ac.uk/ebisearch/mcp";
// Seconds between requests, so EBI Search sees about one person's traffic.
const PAUSE = 1;

// Real searches, most from the EBI Search website's logs (see questions.json).
const TERMS = [
  "TP53", "BRCA1", "insulin", "HBB", "KDR", "MKI67", "APOE", "ZAP70",
  "SOCS3", "keratin", "Clustal Omega", "amprenavir", "trametinib",
  "chymosin", "hemoglobin", "ligplot", "Zbed4", "Sulston", "LRWD1", "VAV_HUMAN",
];
const ENTRIES = [
  ["uniprot", "P04637"], ["uniprot", "P38398"], ["uniprot", "P01308"],
  ["uniprot", "P68871"], ["uniprot", "P42212"], ["pdbe", "1ema"],
  ["pdbe", "4hhb"], ["pdbe", "1tup"], ["pdbe", "6vxx"], ["pdbe", "4cyb"],
  ["ensembl_gene", "ENSG00000141510"], ["go", "GO:0006915"],
  ["chebi", "CHEBI:17234"], ["hgnc", "HGNC:1100"], ["omim", "191170"],
  ["chembl-molecule", "CHEMBL25"], ["chembl-molecule", "CHEMBL941"],
  ["europepmc", "PPR1361282"], ["biotools", "clustalo"], ["emblstandard", "AM181757"],
];
const LINKS = [
  "P04637", "P38398", "P01308", "P68871", "P42212", "P35968", "P46013",
  "P02649", "P43403", "O14543", "P48048", "P49279", "P22897", "P41002",
  "P69905", "P15498", "Q16637", "P00519", "P02042", "P69891",
];

const TOOLS = ["global_search", "multi_search", "get_entries", "get_cross_references"];
// "first": not asked recently, so not in the server's cache; "repeat": the
// same request straight after.
const CALLS = TOOLS.flatMap((tool) => [`${tool}_first`, `${tool}_repeat`]);
// Each request's time, and its parts: EBI Search's, our server's, the network's.
const PARTS = ["total", "ebi_search", "our_server", "network"];
const times = {};
for (const call of CALLS) {
  for (const part of PARTS) times[`${call}_${part}`] = new Trend(`${call}_${part}`, true);
}
// Failures, by whose they were: EBI Search's (our tools say so in their
// error) or ours (anything else, e.g. our server not answering).
const failedEbiSearch = new Rate("failed_ebi_search");
const failedOurs = new Rate("failed_ours");
// How our tools say that EBI Search itself failed (see client.py).
const EBI_SEARCH_FAILURES = [
  "EBI Search had a server error",
  "EBI Search did not answer in time",
  "EBI Search could not be reached",
  "EBI Search is receiving too many requests",
];

export const options = {
  // One request at a time, each search once: light on EBI Search.
  scenarios: {
    speed: { executor: "per-vu-iterations", vus: 1, iterations: TERMS.length, maxDuration: "30m" },
  },
  summaryTrendStats: ["p(50)", "p(95)", "p(99)", "avg", "min", "max", "count"],
};

export function setup() {
  const health = http.get(`${URL}/health`);
  return { serverVersion: health.status === 200 ? health.json("version") : null };
}

export default function () {
  const i = __ITER;
  const term = TERMS[i];
  const [domain, id] = ENTRIES[i];
  const calls = [
    ["global_search", { query: term }],
    ["multi_search", { query: term, domains: ["uniprot"] }],
    ["get_entries", { domain, ids: [id] }],
    ["get_cross_references", { domain: "uniprot", ids: [LINKS[i]] }],
  ];
  for (const [tool, args] of calls) {
    for (const when of ["first", "repeat"]) {
      callTool(`ebisearch_${tool}`, args, `${tool}_${when}`);
      sleep(PAUSE);
    }
  }
}

// Calls one tool and records its time, split into parts, under `call`.
function callTool(name, args, call) {
  const response = http.post(
    URL,
    JSON.stringify({
      jsonrpc: "2.0",
      id: 1,
      method: "tools/call",
      params: { name, arguments: args },
    }),
    {
      headers: {
        "Content-Type": "application/json",
        Accept: "application/json, text/event-stream",
      },
      timeout: "120s",
      tags: { tool: name },
    },
  );
  const total = response.timings.duration;
  times[`${call}_total`].add(total);
  const body = response.status === 200 ? response.json() : null;
  const result = body && body.result;
  if (!result || result.isError) {
    // A tool error (e.g. EBI Search down) is an answer too, but counts as failed.
    const text = JSON.stringify(result || body || response.status);
    const ebiSearch = EBI_SEARCH_FAILURES.some((failure) => text.includes(failure));
    failedEbiSearch.add(ebiSearch);
    failedOurs.add(!ebiSearch);
    return;
  }
  failedEbiSearch.add(false);
  failedOurs.add(false);
  const content = result.structuredContent || JSON.parse(result.content[0].text);
  // Servers before version 0.22 do not report it: then only the total is known.
  const timing = content.source.timing;
  if (!timing) return;
  times[`${call}_ebi_search`].add(timing.ebi_search_ms);
  times[`${call}_our_server`].add(timing.server_ms - timing.ebi_search_ms);
  times[`${call}_network`].add(Math.max(total - timing.server_ms, 0));
}

export function handleSummary(data) {
  const runAt = new Date().toISOString().slice(0, 16) + "Z";
  const result = {
    tool: "k6",
    level: "service",
    run_at: runAt,
    server_url: URL,
    server_version: data.setup_data ? data.setup_data.serverVersion : null,
    settings: { requests_at_once: 1, pause_seconds: PAUSE, searches_per_tool: TERMS.length },
    // Milliseconds per request, for each call and part: p50 is the typical time,
    // p95 what 1 request in 20 exceeds, p99 what 1 in 100 exceeds.
    times_ms: Object.fromEntries(
      CALLS.map((call) => [
        call,
        Object.fromEntries(
          PARTS.map((part) => {
            const metric = data.metrics[`${call}_${part}`];
            return [part, metric ? roundAll(metric.values) : {}];
          }),
        ),
      ]),
    ),
    requests: count(data, "failed_ours", "passes") + count(data, "failed_ours", "fails"),
    failed_ebi_search: count(data, "failed_ebi_search", "passes"),
    failed_ours: count(data, "failed_ours", "passes"),
  };
  const folder = __ENV.KEEP ? "benchmarks/service/results" : "benchmarks/service/results/local";
  const path = `${folder}/${runAt.replace(/:/g, "-")}_speed.json`;
  return { stdout: report(result) + `Saved to ${path}\n`, [path]: JSON.stringify(result, null, 2) + "\n" };
}

function count(data, metric, field) {
  return data.metrics[metric] ? data.metrics[metric].values[field] : 0;
}

// Per call, the typical (p50) and 1-in-20 (p95) times, in total and by part.
function report(result) {
  const lines = [
    `\nSpeed of ${result.server_url} (version ${result.server_version}), in ms (p50 / p95):`,
    `  ${"".padEnd(28)} ${PARTS.map((part) => part.padEnd(12)).join("")}`,
  ];
  for (const [call, parts] of Object.entries(result.times_ms)) {
    const cells = PARTS.map((part) => `${parts[part].p50} / ${parts[part].p95}`.padEnd(12));
    lines.push(`  ${call.padEnd(28)} ${cells.join("")}`);
  }
  lines.push(
    `  failed: ${result.failed_ebi_search} because of EBI Search, ` +
      `${result.failed_ours} because of us, of ${result.requests} requests`,
  );
  return lines.join("\n") + "\n";
}

function roundAll(values) {
  return Object.fromEntries(
    Object.entries(values).map(([key, value]) => [key.replace(/[()]/g, ""), Math.round(value)]),
  );
}
