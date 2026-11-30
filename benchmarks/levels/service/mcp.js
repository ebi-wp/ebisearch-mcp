// Shared by the speed and load tests: calling a tool through the MCP endpoint,
// and splitting each request's time into its parts.
//
// Every answer says how long the server took, how much of that it waited for
// EBI Search and how much it waited in its own queue for a turn to ask EBI
// Search (`source.timing`). The rest of the server's time is its own work, and
// the rest of the request's time is the network. A slow EBI Search then never
// shows up as a slow server, and a busy server never as a slow EBI Search.

import http from "k6/http";

// Each request's time, and its parts.
export const PARTS = ["total", "ebi_search", "queue", "our_server", "network"];

// Whose fault a failure was. Our server tags every tool error with its cause
// (`_meta["ebisearch-mcp/cause"]`, see tools/errors.py), so this is read, not
// guessed. A request that ended without a reply from our server is "no_reply":
// recorded as such, with no cause guessed, and never counted as our tool failing.
// A request our server turned away because too many were waiting for EBI Search
// is "busy": the server protecting EBI Search, not a failure.
const CAUSE_KEY = "ebisearch-mcp/cause";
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
// "busy" or "ours"; null if it did not), and the tool's answer.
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
    return { times: { total }, failed: whoseFault(result), answer: null };
  }
  const answer = result.structuredContent || JSON.parse(result.content[0].text);
  // Servers before version 0.22 do not report it, and before 0.24 not the
  // queue: then only what is reported is known.
  const timing = answer.source.timing;
  if (!timing) return { times: { total }, failed: null, answer };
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

// "ebi_search", "busy" or "ours" for a failed tool call (no result at all: ours).
function whoseFault(result) {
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
