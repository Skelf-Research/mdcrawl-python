"""Optional LangChain loader. Install ``mdcrawl-client[langchain]`` to use it."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Iterator
from typing import Literal

try:
    from langchain_core.document_loaders import BaseLoader
    from langchain_core.documents import Document
except ImportError as exc:
    raise ImportError(
        'MdcrawlLoader requires langchain-core; install "mdcrawl-client[langchain]".'
    ) from exc

from ._loader import (
    LoadedPage,
    aiter_pages,
    iter_pages,
    validate_max_pages,
    validate_mode,
    validate_urls,
)
from .client import AsyncMdcrawlClient, MdcrawlClient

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
        self.mode = validate_mode(mode)
        self.urls = validate_urls(urls)
        self.max_pages = validate_max_pages(max_pages)
        if (client is not None or async_client is not None) and (
            base_url is not None or api_key is not None
        ):
            raise ValueError("configure base_url and api_key on supplied clients")
        self.client = client
        self.async_client = async_client
        self.base_url = base_url
        self.api_key = api_key
        self.refresh = refresh
        self.continue_on_failure = continue_on_failure

    @staticmethod
    def _document(page: LoadedPage) -> Document:
        return Document(
            page_content=page.content,
            metadata={"source": page.url, "url_hash": page.url_hash, "loader": "mdcrawl"},
        )

    def lazy_load(self) -> Iterator[Document]:
        """Yield each page, closing loader-owned clients even on errors."""
        if self.client is None and self.async_client is not None:
            raise ValueError("sync loading requires client when async_client is supplied")
        for page in iter_pages(
            self.urls,
            client=self.client,
            client_factory=MdcrawlClient,
            base_url=self.base_url,
            api_key=self.api_key,
            mode=self.mode,
            max_pages=self.max_pages,
            refresh=self.refresh,
            continue_on_failure=self.continue_on_failure,
            logger=logger,
        ):
            yield self._document(page)

    async def alazy_load(self) -> AsyncIterator[Document]:
        """Yield each page asynchronously, closing loader-owned clients."""
        if self.async_client is None and self.client is not None:
            raise ValueError("async loading requires async_client when client is supplied")
        pages = aiter_pages(
            self.urls,
            client=self.async_client,
            client_factory=AsyncMdcrawlClient,
            base_url=self.base_url,
            api_key=self.api_key,
            mode=self.mode,
            max_pages=self.max_pages,
            refresh=self.refresh,
            continue_on_failure=self.continue_on_failure,
            logger=logger,
        )
        try:
            async for page in pages:
                yield self._document(page)
        finally:
            await pages.aclose()
