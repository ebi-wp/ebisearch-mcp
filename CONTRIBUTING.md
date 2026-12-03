# Contributing

The code is developed on EBI's GitLab:
https://gitlab.ebi.ac.uk/ebi-wp/ebisearch-mcp. The public copy on GitHub,
https://github.com/ebi-wp/ebisearch-mcp, is a read-only mirror of GitLab's
protected branches and tags, updated automatically, so changes made only on GitHub
would be overwritten.

- **EMBL-EBI staff:** open a merge request on GitLab.
- **Everyone else:** open a pull request or an issue on GitHub. We bring accepted
  changes into GitLab, keeping your name on your commits, and the mirror then
  carries them back to GitHub.

Before a change is merged, the tests and checks must pass (`uv run pytest`, and
the CI pipeline). The [README](README.md) explains how commits, versions and the
changelog work.
