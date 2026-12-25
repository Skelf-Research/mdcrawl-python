"""Optional LangChain loader. Install ``mdcrawl-client[langchain]`` to use it."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Iterator
from typing import Literal
from urllib.parse import urlparse

try:
    from langchain_core.document_loaders import BaseLoader
    from langchain_core.documents import Document
except ImportError as exc:
    raise ImportError(
        'MdcrawlLoader requires langchain-core; install "mdcrawl-client[langchain]".'
    ) from exc

from .client import AsyncMdcrawlClient, MdcrawlClient, MdcrawlError

logger = logging.getLogger(__name__)


class MdcrawlLoader(BaseLoader):
    """Load Markdown pages or whole-site crawls from a self-hosted mdcrawl server.

    ``max_pages`` applies to each crawl; omitted values use the server default.
    Supplied clients remain caller-owned. To use both sync and async loading
    with custom clients, provide both ``client`` and ``async_client``; one cannot
    safely reproduce the other's authentication, transport or request settings.
    Clients created by the loader are closed when iteration ends or is closed.
    """

    def __init__(
        self,
        urls: str | list[str],
        *,
        client: MdcrawlClient | None = None,
        async_client: AsyncMdcrawlClient | None = None,
        base_url: str | None = None,
        api_key: str | None = None,
        mode: Literal["page", "sitemap", "recursive"] = "page",
        max_pages: int | None = None,
        refresh: bool = False,
        continue_on_failure: bool = True,
    ):
        if mode not in ("page", "sitemap", "recursive"):
            raise ValueError("mode must be 'page', 'sitemap' or 'recursive'")
        if not isinstance(urls, (str, list)):
            raise ValueError("urls must be a URL or a non-empty list of URLs")
        urls = [urls] if isinstance(urls, str) else list(urls)
        if not urls or any(
            not isinstance(url, str)
            or urlparse(url).scheme not in ("http", "https")
            or not urlparse(url).netloc
            for url in urls
        ):
            raise ValueError("urls must contain HTTP or HTTPS URLs")
        if max_pages is not None and (
            isinstance(max_pages, bool) or not isinstance(max_pages, int) or max_pages < 1
        ):
            raise ValueError("max_pages must be a positive integer")
        if (client is not None or async_client is not None) and (
            base_url is not None or api_key is not None
        ):
            raise ValueError("configure base_url and api_key on supplied clients")
        self.urls = urls
        self.client = client
        self.async_client = async_client
        self.base_url = base_url
        self.api_key = api_key
        self.mode = mode
        self.max_pages = max_pages
        self.refresh = refresh
        self.continue_on_failure = continue_on_failure

    def _parameters(self) -> dict:
        parameters = {"refresh": self.refresh}
        if self.max_pages is not None:
            parameters["max_pages"] = self.max_pages
        return parameters

    def _failure(self, url: str, exc: Exception) -> None:
        if not self.continue_on_failure:
            raise exc
        logger.warning("mdcrawl failed to load %s: %s", url, exc)

    def _pages(self, result: dict, url: str) -> Iterator[dict]:
        if result.get("status") == "error":
            raise MdcrawlError(200, result.get("error", result))
        for page in result["results"]:
            if page.get("status") != "success":
                self._failure(page.get("url", url), MdcrawlError(200, page.get("error", page)))
                continue
            yield page

    @staticmethod
    def _document(page: dict) -> Document:
        return Document(
            page_content=page["content"],
            metadata={"source": page["url"], "url_hash": page["url_hash"], "loader": "mdcrawl"},
        )

    def lazy_load(self) -> Iterator[Document]:
        """Yield each page, closing loader-owned clients even on errors."""
        if self.client is None and self.async_client is not None:
            raise ValueError("sync loading requires client when async_client is supplied")
        client = self.client or MdcrawlClient(self.base_url, self.api_key)
        try:
            for url in self.urls:
                try:
                    if self.mode == "page":
                        document = self._document(
                            client.page(url, service="md", refresh=self.refresh)
                        )
                    else:
                        result = client.run_task(f"{self.mode}_crawl", url, self._parameters())
                        # Both crawlers store pages under the start URL's domain,
                        # including sitemap entries pointing to another host.
                        domain = urlparse(url).netloc
                        for page in self._pages(result, url):
                            try:
                                document = self._document(
                                    client.get_by_hash(domain, page["url_hash"])
                                )
                            except Exception as exc:
                                self._failure(page.get("url", url), exc)
                                continue
                            yield document
                        continue
                except Exception as exc:
                    self._failure(url, exc)
                    continue
                yield document
        finally:
            if self.client is None:
                client.close()

    async def alazy_load(self) -> AsyncIterator[Document]:
        """Yield pages using AsyncMdcrawlClient without blocking the event loop."""
        if self.async_client is None and self.client is not None:
            raise ValueError("async loading requires async_client when client is supplied")
        client = self.async_client or AsyncMdcrawlClient(self.base_url, self.api_key)
        try:
            for url in self.urls:
                try:
                    if self.mode == "page":
                        document = self._document(
                            await client.page(url, service="md", refresh=self.refresh)
                        )
                    else:
                        result = await client.run_task(
                            f"{self.mode}_crawl", url, self._parameters()
                        )
                        domain = urlparse(url).netloc
                        for page in self._pages(result, url):
                            try:
                                document = self._document(
                                    await client.get_by_hash(domain, page["url_hash"])
                                )
                            except Exception as exc:
                                self._failure(page.get("url", url), exc)
                                continue
                            yield document
                        continue
                except Exception as exc:
                    self._failure(url, exc)
                    continue
                yield document
        finally:
            if self.async_client is None:
                await client.close()
