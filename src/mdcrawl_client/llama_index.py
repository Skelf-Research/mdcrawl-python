"""Optional LlamaIndex reader. Install ``mdcrawl-client[llama-index]`` to use it."""

from __future__ import annotations

import logging
from collections.abc import Iterable
from typing import Literal

try:
    from llama_index.core.readers.base import BasePydanticReader
    from llama_index.core.schema import Document
    from pydantic import Field, field_validator
except ImportError as exc:
    raise ImportError(
        'MdcrawlReader requires llama-index-core; install "mdcrawl-client[llama-index]".'
    ) from exc

from ._loader import LoadedPage, aiter_pages, iter_pages, validate_max_pages
from .client import AsyncMdcrawlClient, MdcrawlClient

logger = logging.getLogger(__name__)


class MdcrawlReader(BasePydanticReader):
    """Read Markdown pages or whole-site crawls from a self-hosted mdcrawl server.

    Each page becomes one ``Document`` whose ``id_`` is the server's stable
    ``url_hash``, so re-ingesting a crawl updates documents in place instead
    of duplicating them. ``max_pages`` applies to each crawl; omitted values
    use the server default. A page that fails to load is logged and skipped,
    matching the LangChain loader's default behavior.
    """

    is_remote: bool = True

    base_url: str | None = Field(default=None, description="Base URL of the mdcrawl server.")
    api_key: str | None = Field(
        default=None,
        exclude=True,
        repr=False,
        description="API key for the mdcrawl server, if it requires one.",
    )
    mode: Literal["page", "sitemap", "recursive"] = Field(
        default="page",
        description="Fetch each URL as one page, or crawl it by sitemap or links.",
    )
    max_pages: int | None = Field(
        default=None, description="Maximum pages per crawl; server default if omitted."
    )
    refresh: bool = Field(
        default=False, description="Re-fetch pages instead of serving stored ones."
    )

    @field_validator("max_pages", mode="before")
    @classmethod
    def _validate_max_pages(cls, value: object) -> int | None:
        return validate_max_pages(value)  # type: ignore[arg-type]

    @staticmethod
    def _document(page: LoadedPage) -> Document:
        return Document(
            text=page.content,
            id_=page.url_hash,
            metadata={"url": page.url, "url_hash": page.url_hash},
        )

    def lazy_load_data(self, urls: list[str]) -> Iterable[Document]:
        """Yield one document per page, closing the client when iteration ends."""
        for page in iter_pages(
            urls,
            client_factory=MdcrawlClient,
            base_url=self.base_url,
            api_key=self.api_key,
            mode=self.mode,
            max_pages=self.max_pages,
            refresh=self.refresh,
            logger=logger,
        ):
            yield self._document(page)

    async def alazy_load_data(self, urls: list[str]) -> Iterable[Document]:
        """Load documents asynchronously, closing the client when done."""
        return [
            self._document(page)
            async for page in aiter_pages(
                urls,
                client_factory=AsyncMdcrawlClient,
                base_url=self.base_url,
                api_key=self.api_key,
                mode=self.mode,
                max_pages=self.max_pages,
                refresh=self.refresh,
                logger=logger,
            )
        ]
