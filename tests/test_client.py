import json

import httpx
import pytest

from mdcrawl_client import (
    AsyncMdcrawlClient,
    MdcrawlClient,
    MdcrawlError,
    TaskFailedError,
    __version__,
)


class FakeServer:
    """Minimal stand-in for the mdcrawl API, used through httpx.MockTransport."""

    def __init__(self, task_states=("queued", "in_progress", "complete")):
        self.requests: list[httpx.Request] = []
        self.task_states = list(task_states)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if path == "/api/v1/health":
            return httpx.Response(200, json={"status": "healthy"})
        if path == "/api/v1/url/md":
            url = request.url.params["url"]
            if url.endswith("/missing"):
                return httpx.Response(502, json={"detail": f"HTTP 404 for {url}"})
            return httpx.Response(
                200, json={"service": "md", "url": url, "url_hash": "abc", "content": "# Hi\n"}
            )
        if path == "/api/v1/task/recursive_crawl" and request.method == "POST":
            body = json.loads(request.content)
            assert body["parameters"] == {"max_pages": 2}
            return httpx.Response(
                200, json={"task_id": "t1", "service": "recursive_crawl", "status": "queued"}
            )
        if path == "/api/v1/task/recursive_crawl/t1":
            state = self.task_states.pop(0)
            body = {"task_id": "t1", "service": "recursive_crawl", "status": state}
            if state == "complete":
                body["result"] = {"pages_crawled": 2}
            if state == "failed":
                body["error"] = "boom"
            return httpx.Response(200, json=body)
        if path.startswith("/api/v1/task/recursive_crawl/"):
            return httpx.Response(404, json={"status": "not_found"})
        return httpx.Response(404, json={"detail": "Not Found"})


@pytest.mark.parametrize(
    "base, expected",
    [
        ("http://localhost:8000", "http://localhost:8000/api/v1"),
        ("http://h:1/api/v1/", "http://h:1/api/v1"),
        ("https://mdcrawl.internal", "https://mdcrawl.internal/api/v1"),
    ],
)
def test_base_url_normalisation(base, expected):
    assert MdcrawlClient(base).base_url == expected


def test_base_url_from_env_and_default(monkeypatch):
    monkeypatch.delenv("MDCRAWL_URL", raising=False)
    assert MdcrawlClient().base_url == "http://localhost:8000/api/v1"
    monkeypatch.setenv("MDCRAWL_URL", "http://example.test:9000")
    assert MdcrawlClient().base_url == "http://example.test:9000/api/v1"


def test_invalid_base_url():
    with pytest.raises(ValueError):
        MdcrawlClient("not-a-url")


def test_api_key_header(monkeypatch):
    server = FakeServer()
    monkeypatch.setenv("MDCRAWL_API_KEY", "from-env")
    MdcrawlClient(transport=httpx.MockTransport(server)).health()
    assert server.requests[-1].headers["Authorization"] == "Bearer from-env"
    MdcrawlClient(api_key="explicit", transport=httpx.MockTransport(server)).health()
    assert server.requests[-1].headers["Authorization"] == "Bearer explicit"
    monkeypatch.delenv("MDCRAWL_API_KEY")
    MdcrawlClient(transport=httpx.MockTransport(server)).health()
    assert "Authorization" not in server.requests[-1].headers


def test_markdown_and_errors():
    server = FakeServer()
    with MdcrawlClient(transport=httpx.MockTransport(server)) as client:
        assert client.markdown("https://example.com/a?b=1", refresh=True) == "# Hi\n"
        params = server.requests[-1].url.params
        assert params["url"] == "https://example.com/a?b=1" and params["refresh"] == "true"
        with pytest.raises(MdcrawlError) as err:
            client.markdown("https://example.com/missing")
        assert err.value.status_code == 502 and "404" in str(err.value.detail)


def test_run_task_polls_until_complete():
    server = FakeServer()
    with MdcrawlClient(transport=httpx.MockTransport(server)) as client:
        result = client.run_task("recursive_crawl", "https://e.com", {"max_pages": 2}, 0.01)
    assert result == {"pages_crawled": 2}


def test_task_failure_and_timeout():
    client = MdcrawlClient(transport=httpx.MockTransport(FakeServer(["failed"])))
    with pytest.raises(TaskFailedError, match="boom"):
        client.wait_for_task("recursive_crawl", "t1", poll_interval=0.01)
    client = MdcrawlClient(transport=httpx.MockTransport(FakeServer(["queued"] * 100)))
    with pytest.raises(TimeoutError):
        client.wait_for_task("recursive_crawl", "t1", poll_interval=0.01, timeout=0.05)
    with pytest.raises(TaskFailedError):
        client.wait_for_task("recursive_crawl", "unknown", poll_interval=0.01)


async def test_async_client():
    server = FakeServer()
    async with AsyncMdcrawlClient(transport=httpx.MockTransport(server)) as client:
        assert (await client.health())["status"] == "healthy"
        assert await client.markdown("https://example.com") == "# Hi\n"
        result = await client.run_task("recursive_crawl", "https://e.com", {"max_pages": 2}, 0.01)
        assert result == {"pages_crawled": 2}
        with pytest.raises(MdcrawlError):
            await client.markdown("https://example.com/missing")


async def test_async_cancellation_does_not_touch_other_tasks():
    import asyncio

    other = asyncio.create_task(asyncio.sleep(0.2, result="still here"))
    client = AsyncMdcrawlClient(transport=httpx.MockTransport(FakeServer(["queued"] * 100)))
    waiter = asyncio.create_task(client.wait_for_task("recursive_crawl", "t1", poll_interval=0.01))
    await asyncio.sleep(0.05)
    waiter.cancel()
    with pytest.raises(asyncio.CancelledError):
        await waiter
    await client.close()
    assert await other == "still here"


