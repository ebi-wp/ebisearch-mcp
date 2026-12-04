# What the server depends on, and how EBI Search is protected

The EMBL-EBI MCP guidelines ask each server to document the shared services it
depends on and who is responsible for each (§9.5), to protect the API underneath
it, not only the MCP server (§9.3), and to require login for some kinds of operation
(§9.2). This page covers all three for the ebi-search server.
Owners marked *to confirm* are taken from names (GitLab groups, cluster names), not
yet confirmed with the people who run them.

## What the server depends on

### While it runs

| Service | What the server uses it for | Run by | If it fails or changes |
|---|---|---|---|
| **EBI Search REST API** (`www.ebi.ac.uk/ebisearch/ws/rest/`) | All data: every tool call asks it | EBI Search team (this team) | Tools answer `ebi_search_unavailable` or `ebi_search_timeout`; global search lists every domain without counts |
| **EBI's front door**: the traffic manager (vTM) at `www.ebi.ac.uk` (load balancer `pg-www-lb1`) and at `wwwdev`/`wwwint` (`www-lb5`); its rules are in GitLab, `wp/vtm-terraform-config` | How callers reach the server: it sends `/ebisearch/mcp` to the cluster below, and passes on each caller's address | Web Production (the `wp` GitLab group), *to confirm* | The server cannot be reached |
| **Kubernetes cluster** `hh-wp-webadmin-73` (kubectl context `docbot-dev`; namespaces `ebisearch-mcp-dev`, `-test`, `-prod`); it also runs DocBot | Runs the server: 1 copy on dev and test, 2 on prod | Web Production, *to confirm* | The server is down |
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

**The EBI Search API has no rate limit**, in the API or at EBI's front door
(checked 3 December 2026 in the traffic manager's configuration,
`wp/vtm-terraform-config`):

- **Prod** (`www.ebi.ac.uk`, `pg-www-lb1`): requests to `/ebisearch/ws/rest` go to
  EBI Search's servers (`ebisearch-prod_ebinocle-web-service`) with no limit. Of every
  rule the front door runs for `www.ebi.ac.uk` (HTTP and HTTPS), the only limits are
  for particular web crawlers on other services' pages (e.g. the ENA browser, ChEBI,
  PDBe, BioModels) and for two crawlers site-wide (`msnbot`, `TSM Translation`).
- **Dev and test** (`wwwdev`, `wwwint`, `www-lb5`): the same, with no limit.
- The front door also applies a general protection class (`www.ebi.ac.uk`) and an
  application firewall to the whole site. Their settings are kept in the traffic
  manager itself, not in its configuration repository.
- The web proxy (`hh-wwwcache`) is not part of the front door: it carries traffic
  going out of EBI, such as this server's calls to EBI Search, and is configured
  elsewhere.
- EBI Search's replies carry no sign of a limit, such as a `Retry-After` or
  `RateLimit` header (checked 2 December 2026).
- None of the saved load test runs (19–20 November 2026, against dev) got a "too
  many requests" answer from EBI Search.
- In the 30 November 2026 load test on prod, the test's traffic slowed EBI Search for
  other users (cause not confirmed).

**This is a deliberate position, not an oversight.** The guidelines (§9.3) ask that
protection *"MUST cover the underlying APIs … including direct API access that could
bypass controls applied only at the MCP endpoint"*. The EBI Search API has never
needed a rate limit, and none is planned (EBI Search team, December 2026). This
server does not widen access: it gives nothing beyond what the public EBI Search
API already gives anyone, and it limits its own callers (above).

Should a limit ever be wanted, the usual places would be EBI's front door (the
traffic manager already limits callers per address for other services, e.g. Europe
PMC's APIs, the UniProt REST API, InterPro's API), the EBI Search API itself, or the
shared gateway for EBI's MCP servers that the guidelines (§9.5) say EBI will pursue
with ITS.

**One catch for any such limit:** this server reaches
EBI Search through the web proxy, so to the front door **all of its calls come from
one address**. Such a limit must exempt this server (or the proxy), or every MCP user
would share one limit. This server already limits its own callers.

If such a limit is added, this server already handles it: a "too many requests"
answer from EBI Search is passed on with its wait time (`ebi_search_rate_limited`).

## Why callers do not log in

The guidelines (§9.2) require login, and records of each attempt, only for
operations that *"change data or other state, access controlled, embargoed,
personal or otherwise sensitive data, or consume significant computing resources
or incur significant financial costs"*. They add: *"Public, read-only operations
outside these categories MAY remain available without authentication where
effective rate limiting and abuse controls are in place."*

None of this server's operations is in those categories:

- **Every tool only reads** public data that EBI Search already serves to anyone;
  nothing is changed or stored for the caller.
- **No controlled, embargoed, personal or sensitive data** is reachable: only what
  EBI Search makes public.
- **No financial cost** to the caller or to EMBL-EBI beyond running the service.
- **No significant computing**, in the EBI Search team's judgement: each tool call
  is one or a few ordinary EBI Search queries, the same as a person using the EBI
  Search website. The heaviest, a global search, is capped (at most 3 at once per
  copy of the server, and its answers are kept for 6 hours), and every caller is
  limited to 30 calls a minute (see "Calls through this server", above).

So the server stays open without login, with the rate limit and abuse controls
above, and no login or accounting records are kept. If the working group defines
"significant computing resources" (an open question in the guidelines, §11) in a
way that includes these calls, this will be revisited.

