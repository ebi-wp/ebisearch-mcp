# What the server depends on, and how EBI Search is protected

The EMBL-EBI MCP guidelines ask each server to document the shared services it
depends on and who is responsible for each (§9.5), and to protect the API underneath
it, not only the MCP server (§9.3). This page does both for the ebi-search server.
Owners marked *to confirm* have not been checked yet.

## What the server depends on

### While it runs

| Service | What the server uses it for | Run by | If it fails or changes |
|---|---|---|---|
| **EBI Search REST API** (`www.ebi.ac.uk/ebisearch/ws/rest/`) | All data: every tool call asks it | EBI Search team (this team) | Tools answer `ebi_search_unavailable` or `ebi_search_timeout`; global search lists every domain without counts |
| **EBI's front door** (`www.ebi.ac.uk`, `wwwint`, `wwwdev`) | How callers reach the server; it passes on each caller's address | *to confirm* | The server cannot be reached |
| **Kubernetes cluster** (context `docbot-dev`; namespaces `ebisearch-mcp-dev`, `-test`, `-prod`) | Runs the server: 1 copy on dev and test, 2 on prod | *to confirm* | The server is down |
| **Ingress** (nginx, in the cluster's `ingress` namespace) | The cluster's entrance: passes each call to a copy, gives the caller's real address (`X-Real-IP`), and sends one address to one copy (see [rate-limits.md](rate-limits.md)) | The cluster's owners, *to confirm* | The server cannot be reached; or the rate limit counts the wrong addresses |
| **Web proxy** (`hh-wwwcache.ebi.ac.uk:3128`) | The server's way out to EBI Search (`HTTP_PROXY` in the deploy settings) | *to confirm* | The server cannot reach EBI Search |

### To build and release it

| Service | What it is used for | Run by |
|---|---|---|
| **GitLab** (`gitlab.ebi.ac.uk`), its runners, container registry and Kubernetes agent | Tests, builds the image, tags releases, deploys to dev, test and prod, runs the weekly benchmarks | *to confirm* |
| **Public image and package registries** (e.g. ghcr.io, Docker Hub, PyPI, npm) | Base images, tools and packages, at build time only | Their publishers |

### What this team is responsible for

The server's code and settings, the Helm charts (the server, its ingress settings,
and the benchmark dashboard), the CI pipeline, the benchmarks, the rate limit and its exempt list, and
the EBI Search API itself.

## How EBI Search is protected

### Calls through this server

- **Each caller:** at most 30 tool calls a minute ([rate-limits.md](rate-limits.md)).
- **All callers together, per copy of the server:** at most 3 global searches and 10
  requests to EBI Search at once; a call that would wait more than 10 seconds for its
  turn is answered "busy" at once (`MAX_CONCURRENT_GLOBAL_SEARCHES`,
  `MAX_CONCURRENT_REQUESTS`, `MAX_QUEUE_WAIT_SECONDS`).
- **Answers are kept** (global search counts for 6 hours, other answers for a minute),
  so repeated questions do not reach EBI Search again.
- **Work stops when the caller hangs up**, so EBI Search is not asked for answers
  nobody will read.

### Calls straight to the EBI Search API

Anyone can call the EBI Search API directly, without this server, so the limits
above do not apply to them.

**No rate limit on the EBI Search API is known** (observed; not confirmed with the
team that runs its servers):

- EBI Search's replies carry no sign of a limit, such as a `Retry-After` or
  `RateLimit` header (checked 2 December 2026).
- None of the saved load test runs (19–20 November 2026, against dev) got a "too
  many requests" answer from EBI Search.
- In the 30 November 2026 load test on prod, the test's traffic slowed EBI Search for
  other users (cause not confirmed).

**This is the remaining gap** for guidelines §9.3 (*"Protection … MUST cover the
underlying APIs … including direct API access that could bypass controls applied
only at the MCP endpoint"*). Closing it needs a limit outside this server:

- in the EBI Search API itself (EBI Search team), or
- at EBI's front door, or in the shared gateway for EBI's MCP servers that the
  guidelines (§9.5) say EBI will pursue with ITS.

If such a limit is added, this server already handles it: a "too many requests"
answer from EBI Search is passed on with its wait time (`ebi_search_rate_limited`).
