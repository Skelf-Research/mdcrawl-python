# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- `crawl_markdown()` runs a crawl and yields each page's Markdown (#7).

- Optional LangChain `MdcrawlLoader` with synchronous and asynchronous page, sitemap and recursive loading.
- Optional LlamaIndex `MdcrawlReader` (`mdcrawl-client[llama-index]`) with synchronous and asynchronous page, sitemap and recursive loading; document ids are the stable `url_hash`.

- Requests send a `mdcrawl-client/<version>` User-Agent (#6).
### Fixed

- Task polling raises `MdcrawlError` immediately for unrelated 404 responses instead of polling until timeout (#4).
- Non-JSON success responses raise `MdcrawlError` instead of `JSONDecodeError` (#5).

### Changed

- Reworked as `mdcrawl-client` (import `mdcrawl_client`), a client for self-hosted mdcrawl servers. The base URL is set by argument or `MDCRAWL_URL` and defaults to localhost; no hosted service is hard-coded.
- Rewritten on `httpx` with matching sync and async clients.

### Fixed

- Task polling now waits for the `complete` status the server actually reports.
- Closing the async client no longer cancels unrelated tasks.

### Removed

- The old `ulfom` package, its hosted-API defaults and the PyPI publish workflow.
- An example script that contained an expired API token.

## [0.1.4] - 2025-05-01

### Changed

- Client behaviour updates (released as the `ulfom` package).

## [0.1.3] - 2025-05-01

### Fixed

- Resource cleanup in the async client.

## [0.1.2] - 2025-04-28

### Changed

- Version bump only.

## [0.1.1] - 2025-04-28

### Fixed

- Task polling with the `complete` flag.

## [0.1.0] - 2025-04-18

### Added

- First release of the `ulfom` Python client: synchronous and asynchronous API support with type hints.

[Unreleased]: https://github.com/Skelf-Research/mdcrawl-python/compare/v0.1.4...HEAD
[0.1.4]: https://github.com/Skelf-Research/mdcrawl-python/compare/v0.1.3...v0.1.4
[0.1.3]: https://github.com/Skelf-Research/mdcrawl-python/compare/v0.1.2...v0.1.3
[0.1.2]: https://github.com/Skelf-Research/mdcrawl-python/compare/v0.1.1...v0.1.2
[0.1.1]: https://github.com/Skelf-Research/mdcrawl-python/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/Skelf-Research/mdcrawl-python/releases/tag/v0.1.0
