// Service-level load test: how many people the server can serve at once.
//
// Each iteration is one AI answer, made of the tool calls an AI makes for a
// question (measured in our agent benchmark runs: 2.5 calls per answer on
// average; global search first, then a search in the domains it found, then
// sometimes the entries found and their cross-references). Each answer picks
// one of about 1,500 searches (searches.txt): our own list of genes, proteins,
// organisms, diseases, drugs, tools, topics and IDs, in about the mix real
// people search for on the EBI Search website (seen in its logs; no real
// person's searches are copied). With so many, the server's cache rarely
// helps: the worst case.
//
// How many answers a second, from the EBI Search website's logs (Kibana,
// 12-19 Nov 2026). Real people searched at most 1,169 times in an hour (0.33 a
// second; only the website's first request per search, without EBI's own
// machines, automated lookups, data centres and search-engine crawlers). The
// website as a whole sent EBI Search 13 requests a second in its busiest hour.
// The tests use that larger number, about 40 times real human traffic, to test
// the server well past today's use, ready for SearchBot to grow:
//
//   smoke   1 answer a second for 30 seconds, to check the test itself works
//   real    20 answers a minute (0.33 a second, real people's busiest hour) for 15 minutes
//   load    13 answers a second (40x real people's busiest hour) for 15 minutes
//   stress  1x, 2x, 3x, 4x, 5x that, 3 minutes each, to find the limit
//   spike   from nearly nothing to 13 answers a second in 10 seconds
//   soak    4 answers a second (the website's average) for 1 hour
//
// It runs on dev, and refuses prod unless ALLOW_PROD=1 is given on purpose:
// real people use prod, and a run there slows them down too. Prod runs 2 copies
// of the server and dev 1, so only prod shows prod's true numbers; run it there
// only while hardly anyone uses it. Every server calls the real EBI Search, at most
// MAX_CONCURRENT_REQUESTS (10) requests at once per pod; that alone did not keep
// the load small: in the 19-20 Nov 2026 runs, EBI Search slowed down for its
// other users while the test ran (see README, "Load test"). So each pod also
// sends at most MAX_CONCURRENT_GLOBAL_SEARCHES (3) global searches at once, and
// turns away requests that would wait too long with a quick "busy" answer
// (counted as busy, not as failed). Check Kibana while it runs. It stops by
// itself once STOP_AFTER_FAILURES requests have failed, and Ctrl+C stops it at
// once.
//
// From the project folder (k6 must be installed, e.g. `brew install k6`):
//
//     mkdir -p benchmarks/levels/service/results/local
//     k6 run -e TEST=load benchmarks/levels/service/load.js            # practice run, on dev
//     k6 run -e TEST=stress -e KEEP=1 benchmarks/levels/service/load.js # a run to commit
//     k6 run -e TEST=load -e URL=https://wwwint.ebi.ac.uk/ebisearch/mcp benchmarks/levels/service/load.js
//
// While it runs, record the pod's CPU and memory in a second terminal:
//
//     while true; do kubectl --context docbot-dev -n ebisearch-mcp-dev top pod --no-headers; sleep 15; done
//
// Practice runs are saved in benchmarks/levels/service/results/local/ (not
// committed); kept runs in benchmarks/levels/service/results/.

import { SharedArray } from "k6/data";
import exec from "k6/execution";
import http from "k6/http";
import { Counter, Rate, Trend } from "k6/metrics";

import { CONDITIONS, callTool, PARTS, roundAll, serviceImpact, UNAVAILABLE } from "./mcp.js";

const URL = __ENV.URL || "https://wwwdev.ebi.ac.uk/ebisearch/mcp";
if (URL.startsWith("https://www.ebi.ac.uk") && __ENV.ALLOW_PROD !== "1") {
  throw new Error("This is prod, where real people are: add -e ALLOW_PROD=1 only if you mean it.");
}
const TEST = __ENV.TEST || "load";

