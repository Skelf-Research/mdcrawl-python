"""Shared page loading for the framework integrations.

The LangChain loader and the LlamaIndex reader differ only in the document
type they yield. Fetching, crawling, validation and failure handling live
here so both integrations behave the same way.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Callable, Iterator
from dataclasses import dataclass
from typing import Literal
from urllib.parse import urlparse

from .client import AsyncMdcrawlClient, MdcrawlClient, MdcrawlError

Mode = Literal["page", "sitemap", "recursive"]


@dataclass(frozen=True)
class LoadedPage:
    """One page fetched from an mdcrawl server."""

    url: str
    url_hash: str
    content: str


def validate_urls(urls: str | list[str]) -> list[str]:
    if not isinstance(urls, (str, list)):
        raise ValueError("urls must be a URL or a non-empty list of URLs")
    validated = [urls] if isinstance(urls, str) else list(urls)
    if not validated or any(
        not isinstance(url, str)
        or urlparse(url).scheme not in ("http", "https")
        or not urlparse(url).netloc
        for url in validated
    ):
        raise ValueError("urls must contain HTTP or HTTPS URLs")
    return validated


def validate_mode(mode: str) -> Mode:
    if mode not in ("page", "sitemap", "recursive"):
        raise ValueError("mode must be 'page', 'sitemap' or 'recursive'")
    return mode  # type: ignore[return-value]


def validate_max_pages(max_pages: int | None) -> int | None:
    if max_pages is not None and (
        isinstance(max_pages, bool) or not isinstance(max_pages, int) or max_pages < 1
    ):
        raise ValueError("max_pages must be a positive integer")
    return max_pages


def _parameters(max_pages: int | None, refresh: bool) -> dict:
    parameters = {"refresh": refresh}
    if max_pages is not None:
        parameters["max_pages"] = max_pages
    return parameters


def _failure(logger: logging.Logger, continue_on_failure: bool, url: str, exc: Exception) -> None:
    if not continue_on_failure:
        raise exc
    logger.warning("mdcrawl failed to load %s: %s", url, exc)


def _result_pages(
    result: dict,
    url: str,
    *,
    continue_on_failure: bool,
    logger: logging.Logger,
) -> Iterator[dict]:
    if result.get("status") == "error":
        raise MdcrawlError(200, result.get("error", result))
    for page in result["results"]:
        if page.get("status") != "success":
            _failure(
                logger,
                continue_on_failure,
                page.get("url", url),
                MdcrawlError(200, page.get("error", page)),
            )
            continue
        yield page


def _loaded(page: dict) -> LoadedPage:
    return LoadedPage(url=page["url"], url_hash=page["url_hash"], content=page["content"])


def iter_pages(
    urls: str | list[str],
    *,
    client: MdcrawlClient | None = None,
    client_factory: Callable[..., MdcrawlClient] = MdcrawlClient,
    base_url: str | None = None,
    api_key: str | None = None,
    mode: Mode = "page",
    max_pages: int | None = None,
    refresh: bool = False,
    continue_on_failure: bool = True,
    logger: logging.Logger,
) -> Iterator[LoadedPage]:
    validated = validate_urls(urls)

    def generate() -> Iterator[LoadedPage]:
        own_client = client is None
        active = client or client_factory(base_url, api_key)
        try:
            for url in validated:
                try:
                    if mode == "page":
                        yield _loaded(active.page(url, service="md", refresh=refresh))
                    else:
                        result = active.run_task(
                            f"{mode}_crawl", url, _parameters(max_pages, refresh)
                        )
                        # Both crawlers store pages under the start URL's domain,
                        # including sitemap entries pointing to another host.
                        domain = urlparse(url).netloc
                        for page in _result_pages(
                            result,
                            url,
                            continue_on_failure=continue_on_failure,
                            logger=logger,
                        ):
                            try:
                                yield _loaded(active.get_by_hash(domain, page["url_hash"]))
                            except Exception as exc:
                                _failure(logger, continue_on_failure, page.get("url", url), exc)
                                continue
                except Exception as exc:
                    _failure(logger, continue_on_failure, url, exc)
        finally:
            if own_client:
                active.close()

    return generate()


def aiter_pages(
    urls: str | list[str],
    *,
    client: AsyncMdcrawlClient | None = None,
    client_factory: Callable[..., AsyncMdcrawlClient] = AsyncMdcrawlClient,
    base_url: str | None = None,
    api_key: str | None = None,
    mode: Mode = "page",
    max_pages: int | None = None,
    refresh: bool = False,
    continue_on_failure: bool = True,
    logger: logging.Logger,
) -> AsyncIterator[LoadedPage]:
    validated = validate_urls(urls)

    async def generate() -> AsyncIterator[LoadedPage]:
        own_client = client is None
        active = client or client_factory(base_url, api_key)
        try:
            for url in validated:
                try:
                    if mode == "page":
                        page = await active.page(url, service="md", refresh=refresh)
                        yield _loaded(page)
                    else:
                        result = await active.run_task(
                            f"{mode}_crawl", url, _parameters(max_pages, refresh)
                        )
                        # Both crawlers store pages under the start URL's domain,
                        # including sitemap entries pointing to another host.
                        domain = urlparse(url).netloc
                        for page in _result_pages(
                            result,
                            url,
                            continue_on_failure=continue_on_failure,
                            logger=logger,
                        ):
                            try:
                                yield _loaded(await active.get_by_hash(domain, page["url_hash"]))
                            except Exception as exc:
                                _failure(logger, continue_on_failure, page.get("url", url), exc)
                                continue
                except Exception as exc:
                    _failure(logger, continue_on_failure, url, exc)
        finally:
            if own_client:
                await active.close()

    return generate()
