// Service-level speed test: how long each tool takes to answer.
//
// Calls each tool through the MCP endpoint, one request at a time with a pause
// in between, to keep the extra load on EBI Search small: every environment
// calls the same EBI Search, which other people rely on. Each
// search is asked twice in a row, to see what the server's cache saves.
//
// Each request's time is split into EBI Search's part, our server's queue,
// our server's own work and the network (see mcp.js).
//
// From the project folder (k6 must be installed, e.g. `brew install k6`); k6
// does not create folders, so make the results folder first:
//
//     mkdir -p benchmarks/levels/service/results/local
//     k6 run benchmarks/levels/service/speed.js                 # on prod
//     k6 run -e URL=https://wwwdev.ebi.ac.uk/ebisearch/mcp benchmarks/levels/service/speed.js
//
// Each run is saved in benchmarks/levels/service/results/local/ (not committed).
// Results are kept only by CI, on the benchmark-results branch (see README,
// "Results kept by CI").

import { sleep } from "k6";
import http from "k6/http";
import { Rate, Trend } from "k6/metrics";

import { CONDITIONS, callTool, PARTS, roundAll, serviceImpact, UNAVAILABLE } from "./mcp.js";

const URL = __ENV.URL || "https://www.ebi.ac.uk/ebisearch/mcp";
// Seconds between requests, to keep the extra load on EBI Search small.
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

const TOOLS = ["get_matching_domains", "get_matching_entries", "get_entries_by_id", "get_cross_references"];
// "first": not asked recently, so not in the server's cache; "repeat": the
// same request straight after.
const CALLS = TOOLS.flatMap((tool) => [`${tool}_first`, `${tool}_repeat`]);
const times = {};
for (const call of CALLS) {
  for (const part of PARTS) times[`${call}_${part}`] = new Trend(`${call}_${part}`, true);
}
// Failures, by whose they were: EBI Search's (our tools say so in their
// error) or ours (anything else, e.g. our server not answering).
const failedEbiSearch = new Rate("failed_ebi_search");
const failedOurs = new Rate("failed_ours");
// Ended without a reply from our server (see mcp.js).
const failedNoReply = new Rate("failed_no_reply");
// Refused by a rate limit (see mcp.js): not a failure of our tools.
const rateLimited = new Rate("rate_limited");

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
    ["get_matching_domains", { query: term }],
    ["get_matching_entries", { query: term, domains: ["uniprot"] }],
    ["get_entries_by_id", { domain, ids: [id] }],
    ["get_cross_references", { domain: "uniprot", ids: [LINKS[i]] }],
  ];
  for (const [tool, args] of calls) {
    for (const when of ["first", "repeat"]) {
      record(`ebi_ebisearch_${tool}`, args, `${tool}_${when}`);
      sleep(PAUSE);
    }
  }
}

// Calls one tool and records its time, split into parts, under `call`.
function record(name, args, call) {
  const { times: parts, failed } = callTool(URL, name, args);
  for (const [part, ms] of Object.entries(parts)) {
    if (ms !== null) times[`${call}_${part}`].add(ms);
  }
  failedEbiSearch.add(failed === "ebi_search");
  failedOurs.add(failed === "ours");
  failedNoReply.add(failed === "no_reply");
  rateLimited.add(failed === "rate_limited");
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
    failed_no_reply: count(data, "failed_no_reply", "passes"),
    rate_limited: count(data, "rate_limited", "passes"),
    // WG guidelines §3.5: service impact, run conditions, and what is not measured.
    service_impact: serviceImpact(data),
    conditions: { ...CONDITIONS, cache: "each request is made twice in a row: first, then repeat" },
    unavailable: UNAVAILABLE,
  };
  const folder = "benchmarks/levels/service/results/local";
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
    const cells = PARTS.map((part) =>
      (parts[part].p50 === undefined ? "-" : `${parts[part].p50} / ${parts[part].p95}`).padEnd(12),
    );
    lines.push(`  ${call.padEnd(28)} ${cells.join("")}`);
  }
  lines.push(
    `  failed: ${result.failed_ebi_search} because of EBI Search, ` +
      `${result.failed_ours} because of us, ${result.failed_no_reply} no reply, ` +
      `${result.rate_limited} refused by a rate limit, of ${result.requests} requests`,
    `  reached EBI Search: ${result.service_impact.requests_reaching_ebi_search} requests ` +
      `(the rest answered from the server's memory)`,
  );
  return lines.join("\n") + "\n";
}
