"""Sync and async clients for the mdcrawl HTTP API.

Both clients take the server's root URL (``http://localhost:8000``) or the API
URL (``http://localhost:8000/api/v1``). If ``base_url`` is not given, the
``MDCRAWL_URL`` environment variable is used, then ``http://localhost:8000``.
The API key comes from ``api_key`` or ``MDCRAWL_API_KEY`` and is optional.
"""

from __future__ import annotations

import asyncio
import os
import time
from collections.abc import AsyncIterator, Iterator, Mapping
from typing import Any
from urllib.parse import urlsplit

import httpx

from ._version import __version__

DEFAULT_URL = "http://localhost:8000"
API_PREFIX = "/api/v1"
DONE_STATES = {"complete", "failed", "not_found"}


class MdcrawlError(Exception):
    """An error response from the server."""

    def __init__(self, status_code: int, detail: Any):
        self.status_code = status_code
        self.detail = detail
        super().__init__(f"HTTP {status_code}: {detail}")


class TaskFailedError(MdcrawlError):
    """A background task finished with status ``failed`` or vanished."""

    def __init__(self, status: dict):
        self.status = status
        super().__init__(200, status.get("error") or status.get("status"))


def _api_url(base_url: str | None) -> str:
    url = (base_url or os.getenv("MDCRAWL_URL") or DEFAULT_URL).rstrip("/")
    if not url.startswith(("http://", "https://")):
        raise ValueError("base_url must start with http:// or https://")
    return url if url.endswith(API_PREFIX) else url + API_PREFIX


def _headers(api_key: str | None, overrides: Mapping[str, str] | None) -> httpx.Headers:
    key = api_key if api_key is not None else os.getenv("MDCRAWL_API_KEY")
    headers = httpx.Headers(
        {
            "Accept": "application/json",
            "User-Agent": f"mdcrawl-client/{__version__} (+https://github.com/Skelf-Research/mdcrawl-python)",
        }
    )
    if key:
        headers["Authorization"] = f"Bearer {key}"
    if overrides is not None:
        headers.update(overrides)
    return headers


def _parse(response: httpx.Response) -> Any:
    if response.is_error:
        try:
            detail = response.json()
            detail = detail.get("detail", detail) if isinstance(detail, dict) else detail
        except ValueError:
            detail = response.text
        raise MdcrawlError(response.status_code, detail)
    try:
        return response.json()
    except ValueError as exc:
        content_type = response.headers.get("content-type", "unknown content type")
        detail = f"Expected JSON from the mdcrawl API, got {content_type}: {response.text[:200]}"
        raise MdcrawlError(response.status_code, detail) from exc


def _parse_task(response: httpx.Response) -> Any:
    if response.status_code == 404:
        try:
            status = response.json()
        except ValueError:
            pass
        else:
            if isinstance(status, dict) and status.get("status") == "not_found":
                return status
    return _parse(response)


def _task_body(url: str, parameters: dict[str, Any] | None) -> dict[str, Any]:
    return {"url": url, "parameters": parameters or {}}


def _crawl_page_refs(service: str, start_url: str, result: dict) -> Iterator[tuple[str, str]]:
    if result.get("status") == "error":
        raise MdcrawlError(200, result.get("error", result))
    # A sitemap can list other hosts, but the worker writes every page in
    # that crawl to the sitemap's start-domain store, even external entries.
    sitemap_domain = (
        urlsplit(result.get("start_url", start_url)).netloc if service == "sitemap_crawl" else None
    )
    for page in result["results"]:
        if page.get("status") == "success":
            yield sitemap_domain or urlsplit(page["url"]).netloc, page["url_hash"]