// AI answers a second: the website's requests in its busiest hour, and on average.
const BUSIEST = 13;
const AVERAGE = 4;
// Real people's searches in the busiest hour: 1,169 an hour, about 20 a minute.
const REAL_PER_MINUTE = 20;

// One search per line; loaded once and shared by all virtual users.
const SEARCHES = new SharedArray("searches", () =>
  open("./searches.txt").split("\n").map((line) => line.trim()).filter(Boolean),
);

// Steps of the stress test, in answers a second.
const STRESS_STEPS = [1, 2, 3, 4, 5].map((times) => BUSIEST * times);

// The load at each moment of each test: k6 starts new answers at this rate,
// whether or not earlier ones have finished, as real users do.
const TESTS = {
  smoke: [{ target: 1, duration: "30s" }],
  // Per minute, not per second (see TIME_UNIT): k6 needs whole numbers.
  real: [
    { target: REAL_PER_MINUTE, duration: "2m" },
    { target: REAL_PER_MINUTE, duration: "15m" },
  ],
  load: [
    { target: BUSIEST, duration: "2m" },
    { target: BUSIEST, duration: "15m" },
  ],
  stress: STRESS_STEPS.flatMap((rate) => [
    { target: rate, duration: "30s" },
    { target: rate, duration: "2m30s" },
  ]),
  spike: [
    { target: 1, duration: "1m" },
    { target: BUSIEST, duration: "10s" },
    { target: BUSIEST, duration: "3m" },
    { target: 1, duration: "10s" },
    { target: 1, duration: "2m" },
  ],
  soak: [
    { target: AVERAGE, duration: "2m" },
    { target: AVERAGE, duration: "60m" },
  ],
};
// The tests' rates are answers a second, except real's: answers a minute.
const TIME_UNIT = TEST === "real" ? "1m" : "1s";
if (!TESTS[TEST]) throw new Error(`TEST must be one of: ${Object.keys(TESTS).join(", ")}`);

// The targets, set before running: fewer than 1 request in 100 fails because
// of us, our server's own work takes under 100 ms for 95 requests in 100, and
// fewer than 1 global search in 10 is answered without hit counts (for either
// reason: our server busy, or EBI Search too slow). Without the last one, the
// 30 Nov 2026 real-level run on prod "passed" with 251 of 319 global searches
// answered without counts.
const TARGETS = {
  failed_ours: ["rate<0.01"],
  our_server: ["p(95)<100"],
  global_search_no_counts: ["rate<0.1"],
};

// The whole test stops within seconds once this many requests have failed,
// whatever failed ("busy" answers do not count: they are the server protecting
// EBI Search): a healthy run has close to none, so something is broken, and
// more load would only add to it. On 19 Nov 2026, during a load test, requests
// to EBI Search got HTML error pages that did not come from EBI Search itself
// (their source was not confirmed), and the test kept sending for minutes.
const STOP_AFTER_FAILURES = 100;
const failedRequests = new Counter("failed_requests");

const TOOLS = ["get_matching_domains", "get_matching_entries", "get_entries_by_id", "get_cross_references"];
const times = {};
for (const tool of TOOLS) {
  for (const part of PARTS) times[`${tool}_${part}`] = new Trend(`${tool}_${part}`, true);
}
// All tools together, for the targets and for each step of the stress test.
const all = Object.fromEntries(PARTS.map((part) => [part, new Trend(part, true)]));
const failedEbiSearch = new Rate("failed_ebi_search");
const failedOurs = new Rate("failed_ours");
// Ended without a reply from our server (see mcp.js).
const failedNoReply = new Rate("failed_no_reply");
// Turned away at once by our server because too many were waiting.
const busy = new Rate("busy");
// Refused by a rate limit (see mcp.js): not a failure of our tools.
const rateLimited = new Rate("rate_limited");
// Global searches answered without hit counts: the server lists every domain
// instead (a success to the AI, so not counted above). Either it was busy
// (the search waited MAX_QUEUE_WAIT_SECONDS for its turn and was not sent) or
// EBI Search could not count. Out of all global searches.
const noCountsBusy = new Rate("no_counts_busy");
const noCountsEbiSearch = new Rate("no_counts_ebi_search");
// Either reason together, for the target.
const noCountsAny = new Rate("global_search_no_counts");
// How the server says it was busy (see client.py, _BUSY_MESSAGE).
const BUSY_TEXT = "Too many requests are waiting for EBI Search";

