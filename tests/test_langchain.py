"""Optional integration tests: real LangChain classes, offline HTTP transport."""

import asyncio
import json
from contextlib import aclosing, closing

import httpx
import pytest

pytest.importorskip("langchain_core")

from langchain_core.document_loaders import BaseLoader
from langchain_core.documents import Document

from mdcrawl_client import AsyncMdcrawlClient, MdcrawlClient, MdcrawlError, TaskFailedError
from mdcrawl_client.langchain import MdcrawlLoader

URL = "https://docs.example.test:8443/start"


class Server:
    def __init__(self, *, entries=None, result_error=False, task_failure=False):
        self.requests = []
        self.entries = (
            entries
            if entries is not None
            else [
                {"url": URL, "url_hash": "a", "status": "success"},
                {"url": "https://other.test/page", "url_hash": "b", "status": "success"},
            ]
        )
        self.result_error = result_error
        self.task_failure = task_failure
        self.polls = 0

    def __call__(self, request):
        self.requests.append(request)
        path = request.url.path
        if path == "/api/v1/url/md":
            url = request.url.params["url"]
            if url.endswith("/bad"):
                return httpx.Response(502, json={"detail": "fetch failed"})
            return httpx.Response(200, json={"url": url, "url_hash": "a", "content": "# Page"})
        if request.method == "POST":
            return httpx.Response(200, json={"task_id": "t1", "status": "queued"})
        if "/task/" in path:
            self.polls += 1
            if self.task_failure:
                return httpx.Response(200, json={"status": "failed", "error": "worker failed"})
            if self.polls == 1:
                return httpx.Response(200, json={"status": "in_progress"})
            result = {"results": self.entries}
            if self.result_error:
                result = {"status": "error", "error": "No sitemap found", "start_url": URL}
            return httpx.Response(200, json={"status": "complete", "result": result})
        if path.startswith("/api/v1/hash/md/docs.example.test:8443/"):
            key = path.rsplit("/", 1)[1]
            if key == "missing":
                return httpx.Response(404, json={"detail": "cache missing"})
            url = next(page["url"] for page in self.entries if page.get("url_hash") == key)
            return httpx.Response(200, json={"url": url, "url_hash": key, "content": f"# {key}"})
        pytest.fail(f"Unexpected request: {request.method} {request.url}")


def test_page_documents_and_caller_ownership():
    server = Server()
    with MdcrawlClient(
        "http://private.test", api_key="secret", transport=httpx.MockTransport(server)
    ) as client:
        loader = MdcrawlLoader([URL, URL + "/second"], client=client, refresh=True)
        assert isinstance(loader, BaseLoader)
        docs = loader.load()
        assert all(isinstance(doc, Document) for doc in docs)
        assert [doc.page_content for doc in docs] == ["# Page", "# Page"]
        assert docs[0].metadata == {"source": URL, "url_hash": "a", "loader": "mdcrawl"}
        assert docs[1].metadata["source"] == URL + "/second"
        assert all(r.url.params["refresh"] == "true" for r in server.requests)
        assert all(r.headers["Authorization"] == "Bearer secret" for r in server.requests)
        assert all(r.url.host == "private.test" for r in server.requests)
        assert not client._http.is_closed


@pytest.mark.parametrize("mode", ["sitemap", "recursive"])
def test_crawl_polls_and_reads_cache(mode, monkeypatch):
    monkeypatch.setattr("mdcrawl_client.client.time.sleep", lambda _: None)
    server = Server()
    with MdcrawlClient(transport=httpx.MockTransport(server)) as client:
        docs = MdcrawlLoader(URL, client=client, mode=mode, max_pages=2, refresh=True).load()
    assert [doc.metadata["source"] for doc in docs] == [URL, "https://other.test/page"]
    assert [doc.page_content for doc in docs] == ["# a", "# b"]
    assert server.requests[0].url.path == f"/api/v1/task/{mode}_crawl"
    assert json.loads(server.requests[0].content) == {
        "url": URL,
        "parameters": {"max_pages": 2, "refresh": True},
    }
    assert server.polls == 2
    assert [r.url.path for r in server.requests[-2:]] == [
        "/api/v1/hash/md/docs.example.test:8443/a",
        "/api/v1/hash/md/docs.example.test:8443/b",
    ]


