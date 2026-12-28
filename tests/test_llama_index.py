import asyncio
import json
import logging

import httpx
import pytest

pytest.importorskip("llama_index.core")

from mdcrawl_client import AsyncMdcrawlClient, MdcrawlClient  # noqa: E402
from mdcrawl_client.llama_index import MdcrawlReader  # noqa: E402


class Server:
    """Offline mdcrawl stand-in recording every request it receives."""

    def __init__(self, fail_urls=()):
        self.requests = []
        self.fail_urls = set(fail_urls)

    def __call__(self, request):
        self.requests.append(request)
        path = request.url.path
        if path.endswith("/url/md"):
            url = request.url.params["url"]
            if url in self.fail_urls:
                return httpx.Response(502, json={"detail": "fetch failed"})
            return httpx.Response(200, json={"url": url, "url_hash": "abc", "content": "# Page"})
        if "/task/" in path and request.method == "POST":
            return httpx.Response(200, json={"task_id": "task-1", "status": "queued"})
        if "/task/" in path:
            return httpx.Response(
                200,
                json={
                    "status": "complete",
                    "result": {
                        "status": "complete",
                        "results": [
                            {
                                "status": "success",
                                "url": "https://example.com/a",
                                "url_hash": "hash-a",
                            },
                            {
                                "status": "success",
                                "url": "https://example.com/b",
                                "url_hash": "hash-b",
                            },
                        ],
                    },
                },
            )
        if "/hash/md/" in path:
            suffix = path.rsplit("-", 1)[-1]
            return httpx.Response(
                200,
                json={
                    "url": f"https://example.com/{suffix}",
                    "url_hash": path.rsplit("/", 1)[-1],
                    "content": f"# {suffix.upper()}",
                },
            )
        return httpx.Response(404, json={"detail": "not found"})


@pytest.fixture
def server(monkeypatch):
    monkeypatch.delenv("MDCRAWL_URL", raising=False)
    monkeypatch.delenv("MDCRAWL_API_KEY", raising=False)
    fake = Server()
    transport = httpx.MockTransport(fake)
    monkeypatch.setattr(
        "mdcrawl_client.llama_index.MdcrawlClient",
        lambda base_url, api_key: MdcrawlClient(base_url, api_key, transport=transport),
    )
    monkeypatch.setattr(
        "mdcrawl_client.llama_index.AsyncMdcrawlClient",
        lambda base_url, api_key: AsyncMdcrawlClient(base_url, api_key, transport=transport),
    )
    return fake


def test_page_mode_document_identity_and_metadata(server):
    reader = MdcrawlReader(base_url="https://mdcrawl.test", api_key="secret")
    documents = reader.load_data(["https://example.com/"])
    assert len(documents) == 1
    document = documents[0]
    assert document.text == "# Page"
    assert document.id_ == "abc"
    assert document.metadata == {"url": "https://example.com/", "url_hash": "abc"}
    request = server.requests[0]
    assert request.headers["authorization"] == "Bearer secret"
    assert request.url.path.endswith("/url/md")
    assert request.url.params["refresh"] == "false"


def test_api_key_not_serialized():
    reader = MdcrawlReader(api_key="secret")
    assert "api_key" not in reader.model_dump()
    assert reader.is_remote is True
    assert "secret" not in repr(reader)
    assert "secret" not in reader.model_dump_json()


def test_sitemap_crawl_fetches_stored_pages(server):
    reader = MdcrawlReader(
        base_url="https://mdcrawl.test", mode="sitemap", max_pages=2, refresh=True
    )
    documents = list(reader.lazy_load_data(["https://example.com/"]))
    assert [document.id_ for document in documents] == ["hash-a", "hash-b"]
    assert [document.text for document in documents] == ["# A", "# B"]
    task = server.requests[0]
    assert task.url.path.endswith("/task/sitemap_crawl")
    assert json.loads(task.content) == {
        "url": "https://example.com/",
        "parameters": {"refresh": True, "max_pages": 2},
    }
    assert server.requests[2].url.path.endswith("/hash/md/example.com/hash-a")
    assert server.requests[3].url.path.endswith("/hash/md/example.com/hash-b")


def test_failed_page_is_logged_and_skipped(server, caplog):
    server.fail_urls.add("https://example.com/bad")
    reader = MdcrawlReader(base_url="https://mdcrawl.test")
    with caplog.at_level(logging.WARNING, logger="mdcrawl_client.llama_index"):
        documents = reader.load_data(["https://example.com/bad", "https://example.com/good"])
    assert [document.metadata["url"] for document in documents] == ["https://example.com/good"]
    assert "https://example.com/bad" in caplog.text


def test_async_load_data(server):
    reader = MdcrawlReader(base_url="https://mdcrawl.test", mode="recursive")
    documents = asyncio.run(reader.aload_data(["https://example.com/"]))
    assert [document.id_ for document in documents] == ["hash-a", "hash-b"]
    assert server.requests[0].url.path.endswith("/task/recursive_crawl")


@pytest.mark.parametrize("urls", [[], ["ftp://example.com"], ["not a url"]])
def test_invalid_urls(urls):
    reader = MdcrawlReader()
    with pytest.raises(ValueError, match="urls"):
        list(reader.lazy_load_data(urls))


@pytest.mark.parametrize("kwargs", [{"mode": "crawl"}, {"max_pages": 0}, {"max_pages": True}])
def test_invalid_fields(kwargs):
    with pytest.raises(ValueError):
        MdcrawlReader(**kwargs)