// For the stress test, every number is also kept per step (tag "step"); k6
// only reports a tagged number when it has a target, so these always pass.
const stepThresholds = Object.fromEntries(
  TEST === "stress"
    ? STRESS_STEPS.flatMap((rate) => [
        [`total{step:${rate}}`, ["p(95)>=0"]],
        [`queue{step:${rate}}`, ["p(95)>=0"]],
        [`our_server{step:${rate}}`, ["p(95)>=0"]],
        [`ebi_search{step:${rate}}`, ["p(95)>=0"]],
        [`failed_ours{step:${rate}}`, ["rate>=0"]],
        [`failed_ebi_search{step:${rate}}`, ["rate>=0"]],
        [`failed_no_reply{step:${rate}}`, ["rate>=0"]],
        [`busy{step:${rate}}`, ["rate>=0"]],
        [`no_counts_busy{step:${rate}}`, ["rate>=0"]],
        [`no_counts_ebi_search{step:${rate}}`, ["rate>=0"]],
      ])
    : [],
);

export const options = {
  scenarios: {
    [TEST]: {
      executor: "ramping-arrival-rate",
      startRate: 0,
      timeUnit: TIME_UNIT,
      stages: TESTS[TEST],
      // Answers in progress at once; global search can take seconds.
      preAllocatedVUs: 100,
      maxVUs: 1500,
    },
  },
  thresholds: {
    ...TARGETS,
    // The stress test stops once things are clearly broken: 1 request in 20 fails.
    failed_ours: [
      ...TARGETS.failed_ours,
      ...(TEST === "stress" ? [{ threshold: "rate<0.05", abortOnFail: true, delayAbortEval: "30s" }] : []),
    ],
    failed_requests: [{ threshold: `count<${STOP_AFTER_FAILURES}`, abortOnFail: true }],
    ...stepThresholds,
  },
  summaryTrendStats: ["p(50)", "p(95)", "p(99)", "avg", "min", "max", "count"],
};

export function setup() {
  const health = http.get(`${URL}/health`);
  return { serverVersion: health.status === 200 ? health.json("version") : null };
}

// The stress step running now, from the time since the start.
function currentStep() {
  const seconds = (Date.now() - exec.scenario.startTime) / 1000;
  return STRESS_STEPS[Math.min(Math.floor(seconds / 180), STRESS_STEPS.length - 1)];
}

// Calls one tool and records its time, split into parts. Returns its answer.
function record(tool, args) {
  const tags = TEST === "stress" ? { step: String(currentStep()) } : {};
  const { times: parts, failed, answer } = callTool(URL, `ebi_ebisearch_${tool}`, args);
  for (const [part, ms] of Object.entries(parts)) {
    if (ms === null) continue;
    times[`${tool}_${part}`].add(ms);
    all[part].add(ms, tags);
  }
  failedEbiSearch.add(failed === "ebi_search", tags);
  failedOurs.add(failed === "ours", tags);
  failedNoReply.add(failed === "no_reply", tags);
  busy.add(failed === "busy", tags);
  rateLimited.add(failed === "rate_limited", tags);
  if (failed && failed !== "busy" && failed !== "rate_limited") failedRequests.add(1);
  return answer;
}

