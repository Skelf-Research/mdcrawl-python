"""Shared page loading for the framework integrations.

The LangChain loader and the LlamaIndex reader differ only in the document
type they yield. Fetching, crawling, validation and failure handling live
here so both integrations behave the same way.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Iterator, Sequence
from dataclasses import dataclass
from typing import Any, Literal
from urllib.parse import urlsplit

from .client import AsyncMdcrawlClient, MdcrawlClient
from .exceptions import MdcrawlError

Mode = Literal["page", "crawl"]


@dataclass(frozen=True)
class LoadedPage:
    """One page fetched from an mdcrawl server."""

    url: str
    url_hash: str | None
    markdown: str


def validate_urls(urls: Sequence[str]) -> list[str]:
    if isinstance(urls, str) or not urls:
        raise ValueError("urls must be a non-empty list of URLs")
    validated = list(urls)
    for url in validated:
        parts = urlsplit(url) if isinstance(url, str) else None
        if parts is None or parts.scheme not in {"http", "https"} or not parts.netloc:
            raise ValueError(f"invalid URL: {url!r}")
    return validated


def validate_mode(mode: str) -> Mode:
    if mode not in {"page", "crawl"}:
        raise ValueError("mode must be 'page' or 'crawl'")
    return mode  # type: ignore[return-value]


def validate_max_pages(max_pages: int | None) -> int | None:
    if max_pages is not None and (
        isinstance(max_pages, bool) or not isinstance(max_pages, int) or max_pages < 1
    ):
        raise ValueError("max_pages must be a positive integer or None")
    return max_pages


def _parameters(max_pages: int | None, refresh: bool) -> dict[str, Any] | None:
    parameters: dict[str, Any] = {}
    if max_pages is not None:
        parameters["max_pages"] = max_pages
    if refresh:
        parameters["refresh"] = True
    return parameters or None


def _failure(
    logger: logging.Logger, continue_on_error: bool, url: str, exc: MdcrawlError
) -> None:
    if not continue_on_error:
        raise exc
    logger.warning("mdcrawl failed for %s: %s", url, exc)


def _pages(
    client: MdcrawlClient,
    urls: list[str],
    *,
    mode: Mode,
    max_pages: int | None,
    refresh: bool,
    continue_on_error: bool,
    logger: logging.Logger,
) -> Iterator[LoadedPage]:
    for url in urls:
        try:
            if mode == "page":
                result = client.page(url, refresh=refresh)
                yield LoadedPage(
                    url=result.get("url", url),
                    url_hash=result.get("url_hash"),
                    markdown=result["markdown"],
                )
                continue
            result = client.run_task(
                "crawl", url, parameters=_parameters(max_pages, refresh)
            )
            if result.get("status") == "error":
                raise MdcrawlError(str(result.get("error") or "crawl failed"))
            domain = urlsplit(url).netloc
            for page in result.get("pages", [])[: max_pages or None]:
                markdown = page.get("markdown")
                if markdown is None:
                    markdown = client.get_by_hash(domain, page["url_hash"])
                yield LoadedPage(
                    url=page.get("url", url),
                    url_hash=page.get("url_hash"),
                    markdown=markdown,
                )
        except MdcrawlError as exc:
            _failure(logger, continue_on_error, url, exc)


async def _apages(
    client: AsyncMdcrawlClient,
    urls: list[str],
    *,
    mode: Mode,
    max_pages: int | None,
    refresh: bool,
    continue_on_error: bool,
    logger: logging.Logger,
) -> AsyncIterator[LoadedPage]:
    for url in urls:
        try:
            if mode == "page":
                result = await client.page(url, refresh=refresh)
                yield LoadedPage(
                    url=result.get("url", url),
                    url_hash=result.get("url_hash"),
                    markdown=result["markdown"],
                )
                continue
            result = await client.run_task(
                "crawl", url, parameters=_parameters(max_pages, refresh)
            )
            if result.get("status") == "error":
                raise MdcrawlError(str(result.get("error") or "crawl failed"))
            domain = urlsplit(url).netloc
            for page in result.get("pages", [])[: max_pages or None]:
                markdown = page.get("markdown")
                if markdown is None:
                    markdown = await client.get_by_hash(domain, page["url_hash"])
                yield LoadedPage(
                    url=page.get("url", url),
                    url_hash=page.get("url_hash"),
                    markdown=markdown,
                )
        except MdcrawlError as exc:
            _failure(logger, continue_on_error, url, exc)


def iter_pages(
    urls: Sequence[str],
    *,
    client: MdcrawlClient | None = None,
    base_url: str | None = None,
    api_key: str | None = None,
    mode: Mode = "page",
    max_pages: int | None = None,
    refresh: bool = False,
    continue_on_error: bool = True,
    logger: logging.Logger,
) -> Iterator[LoadedPage]:
    validated = validate_urls(urls)

    def generate() -> Iterator[LoadedPage]:
        own_client = client is None
        active = client or MdcrawlClient(base_url=base_url, api_key=api_key)
        try:
            yield from _pages(
                active,
                validated,
                mode=mode,
                max_pages=max_pages,
                refresh=refresh,
                continue_on_error=continue_on_error,
                logger=logger,
            )
        finally:
            if own_client:
                active.close()

    return generate()


def aiter_pages(
    urls: Sequence[str],
    *,
    client: AsyncMdcrawlClient | None = None,
    base_url: str | None = None,
    api_key: str | None = None,
    mode: Mode = "page",
    max_pages: int | None = None,
    refresh: bool = False,
    continue_on_error: bool = True,
    logger: logging.Logger,
) -> AsyncIterator[LoadedPage]:
    validated = validate_urls(urls)

    async def generate() -> AsyncIterator[LoadedPage]:
        own_client = client is None
        active = client or AsyncMdcrawlClient(base_url=base_url, api_key=api_key)
        try:
            async for page in _apages(
                active,
                validated,
                mode=mode,
                max_pages=max_pages,
                refresh=refresh,
                continue_on_error=continue_on_error,
                logger=logger,
            ):
                yield page
        finally:
            if own_client:
                await active.aclose()

    return generate()