@pytest.mark.parametrize("strict", [False, True])
def test_page_failure(strict, caplog):
    with MdcrawlClient(transport=httpx.MockTransport(Server())) as client:
        loader = MdcrawlLoader([URL + "/bad", URL], client=client, continue_on_failure=not strict)
        if strict:
            with pytest.raises(MdcrawlError, match="fetch failed"):
                loader.load()
        else:
            assert len(loader.load()) == 1
            assert "fetch failed" in caplog.text


@pytest.mark.parametrize("failure", ["entry", "cache", "result", "task"])
@pytest.mark.parametrize("strict", [False, True])
def test_crawl_failures(failure, strict, monkeypatch, caplog):
    monkeypatch.setattr("mdcrawl_client.client.time.sleep", lambda _: None)
    entries = [{"url": URL + "/bad", "status": "error", "error": "fetch failed"}]
    if failure == "cache":
        entries = [{"url": URL + "/bad", "status": "success", "url_hash": "missing"}]
    entries.append({"url": URL, "status": "success", "url_hash": "a"})
    server = Server(
        entries=entries, result_error=failure == "result", task_failure=failure == "task"
    )
    with MdcrawlClient(transport=httpx.MockTransport(server)) as client:
        loader = MdcrawlLoader(URL, client=client, mode="sitemap", continue_on_failure=not strict)
        if strict:
            with pytest.raises(TaskFailedError if failure == "task" else MdcrawlError):
                loader.load()
        else:
            assert len(loader.load()) == (1 if failure in ("entry", "cache") else 0)
            assert "failed to load" in caplog.text


@pytest.mark.parametrize("mode", ["page", "sitemap", "recursive"])
async def test_async_uses_async_transport_and_yields_to_loop(mode):
    server = Server()
    entered = asyncio.Event()
    release = asyncio.Event()

    async def handle(request):
        entered.set()
        await release.wait()
        return server(request)

    async with AsyncMdcrawlClient(
        "https://private.test", api_key="secret", transport=httpx.MockTransport(handle)
    ) as client:
        loader = MdcrawlLoader(URL, async_client=client, mode=mode, max_pages=2, refresh=True)
        task = asyncio.create_task(loader.aload())
        await asyncio.wait_for(entered.wait(), 1)
        assert not task.done()
        release.set()
        docs = await task
        assert [doc.page_content for doc in docs] == (
            ["# Page"] if mode == "page" else ["# a", "# b"]
        )
        assert docs[0].metadata == {"source": URL, "url_hash": "a", "loader": "mdcrawl"}
        assert all(r.url.host == "private.test" for r in server.requests)
        assert all(r.headers["Authorization"] == "Bearer secret" for r in server.requests)
        if mode != "page":
            assert json.loads(server.requests[0].content)["parameters"] == {
                "max_pages": 2,
                "refresh": True,
            }
        else:
            assert server.requests[0].url.params["refresh"] == "true"
        assert not client._http.is_closed


@pytest.mark.parametrize("mode", ["page", "sitemap"])
@pytest.mark.parametrize("strict", [False, True])
async def test_async_failures(mode, strict):
    server = Server(entries=[{"url": URL, "status": "error", "error": "fetch failed"}])
    # Complete immediately; polling itself is exercised above.
    server.polls = 1
    async with AsyncMdcrawlClient(transport=httpx.MockTransport(server)) as client:
        loader = MdcrawlLoader(
            URL + "/bad", async_client=client, mode=mode, continue_on_failure=not strict
        )
        if strict:
            with pytest.raises(MdcrawlError):
                await loader.aload()
        else:
            assert await loader.aload() == []