class MdcrawlClient:
    """Synchronous client.

    >>> with MdcrawlClient() as client:
    ...     print(client.markdown("https://example.com"))
    """

    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        timeout: float = 60.0,
        transport: httpx.BaseTransport | None = None,
        headers: Mapping[str, str] | None = None,
    ):
        self.base_url = _api_url(base_url)
        self._http = httpx.Client(
            base_url=self.base_url,
            headers=_headers(api_key, headers),
            timeout=timeout,
            transport=transport,
        )

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> MdcrawlClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _get(self, path: str, **params: Any) -> Any:
        return _parse(self._http.get(path, params=params or None))

    # Pages -----------------------------------------------------------------

    def health(self) -> dict:
        return self._get("/health")

    def list_services(self) -> list[dict]:
        return self._get("/url/services")

    def page(self, url: str, service: str = "md", refresh: bool = False) -> dict:
        """Return ``{"service", "url", "url_hash", "content"}`` for a URL."""
        return self._get(f"/url/{service}", url=url, refresh=str(refresh).lower())

    def markdown(self, url: str, refresh: bool = False) -> str:
        return self.page(url, "md", refresh)["content"]

    def raw(self, url: str, refresh: bool = False) -> str:
        return self.page(url, "raw", refresh)["content"]

    def get_by_hash(self, domain: str, url_hash: str, service: str = "md") -> dict:
        return self._get(f"/hash/{service}/{domain}/{url_hash}")

    # Tasks -----------------------------------------------------------------

    def list_tasks(self) -> list[dict]:
        return self._get("/task/services")

    def create_task(self, service: str, url: str, parameters: dict[str, Any] | None = None) -> dict:
        return _parse(self._http.post(f"/task/{service}", json=_task_body(url, parameters)))

    def get_task(self, service: str, task_id: str) -> dict:
        return _parse_task(self._http.get(f"/task/{service}/{task_id}"))

    def wait_for_task(
        self, service: str, task_id: str, poll_interval: float = 1.0, timeout: float | None = 600
    ) -> dict:
        """Poll until the task completes. Raises TaskFailedError or TimeoutError."""
        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            status = self.get_task(service, task_id)
            if status.get("status") in DONE_STATES:
                if status["status"] != "complete":
                    raise TaskFailedError(status)
                return status
            if deadline is not None and time.monotonic() >= deadline:
                raise TimeoutError(f"Task {task_id} did not finish within {timeout} seconds")
            time.sleep(poll_interval)

    def run_task(
        self,
        service: str,
        url: str,
        parameters: dict[str, Any] | None = None,
        poll_interval: float = 1.0,
        timeout: float | None = 600,
    ) -> dict:
        """Create a task, wait for it and return its ``result``."""
        task = self.create_task(service, url, parameters)
        return self.wait_for_task(service, task["task_id"], poll_interval, timeout)["result"]

    def crawl_markdown(
        self,
        service: str,
        url: str,
        parameters: dict[str, Any] | None = None,
        poll_interval: float = 1.0,
        timeout: float | None = 600,
    ) -> Iterator[dict]:
        """Run a crawl, then yield each successfully cached Markdown page on demand."""
        result = self.run_task(service, url, parameters, poll_interval, timeout)
        for domain, url_hash in _crawl_page_refs(service, url, result):
            yield self.get_by_hash(domain, url_hash)


class AsyncMdcrawlClient:
    """Asynchronous client with the same methods as MdcrawlClient.

    >>> async with AsyncMdcrawlClient() as client:
    ...     print(await client.markdown("https://example.com"))
    """

    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        timeout: float = 60.0,
        transport: httpx.AsyncBaseTransport | None = None,
        headers: Mapping[str, str] | None = None,
    ):
        self.base_url = _api_url(base_url)
        self._http = httpx.AsyncClient(
            base_url=self.base_url,
            headers=_headers(api_key, headers),
            timeout=timeout,
            transport=transport,
        )

    async def close(self) -> None:
        await self._http.aclose()

    async def __aenter__(self) -> AsyncMdcrawlClient:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.close()

    async def _get(self, path: str, **params: Any) -> Any:
        return _parse(await self._http.get(path, params=params or None))

    async def health(self) -> dict:
        return await self._get("/health")

    async def list_services(self) -> list[dict]:
        return await self._get("/url/services")

    async def page(self, url: str, service: str = "md", refresh: bool = False) -> dict:
        return await self._get(f"/url/{service}", url=url, refresh=str(refresh).lower())

    async def markdown(self, url: str, refresh: bool = False) -> str:
        return (await self.page(url, "md", refresh))["content"]

    async def raw(self, url: str, refresh: bool = False) -> str:
        return (await self.page(url, "raw", refresh))["content"]

    async def get_by_hash(self, domain: str, url_hash: str, service: str = "md") -> dict:
        return await self._get(f"/hash/{service}/{domain}/{url_hash}")

    async def list_tasks(self) -> list[dict]:
        return await self._get("/task/services")

    async def create_task(
        self, service: str, url: str, parameters: dict[str, Any] | None = None
    ) -> dict:
        return _parse(await self._http.post(f"/task/{service}", json=_task_body(url, parameters)))

    async def get_task(self, service: str, task_id: str) -> dict:
        return _parse_task(await self._http.get(f"/task/{service}/{task_id}"))

    async def wait_for_task(
        self, service: str, task_id: str, poll_interval: float = 1.0, timeout: float | None = 600
    ) -> dict:
        loop = asyncio.get_running_loop()
        deadline = None if timeout is None else loop.time() + timeout
        while True:
            status = await self.get_task(service, task_id)
            if status.get("status") in DONE_STATES:
                if status["status"] != "complete":
                    raise TaskFailedError(status)
                return status
            if deadline is not None and loop.time() >= deadline:
                raise TimeoutError(f"Task {task_id} did not finish within {timeout} seconds")
            await asyncio.sleep(poll_interval)

    async def run_task(
        self,
        service: str,
        url: str,
        parameters: dict[str, Any] | None = None,
        poll_interval: float = 1.0,
        timeout: float | None = 600,
    ) -> dict:
        task = await self.create_task(service, url, parameters)
        status = await self.wait_for_task(service, task["task_id"], poll_interval, timeout)
        return status["result"]

    async def crawl_markdown(
        self,
        service: str,
        url: str,
        parameters: dict[str, Any] | None = None,
        poll_interval: float = 1.0,
        timeout: float | None = 600,
    ) -> AsyncIterator[dict]:
        """Run a crawl, then yield each successfully cached Markdown page on demand."""
        result = await self.run_task(service, url, parameters, poll_interval, timeout)
        for domain, url_hash in _crawl_page_refs(service, url, result):
            yield await self.get_by_hash(domain, url_hash)
