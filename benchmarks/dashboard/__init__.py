"""The benchmark dashboard: one page showing every saved benchmark result.

Built in four separate parts, each tested on its own:

1. sources.py   reads the result files from Git, each kind from its own home
2. results.py   checks each file against a typed model for its kind
3. summary.py   turns the checked runs into what the page shows
4. page.py      writes the page: a fixed template, the summary as data, and
                the browser code in web/ that draws the charts

Build it with `uv run python -m benchmarks.dashboard` (see __main__.py).
"""