@pytest.mark.parametrize("ending", ["exhaust", "partial", "error"])
def test_owned_sync_client_closed(ending, monkeypatch):
    client = MdcrawlClient(transport=httpx.MockTransport(Server()))

    def create(base_url, api_key):
        assert (base_url, api_key) == ("http://custom.test", "key")
        return client

    monkeypatch.setattr("mdcrawl_client.langchain.MdcrawlClient", create)
    loader = MdcrawlLoader(
        [URL + "/bad"] if ending == "error" else [URL, URL],
        base_url="http://custom.test",
        api_key="key",
        continue_on_failure=False,
    )
    if ending == "error":
        with pytest.raises(MdcrawlError):
            loader.load()
    elif ending == "partial":
        with closing(loader.lazy_load()) as pages:
            next(pages)
            assert not client._http.is_closed
    else:
        loader.load()
    assert client._http.is_closed


@pytest.mark.parametrize("ending", ["exhaust", "partial", "error", "cancel"])
async def test_owned_async_client_closed(ending, monkeypatch):
    entered = asyncio.Event()

    async def handle(request):
        if ending == "cancel":
            entered.set()
            await asyncio.Event().wait()
        return Server()(request)

    client = AsyncMdcrawlClient(transport=httpx.MockTransport(handle))
    monkeypatch.setattr("mdcrawl_client.langchain.AsyncMdcrawlClient", lambda *args: client)
    loader = MdcrawlLoader(
        [URL + "/bad"] if ending == "error" else [URL, URL], continue_on_failure=False
    )
    if ending == "error":
        with pytest.raises(MdcrawlError):
            await loader.aload()
    elif ending == "partial":
        async with aclosing(loader.alazy_load()) as pages:
            await anext(pages)
            assert not client._http.is_closed
    elif ending == "cancel":
        task = asyncio.create_task(loader.aload())
        await entered.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    else:
        await loader.aload()
    assert client._http.is_closed


async def test_injected_client_cannot_be_recreated_for_other_path():
    with MdcrawlClient(transport=httpx.MockTransport(Server())) as client:
        with pytest.raises(ValueError, match="requires async_client"):
            await MdcrawlLoader(URL, client=client).aload()
    async with AsyncMdcrawlClient(transport=httpx.MockTransport(Server())) as client:
        with pytest.raises(ValueError, match="requires client"):
            MdcrawlLoader(URL, async_client=client).load()
        with pytest.raises(ValueError, match="configure"):
            MdcrawlLoader(URL, async_client=client, base_url="http://other.test")


@pytest.mark.parametrize(
    "kwargs",
    [
        {"urls": []},
        {"urls": "bad"},
        {"urls": [URL, None]},
        {"urls": None},
        {"urls": URL, "mode": "wrong"},
        {"urls": URL, "max_pages": 0},
        {"urls": URL, "max_pages": True},
        {"urls": URL, "max_pages": 1.5},
    ],
)
def test_invalid_arguments(kwargs):
    with pytest.raises(ValueError):
        MdcrawlLoader(**kwargs)


def test_crawl_keeps_server_default_limit():
    server = Server()
    server.polls = 1
    with MdcrawlClient(transport=httpx.MockTransport(server)) as client:
        MdcrawlLoader(URL, client=client, mode="recursive").load()
    assert json.loads(server.requests[0].content)["parameters"] == {"refresh": False}


async def test_both_supplied_clients_survive_partial_iteration():
    with MdcrawlClient(transport=httpx.MockTransport(Server())) as sync_client:
        async with AsyncMdcrawlClient(transport=httpx.MockTransport(Server())) as async_client:
            loader = MdcrawlLoader([URL, URL], client=sync_client, async_client=async_client)
            with closing(loader.lazy_load()) as pages:
                next(pages)
            async with aclosing(loader.alazy_load()) as pages:
                await anext(pages)
            assert not sync_client._http.is_closed
            assert not async_client._http.is_closed
