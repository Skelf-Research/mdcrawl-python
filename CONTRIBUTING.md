# Contributing to mdcrawl-python

Thanks for helping.

## Setup

```bash
git clone https://github.com/Skelf-Research/mdcrawl-python.git
cd mdcrawl-python
uv sync
uv run pytest
```

Unit tests use `httpx.MockTransport` and need no server. To also run the
integration test, start an [mdcrawl](https://github.com/Skelf-Research/mdcrawl)
server and point the tests at it:

```bash
MDCRAWL_TEST_URL=http://localhost:8000 uv run pytest
```

## Before you open a pull request

- Run `uv run ruff check .` and `uv run ruff format .`.
- Add or update tests for what you changed.
- Keep the sync and async clients in step: a method on one belongs on the other.
- Update the README if you change the public API.

CI runs lint and tests on Python 3.10, 3.12 and 3.13. A maintainer review is
required before merge.

Server-side bugs belong in the
[mdcrawl](https://github.com/Skelf-Research/mdcrawl/issues) repository. For
security problems see [SECURITY.md](SECURITY.md).

## Releasing

1. Move the `[Unreleased]` entries in `CHANGELOG.md` under a new `## [X.Y.Z] - YYYY-MM-DD` heading and set the same version in `pyproject.toml`.
2. Commit, then tag and push the tag: `git tag vX.Y.Z && git push origin vX.Y.Z`.
3. The Release workflow creates the GitHub Release with that changelog section as its notes. It fails if the section is missing.

By contributing you agree that your contributions are licensed under the MIT
License.
