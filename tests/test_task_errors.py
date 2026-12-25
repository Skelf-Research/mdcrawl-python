import httpx
import pytest

from mdcrawl_client import AsyncMdcrawlClient, MdcrawlClient, MdcrawlError, TaskFailedError


@pytest.mark.parametrize(
    "body", [{"detail": "Not Found"}, [], {"status": None}, "<html>Not Found</html>"]
)
def test_unrelated_404_stops_sync_polling(body):
    requests = []

    def handler(request):
        requests.append(request)
        return (
            httpx.Response(404, text=body)
            if isinstance(body, str)
            else httpx.Response(404, json=body)
        )

    with MdcrawlClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(MdcrawlError) as error:
            client.wait_for_task("recursive_crawl", "missing", poll_interval=0, timeout=0)
    assert error.value.status_code == 404
    assert len(requests) == 1


@pytest.mark.parametrize(
    "body", [{"detail": "Not Found"}, [], {"status": None}, "<html>Not Found</html>"]
)
async def test_unrelated_404_stops_async_polling(body):
    requests = []

    def handler(request):
        requests.append(request)
        return (
            httpx.Response(404, text=body)
            if isinstance(body, str)
            else httpx.Response(404, json=body)
        )

    async with AsyncMdcrawlClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(MdcrawlError) as error:
            await client.wait_for_task("recursive_crawl", "missing", poll_interval=0, timeout=0)
    assert error.value.status_code == 404
    assert len(requests) == 1


async def test_real_missing_task_preserves_task_failure():
    transport = httpx.MockTransport(
        lambda request: httpx.Response(404, json={"status": "not_found"})
    )
    async with AsyncMdcrawlClient(transport=transport) as client:
        assert await client.get_task("recursive_crawl", "missing") == {"status": "not_found"}
        with pytest.raises(TaskFailedError, match="not_found"):
            await client.wait_for_task("recursive_crawl", "missing", poll_interval=0, timeout=0)
