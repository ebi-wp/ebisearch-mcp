# ebisearch-mcp

MCP server (`ebi-search`) that gives AI agents access to [EBI Search](https://www.ebi.ac.uk/ebisearch/).

**Status:** early development. First tool: `ebisearch_global_search`.

## Setup

Requires [uv](https://docs.astral.sh/uv/). From the project folder:

```
uv sync
```

## Development

```
uv run pytest        # run the tests
uv run ruff check    # check the code for problems
uv run ruff format   # format the code
```

Always use `uv add`, `uv sync` and `uv run`, never plain `pip`, so everything stays inside this project.
