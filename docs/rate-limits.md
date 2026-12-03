# Rate limit: how many calls one caller may make

The EMBL-EBI MCP guidelines (§9.3) require every server to limit how much one
caller can use it, even without a login, and to tell a caller who is over the limit
how long to wait. This page explains the limit on the ebi-search server and how it
was chosen (decided 2 December 2026, SEAR-48).

## The rule

- **30 tool calls a minute for each caller**, counted over any 60 seconds.
- The 31st call gets the error `rate_limited`, saying how many seconds to wait
  (also in `_meta`, under `ebisearch-mcp/retry_after_seconds`).
- **Our own test machines are never limited** (the exempt list, below).
- **Dev has no limit**, so load tests can run there.

Settings: `RATE_LIMIT_PER_MINUTE` (`0` means no limit) and `RATE_LIMIT_EXEMPT`, in
[`deploy/ebisearch-mcp/values.yaml`](../deploy/ebisearch-mcp/values.yaml).

## Why 30

The calls are made by the **AI app**, not by the person: one question makes the AI
call our tools several times (matching domains, then matching entries, then entries by ID).
Our agent benchmark (18 November 2026, 96 questions answered with our tools, on
prod) measured:

| | Usual | Most |
|---|---|---|
| Tool calls per question | 2–3 | 6 |
| Time per question | about 30 seconds | |
| Tool calls per minute while the AI answers | about 5 | 9 |

So **one person asking questions non-stop through one AI makes at most about 9
calls a minute**. 30 allows for:

- **Shared addresses:** people on the same network (a university, or EBI itself)
  share one address, so they share one limit. 30 covers about three busy people at
  once.
- **Longer tasks:** some AI apps do bigger jobs and call faster for a while.

Only something hammering the server, such as a script, reaches 30.

## How a caller is recognised

There is no login, so a caller is known only by its **internet address**. Behind
EBI's front door and the Kubernetes ingress, the ingress passes on each caller's
real address (header `X-Real-IP`; ingress settings `use-forwarded-headers` and
`set-real-ip-from 10.0.0.0/8`, checked 2 December 2026).

- The addresses are kept **in memory only, for a minute**, and **never logged**
  (guidelines §9.4).
- **Weak points:** people behind one shared address share one limit, and a
  determined script can switch addresses. The guidelines say a limit per address
  is not enough on its own; the server also limits its total load on EBI Search
  (at most 3 global searches at once, `MAX_CONCURRENT_GLOBAL_SEARCHES`), whatever
  the addresses.
- **One caller, one copy.** Prod runs 2 copies of the server, and each counts on
  its own. So the ingress sends every call from one address to the same copy
  (annotation `upstream-hash-by: $remote_addr` in
  [`templates/ingress.yaml`](../deploy/ebisearch-mcp/templates/ingress.yaml)):
  that copy sees all of that caller's calls, and the limit is exactly 30 however
  many copies run. Different callers are still spread over the copies. If a copy
  restarts, its callers move to another, and their count starts again from zero.

## Why it is built this way, and what comes next

Large services usually limit callers in a **shared gateway** in front of all their
services, counting in **one shared store** (e.g. Redis) so the limit is exact across
any number of copies. For this server today (2 copies, about 20 answers a minute at
the busiest hour), a shared store would be a whole extra service to run, secure and
monitor; "one caller, one copy" gives the same exact limit without one.

**Next step, when it exists:** the guidelines (§9.5) say EBI will pursue a shared
gateway for all its MCP servers, with ITS (Cloudflare is being evaluated). When it
is available, move this limit there. If this server ever needs many more copies
before then, switch to a shared store.

## Our tests: the exempt list

Our own tests must never be limited, so the results measure the server, not the
limit:

| Test | Server | Calls |
|---|---|---|
| Weekly speed test | prod | about 1 a second |
| Weekly conformance test | prod | a few |
| Agent benchmark, official runs | prod | several questions at once |
| Load test | dev (prod only when chosen) | far more, on purpose |

They run on EBI's GitLab machines, so those machines' addresses go in
`RATE_LIMIT_EXEMPT`. The tests themselves are not changed.

**To find the address the server sees for a GitLab machine:** run the manual job
`check_caller_address` in a GitLab pipeline. It prints, e.g., *"The server counts
this machine as: 10.42.28.188"*. Jobs can run on different machines, so run it a
few times. Add each address (or their network, e.g. `10.42.0.0/16`) to
`RATE_LIMIT_EXEMPT`. Anyone can see the address the server counts them as at
`<server>/health` (`your_address`).
