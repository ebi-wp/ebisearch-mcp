// Shared by the speed and load tests: calling a tool through the MCP endpoint,
// and splitting each request's time into its parts.
//
// Every answer says how long the server took, how much of that it waited for
// EBI Search and how much it waited in its own queue for a turn to ask EBI
// Search (`source.timing`). The rest of the server's time is its own work, and
// the rest of the request's time is the network. A slow EBI Search then never
// shows up as a slow server, and a busy server never as a slow EBI Search.

import http from "k6/http";
import { Counter } from "k6/metrics";

// Each request's time, and its parts.
export const PARTS = ["total", "ebi_search", "queue", "our_server", "network"];

// Whose fault a failure was. Our server tags every tool error with its cause
// (`_meta["ebisearch-mcp/cause"]`, see tools/errors.py), so this is read, not
// guessed. A request that ended without a reply from our server is "no_reply":
// recorded as such, with no cause guessed, and never counted as our tool failing.
// A request our server turned away because too many were waiting for EBI Search
// is "busy": the server protecting EBI Search, not a failure.
const CAUSE_KEY = "ebisearch-mcp/cause";
const CODE_KEY = "ebisearch-mcp/code";
// A call refused by a rate limit: our server's own (the caller made too many
// calls; our test machines should be exempt, see docs/rate-limits.md) or EBI
// Search's. Counted separately, never as our tool failing.
const RATE_LIMIT_CODES = ["rate_limited", "ebi_search_rate_limited"];

// Service impact (WG guidelines §3.5), counted for every test using callTool:
// requests that reached EBI Search (not answered from the server's memory), and
// calls refused by a rate limit.
const reachedEbiSearch = new Counter("reached_ebi_search");
const rateLimitEvents = new Counter("rate_limit_events");

// How every service test calls the server, recorded with its results (WG
// guidelines §3.5: record run conditions; say which measures are unavailable).
export const CONDITIONS = {
  mcp_protocol_version:
    "not sent: each call is a plain JSON-RPC request with no protocol version, which the server accepts",
  client_timeout_seconds: 120,
  retries: 0,
};
export const UNAVAILABLE = {
  server_cpu_memory: "not measured: the server has no resource monitoring yet",
  data_release: "not recorded here: each answer gives it, in `release`",
};

// What the service tests record about the server's impact (see the counters above).
export function serviceImpact(data) {
  const total = (name) => (data.metrics[name] ? data.metrics[name].values.count : 0);
  return {
    requests_reaching_ebi_search: total("reached_ebi_search"),
    rate_limit_events: total("rate_limit_events"),
  };
}
// No reply from our server: the connection failed (status 0), or a gateway or
// proxy in between answered instead (HTTP's 502, 503 and 504). Our own server
// answers 200, with any tool error inside; 500 if it crashes, counted as ours.
const NO_REPLY_STATUSES = [0, 502, 503, 504];
// Servers released before the cause tag are recognised by their messages.
const EBI_SEARCH_FAILURES = [
  "EBI Search had a server error",
  "EBI Search did not answer in time",
  "EBI Search could not be reached",
  "EBI Search is receiving too many requests",
];

// Calls one tool, exactly as an AI app does. Returns the request's time in
// parts (null where unknown), who failed if it failed ("ebi_search", "no_reply",
// "busy", "rate_limited" or "ours"; null if it did not), and the tool's answer.
export function callTool(url, name, args) {
  const response = http.post(
    url,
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
  if (NO_REPLY_STATUSES.includes(response.status)) {
    return { times: { total }, failed: "no_reply", answer: null };
  }
  let body = null;
  try {
    body = response.status === 200 ? response.json() : null;
  } catch {
    body = null;
  }
  const result = body && body.result;
  if (!result || result.isError) {
    // A tool error (e.g. EBI Search down) is an answer too, but counts as failed.
    const failed = whoseFault(result);
    if (failed === "rate_limited") rateLimitEvents.add(1);
    if (failed === "ebi_search") reachedEbiSearch.add(1);
    return { times: { total }, failed, answer: null };
  }
  const answer = result.structuredContent || JSON.parse(result.content[0].text);
  // Servers before version 0.22 do not report it, and before 0.24 not the
  // queue: then only what is reported is known.
  const timing = answer.source.timing;
  if (!timing) return { times: { total }, failed: null, answer };
  if (timing.ebi_search_ms > 0) reachedEbiSearch.add(1);
  const queue = timing.queue_ms === undefined ? null : timing.queue_ms;
  return {
    times: {
      total,
      ebi_search: timing.ebi_search_ms,
      queue,
      our_server: timing.server_ms - timing.ebi_search_ms - (queue || 0),
      network: Math.max(total - timing.server_ms, 0),
    },
    failed: null,
    answer,
  };
}

// "ebi_search", "busy", "rate_limited" or "ours" for a failed tool call (no
// result at all: ours).
function whoseFault(result) {
  const code = result && result._meta && result._meta[CODE_KEY];
  if (RATE_LIMIT_CODES.includes(code)) return "rate_limited";
  const cause = result && result._meta && result._meta[CAUSE_KEY];
  if (cause) return cause === "ebi_search" || cause === "busy" ? cause : "ours";
  const text = JSON.stringify(result || "");
  return EBI_SEARCH_FAILURES.some((failure) => text.includes(failure)) ? "ebi_search" : "ours";
}

export function roundAll(values) {
  return Object.fromEntries(
    Object.entries(values).map(([key, value]) => [key.replace(/[()]/g, ""), Math.round(value)]),
  );
}
