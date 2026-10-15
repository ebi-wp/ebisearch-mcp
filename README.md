# ebisearch-mcp

An [MCP](https://modelcontextprotocol.io) server, named **`ebi-search`**, that gives AI agents
access to [EBI Search](https://www.ebi.ac.uk/ebisearch/).

**Status:** early development. Tools available: `ebisearch_global_search` and
`ebisearch_multi_search`.

## Tools

| Tool | What it does |
|------|--------------|
| `ebisearch_global_search` | Finds which EBI Search domains have results for a search, and how many. Returns every domain with hits (most first, with its name, description and category), plus any domains EBI Search could not count at that moment. |
| `ebisearch_multi_search` | Gets records from 1–10 chosen domains, searched in parallel: each record has an ID, the domain's own fields (with EBI Search's description of each field) and a link. Supports paging (`start`), more records per domain when needed, and reports domains that could not be searched alongside the results. |

Both are read-only. The usual flow is global search first, then multi-search on
the domains relevant to the question. The server instructs AI clients to answer
only from these results and cite record IDs.

Built with Python 3.14, [uv](https://docs.astral.sh/uv/) and the official
[MCP Python SDK](https://py.sdk.modelcontextprotocol.io/) (`MCPServer`, formerly FastMCP),
following the EMBL-EBI MCP Guidelines Working Group recommendations.

## Quick start

Requires [uv](https://docs.astral.sh/uv/). From the project folder:

```
uv sync                  # install everything into .venv
uv run ebisearch-mcp     # start the server
```

The server listens on `http://127.0.0.1:8000`:

| Path      | Purpose                         |
|-----------|---------------------------------|
| `/mcp`    | MCP endpoint for AI clients     |
| `/health` | Health check (used by Kubernetes) |

### Connecting an AI client

Claude Code, running the server locally over stdio:

```
claude mcp add ebi-search -e TRANSPORT=stdio -- uv --directory /path/to/ebisearch-mcp run ebisearch-mcp
```

Or, with the server already running over HTTP:

```
claude mcp add --transport http ebi-search http://127.0.0.1:8000/mcp
```

### Running in Docker

```
docker compose up --build
```

This runs the production image locally, with the same security restrictions as on
Kubernetes (non-root, read-only file system, no extra privileges). If port 8000 is
already in use on your machine, change the first number in `ports:` in
`docker-compose.yml`, e.g. `"127.0.0.1:8001:8000"`.

## Configuration

All settings are environment variables, validated at startup by
[`config.py`](src/ebisearch_mcp/config.py); an invalid value stops the server with a
clear error. For local overrides, copy `.env.example` to `.env` (never committed).

| Setting                   | Default                                     | Meaning                                             |
|---------------------------|---------------------------------------------|-----------------------------------------------------|
| `ENVIRONMENT`             | `dev`                                       | `dev`, `test` or `prod`; tags every log line        |
| `LOG_LEVEL`               | `INFO`                                      | `DEBUG`, `INFO`, `WARNING` or `ERROR`               |
| `TRANSPORT`               | `streamable-http`                           | `streamable-http` (web) or `stdio` (local clients)  |
| `HOST`, `PORT`            | `127.0.0.1`, `8000`                         | Where the server listens                            |
| `PATH_PREFIX`             | *(empty)*                                   | Public path, e.g. `/ebisearch-mcp`                  |
| `ALLOWED_HOSTS`           | `[]`                                        | JSON list of accepted hostnames (DNS rebinding protection) |
| `EBISEARCH_BASE_URL`      | `https://www.ebi.ac.uk/ebisearch/ws/rest/`  | EBI Search REST API                                 |
| `HTTP_TIMEOUT_SECONDS`    | `30`                                        | Timeout for calls to EBI Search                     |
| `MAX_CONCURRENT_REQUESTS` | `10`                                        | Limit on simultaneous calls to EBI Search           |
| `MAX_QUERY_LENGTH`        | `500`                                       | Longest search text accepted                        |
| `MAX_RESPONSE_BYTES`      | `1000000`                                   | Largest EBI Search response accepted                |
| `CACHE_TTL_SECONDS`       | `60`                                        | How long identical answers are reused (`0` = off)   |
| `CATALOGUE_TTL_SECONDS`   | `86400`                                     | How long the list of domains (names, descriptions, fields) is reused |
| `CATALOGUE_MAX_BYTES`     | `10000000`                                  | Largest domain list accepted (it is several MB)   |
| `MULTI_SEARCH_MAX_DOMAINS` | `10`                                     | Most domains per multi-search                     |
| `MULTI_SEARCH_DEFAULT_RECORDS` | `10`                                   | Records per domain when not specified             |
| `MULTI_SEARCH_MAX_RECORDS` | `50`                                       | Most records per domain                           |
| `MULTI_SEARCH_MAX_TOTAL_RECORDS` | `200`                                | Most records per multi-search call                  |
| `TEXT_MAX_CHARS`          | `300`                                       | Long field text (e.g. abstracts) is shortened to this; shortened fields are listed in each record |

## Project layout

```
src/ebisearch_mcp/
├── __main__.py        start-up: settings → logging → server (stdio or HTTP)
├── config.py          all settings, validated
├── observability.py   JSON logging to stderr; one log line per tool call
├── server.py          the MCP server, /health, and the HTTP app
├── client.py          talks to EBI Search (no MCP code, reusable on its own)
├── exceptions.py      named errors for EBI Search problems
├── helpers/           small text helpers (clean HTML, shorten long text)
├── models/            shapes of the data the tools return, and how EBI answers become them
└── tools/             one file per MCP tool
tests/                 mirrors src/; EBI Search is never called in normal test runs
deploy/ebisearch-mcp/  Helm chart for dev, test and prod
gitlab-ci/             CI helper scripts (versioning)
```

`client.py`, `exceptions.py`, `models/` and `helpers/` never import MCP code, so the EBI Search logic can be tested and reused independently of MCP.

## Development

```
uv run pytest               # run the tests
uv run ruff check           # check the code for problems
uv run ruff format          # format the code
uv audit --locked --preview-features audit-command   # check dependencies for known vulnerabilities
```

Always use `uv add`, `uv sync` and `uv run`, never plain `pip`, so everything stays
inside this project. Commit `uv.lock` whenever dependencies change.

### Branches, commits and versions

Following the DocBot conventions:

- Branch: `SEAR-123_Short_description`
- Commit: `<type>: SEAR-123: What changed`

The type decides the next release version when a merge request reaches `main`:

| Type       | Example                                   | Version change      |
|------------|-------------------------------------------|---------------------|
| `feat!:`   | `feat!: SEAR-30: Rename tool`             | major (1.4.2 → 2.0.0) |
| `feat:`    | `feat: SEAR-3: Add global search tool`    | minor (1.4.2 → 1.5.0) |
| `patch:`   | `patch: SEAR-20: Fix timeout handling`    | patch (1.4.2 → 1.4.3) |

## CI/CD

Defined in [`.gitlab-ci.yml`](.gitlab-ci.yml).

| When               | Jobs                                                                 |
|--------------------|----------------------------------------------------------------------|
| Every push and MR  | lint and format check, tests, dependency audit, secret detection, image build check |
| Merge to `main`    | work out version → build and push image → scan image (fails on fixable HIGH/CRITICAL issues) → tag release |

Images are published as `dockerhub.ebi.ac.uk/ebi-wp/ebisearch-mcp:<version>` and are
always referenced by version, never `latest`. Image builds run on runners tagged `dind`.

## Deployment

The Helm chart in [`deploy/ebisearch-mcp`](deploy/ebisearch-mcp) has one values file
per environment:

| Environment | Namespace            | Public MCP endpoint                              |
|-------------|----------------------|--------------------------------------------------|
| dev         | `ebisearch-mcp-dev`  | `https://wwwdev.ebi.ac.uk/ebisearch-mcp/mcp`     |
| test        | `ebisearch-mcp-test` | `https://wwwint.ebi.ac.uk/ebisearch-mcp/mcp`     |
| prod        | `ebisearch-mcp-prod` | `https://www.ebi.ac.uk/ebisearch-mcp/mcp`        |

The pods run as non-root with a read-only file system, no extra Linux capabilities,
CPU and memory limits, and health checks. The chart refuses to deploy without a
version (`image.tag`).

Automated deployment from CI is not set up yet. To deploy by hand, always name the
cluster explicitly:

```
helm upgrade --install ebisearch-mcp deploy/ebisearch-mcp \
  --kube-context=<cluster> -n ebisearch-mcp-<env> \
  -f deploy/ebisearch-mcp/values.<env>.yaml \
  --set image.tag=<version>
```