// One AI answer: search everywhere, then in the domains with results, then
// sometimes read entries found and follow their cross-references.
export default function () {
  const query = SEARCHES[Math.floor(Math.random() * SEARCHES.length)];
  const found = record("get_matching_domains", { query });
  if (found) {
    const tags = TEST === "stress" ? { step: String(currentStep()) } : {};
    const noCounts = found.counts_available === false;
    const wasBusy = noCounts && (found.notes || []).some((note) => note.includes(BUSY_TEXT));
    noCountsBusy.add(wasBusy, tags);
    noCountsEbiSearch.add(noCounts && !wasBusy, tags);
    noCountsAny.add(noCounts, tags);
  }
  const domains = found
    ? found.domains.filter((domain) => domain.hit_count > 0).slice(0, 3).map((domain) => domain.id)
    : [];
  if (!domains.length) return;
  const searched = record("get_matching_entries", { query, domains, entries_per_domain: 5 });
  const hits = searched
    ? searched.results.find((result) => result.entries && result.entries.length)
    : null;
  if (!hits || Math.random() >= 0.6) return;
  const ids = hits.entries.slice(0, 3).map((entry) => entry.id);
  record("get_entries_by_id", { domain: hits.domain, ids });
  if (Math.random() >= 0.4) return;
  record("get_cross_references", { domain: hits.domain, ids: ids.slice(0, 1) });
}

export function handleSummary(data) {
  const runAt = new Date().toISOString().slice(0, 16) + "Z";
  const metric = (name) => (data.metrics[name] ? roundAll(data.metrics[name].values) : {});
  const result = {
    tool: "k6",
    level: "service",
    test: TEST,
    run_at: runAt,
    server_url: URL,
    server_version: data.setup_data ? data.setup_data.serverVersion : null,
    settings: { stages: TESTS[TEST], time_unit: TIME_UNIT, searches: SEARCHES.length, targets: TARGETS },
    stopped_on_failures: count(data, "failed_requests", "count") >= STOP_AFTER_FAILURES,
    passed: count(data, "failed_requests", "count") < STOP_AFTER_FAILURES && Object.keys(TARGETS).every((name) =>
      Object.values((data.metrics[name] || {}).thresholds || {}).every((t) => t.ok),
    ),
    answers: count(data, "iterations", "count"),
    requests: count(data, "failed_ours", "passes") + count(data, "failed_ours", "fails"),
    requests_per_second: Math.round((data.metrics.http_reqs ? data.metrics.http_reqs.values.rate : 0) * 10) / 10,
    // Answers k6 could not start on time because too many were in progress.
    answers_not_started: count(data, "dropped_iterations", "count"),
    failed_ebi_search: count(data, "failed_ebi_search", "passes"),
    failed_ours: count(data, "failed_ours", "passes"),
    failed_no_reply: count(data, "failed_no_reply", "passes"),
    busy: count(data, "busy", "passes"),
    rate_limited: count(data, "rate_limited", "passes"),
    // WG guidelines §3.5: service impact, run conditions, and what is not measured.
    service_impact: serviceImpact(data),
    conditions: { ...CONDITIONS, cache: "not controlled: searches repeat at random, so some are answered from the server's memory" },
    unavailable: UNAVAILABLE,
    // Global searches answered with every domain but no hit counts (see above).
    global_search_no_counts: {
      busy: count(data, "no_counts_busy", "passes"),
      ebi_search: count(data, "no_counts_ebi_search", "passes"),
      out_of: count(data, "no_counts_busy", "passes") + count(data, "no_counts_busy", "fails"),
    },
    // Milliseconds per request: p50 is the typical time, p95 what 1 request
    // in 20 exceeds, p99 what 1 in 100 exceeds.
    times_ms: {
      all: Object.fromEntries(PARTS.map((part) => [part, metric(part)])),
      ...Object.fromEntries(
        TOOLS.map((tool) => [tool, Object.fromEntries(PARTS.map((part) => [part, metric(`${tool}_${part}`)]))]),
      ),
    },
    steps:
      TEST === "stress"
        ? STRESS_STEPS.map((rate) => ({
            answers_per_second: rate,
            total_ms: metric(`total{step:${rate}}`),
            queue_ms: metric(`queue{step:${rate}}`),
            our_server_ms: metric(`our_server{step:${rate}}`),
            ebi_search_ms: metric(`ebi_search{step:${rate}}`),
            failed_ours: rate4(data, `failed_ours{step:${rate}}`),
            failed_ebi_search: rate4(data, `failed_ebi_search{step:${rate}}`),
            failed_no_reply: rate4(data, `failed_no_reply{step:${rate}}`),
            busy: rate4(data, `busy{step:${rate}}`),
            no_counts_busy: rate4(data, `no_counts_busy{step:${rate}}`),
            no_counts_ebi_search: rate4(data, `no_counts_ebi_search{step:${rate}}`),
          }))
        : undefined,
  };
  const folder = __ENV.KEEP ? "benchmarks/levels/service/results" : "benchmarks/levels/service/results/local";
  const path = `${folder}/${runAt.replace(/:/g, "-")}_${TEST}.json`;
  return { stdout: report(result) + `Saved to ${path}\n`, [path]: JSON.stringify(result, null, 2) + "\n" };
}