@pytest.mark.parametrize("status_code", [400, 404])
async def test_async_http_error_details(status_code):
    detail = {"message": "Unable to retrieve page", "url": "https://example.com/missing"}

    def handler(request):
        assert request.url.path == "/api/v1/url/md"
        return httpx.Response(status_code, json={"detail": detail})

    async with AsyncMdcrawlClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(MdcrawlError) as error:
            await client.markdown("https://example.com/missing")

    assert error.value.status_code == status_code
    assert error.value.detail == detail


async def test_async_run_task_polls_until_complete():
    server = FakeServer(["queued", "in_progress", "complete"])
    async with AsyncMdcrawlClient(transport=httpx.MockTransport(server)) as client:
        result = await client.run_task("recursive_crawl", "https://e.com", {"max_pages": 2}, 0.01)

    assert result == {"pages_crawled": 2}
    assert not server.task_states
    assert [(request.method, request.url.path) for request in server.requests] == [
        ("POST", "/api/v1/task/recursive_crawl"),
        ("GET", "/api/v1/task/recursive_crawl/t1"),
        ("GET", "/api/v1/task/recursive_crawl/t1"),
        ("GET", "/api/v1/task/recursive_crawl/t1"),
    ]


async def test_async_failed_task_preserves_error():
    server = FakeServer(["in_progress", "failed"])
    async with AsyncMdcrawlClient(transport=httpx.MockTransport(server)) as client:
        with pytest.raises(TaskFailedError, match="boom") as error:
            await client.wait_for_task("recursive_crawl", "t1", poll_interval=0.01)

    assert error.value.status["status"] == "failed"
    assert error.value.status["error"] == "boom"
    assert error.value.detail == "boom"
    assert not server.task_states


async def test_async_wait_for_task_times_out():
    requests = []

    def handler(request):
        requests.append(request)
        assert request.url.path == "/api/v1/task/recursive_crawl/t1"
        return httpx.Response(200, json={"task_id": "t1", "status": "in_progress"})

    async with AsyncMdcrawlClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(TimeoutError, match="Task t1 did not finish"):
            await client.wait_for_task("recursive_crawl", "t1", timeout=0.05, poll_interval=0.01)

    assert requests


async def test_async_get_by_hash_requests_markdown_route():
    response = {"service": "md", "url_hash": "abc123", "content": "# Cached\n"}

    def handler(request):
        assert request.method == "GET"
        assert request.url.path == "/api/v1/hash/md/example.com/abc123"
        return httpx.Response(200, json=response)

    async with AsyncMdcrawlClient(transport=httpx.MockTransport(handler)) as client:
        result = await client.get_by_hash("example.com", "abc123")

    assert result == response


@pytest.mark.parametrize("headers", [None, {"user-agent": "custom-crawler/1", "X-Trace": "test"}])
def test_user_agent(headers):
    server = FakeServer()
    with MdcrawlClient(
        api_key="test-key", transport=httpx.MockTransport(server), headers=headers
    ) as client:
        client.health()
        expected = (
            f"mdcrawl-client/{__version__} (+https://github.com/Skelf-Research/mdcrawl-python)"
            if headers is None
            else "custom-crawler/1"
        )
        assert server.requests[-1].headers["User-Agent"] == expected
        assert server.requests[-1].headers["Accept"] == "application/json"
        assert server.requests[-1].headers["Authorization"] == "Bearer test-key"
        if headers:
            assert server.requests[-1].headers["X-Trace"] == "test"
        client._http.headers["User-Agent"] = "changed/1"
        client.health()
        assert server.requests[-1].headers["User-Agent"] == "changed/1"


@pytest.mark.parametrize("headers", [None, {"user-agent": "custom-crawler/1", "X-Trace": "test"}])
async def test_async_user_agent(headers):
    server = FakeServer()
    async with AsyncMdcrawlClient(
        api_key="test-key", transport=httpx.MockTransport(server), headers=headers
    ) as client:
        await client.health()
        expected = (
            f"mdcrawl-client/{__version__} (+https://github.com/Skelf-Research/mdcrawl-python)"
            if headers is None
            else "custom-crawler/1"
        )
        assert server.requests[-1].headers["User-Agent"] == expected
        assert server.requests[-1].headers["Accept"] == "application/json"
        assert server.requests[-1].headers["Authorization"] == "Bearer test-key"
        if headers:
            assert server.requests[-1].headers["X-Trace"] == "test"
        client._http.headers["User-Agent"] = "changed/1"
        await client.health()
        assert server.requests[-1].headers["User-Agent"] == "changed/1"


@pytest.mark.parametrize("body", ["<html>login</html>", "x" * 300])
def test_non_json_success_raises_client_error(body):
    transport = httpx.MockTransport(
        lambda request: httpx.Response(200, text=body, headers={"content-type": "text/html"})
    )
    with MdcrawlClient(transport=transport) as client:
        with pytest.raises(MdcrawlError) as error:
            client.markdown("https://example.com")
    assert error.value.status_code == 200
    assert error.value.detail == (
        f"Expected JSON from the mdcrawl API, got text/html: {body[:200]}"
    )


@pytest.mark.parametrize("body", ["<html>login</html>", "x" * 300])
async def test_async_non_json_success_raises_client_error(body):
    transport = httpx.MockTransport(
        lambda request: httpx.Response(200, text=body, headers={"content-type": "text/html"})
    )
    async with AsyncMdcrawlClient(transport=transport) as client:
        with pytest.raises(MdcrawlError) as error:
            await client.markdown("https://example.com")
    assert error.value.status_code == 200
    assert error.value.detail == (
        f"Expected JSON from the mdcrawl API, got text/html: {body[:200]}"
    )