function count(data, metric, field) {
  return data.metrics[metric] ? data.metrics[metric].values[field] : 0;
}

function rate4(data, metric) {
  return data.metrics[metric] ? Math.round(data.metrics[metric].values.rate * 10000) / 10000 : null;
}

function cell(values) {
  return (values.p50 === undefined ? "-" : `${values.p50} / ${values.p95}`).padEnd(14);
}

function report(result) {
  const lines = [
    `\n${result.test} test of ${result.server_url} (version ${result.server_version}): ` +
      `${result.passed ? "PASSED" : "FAILED"} the targets`,
    ...(result.stopped_on_failures ? [`  STOPPED EARLY: ${STOP_AFTER_FAILURES} requests failed`] : []),
    `  ${result.answers} answers, ${result.requests} requests (${result.requests_per_second} a second), ` +
      `${result.answers_not_started} answers not started in time`,
    `  failed: ${result.failed_ebi_search} because of EBI Search, ${result.failed_ours} because of us, ` +
      `${result.failed_no_reply} no reply; ${result.busy} turned away as busy; ` +
      `${result.rate_limited} refused by a rate limit`,
    `  reached EBI Search: ${result.service_impact.requests_reaching_ebi_search} requests`,
    `  global searches without counts: ${result.global_search_no_counts.busy} because our server was busy, ` +
      `${result.global_search_no_counts.ebi_search} because EBI Search could not count ` +
      `(out of ${result.global_search_no_counts.out_of})`,
    `  times in ms (p50 / p95):`,
    `  ${"".padEnd(22)} ${PARTS.map((part) => part.padEnd(14)).join("")}`,
  ];
  for (const [name, parts] of Object.entries(result.times_ms)) {
    lines.push(`  ${name.padEnd(22)} ${PARTS.map((part) => cell(parts[part])).join("")}`);
  }
  if (result.steps) {
    lines.push(`  by step (answers a second): total, queue, our server, EBI Search (p50 / p95); failed`);
    for (const step of result.steps) {
      lines.push(
        `  ${String(step.answers_per_second).padEnd(22)} ${cell(step.total_ms)}${cell(step.queue_ms)}` +
          `${cell(step.our_server_ms)}${cell(step.ebi_search_ms)}` +
          `ours ${step.failed_ours}, EBI Search ${step.failed_ebi_search}, no_reply ${step.failed_no_reply}; busy ${step.busy}; ` +
          `global without counts: busy ${step.no_counts_busy}, EBI Search ${step.no_counts_ebi_search}`,
      );
    }
  }
  return lines.join("\n") + "\n";
}
