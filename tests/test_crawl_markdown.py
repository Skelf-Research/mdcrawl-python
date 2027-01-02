import json

import httpx
import pytest

from mdcrawl_client import AsyncMdcrawlClient, MdcrawlClient, MdcrawlError

SEED = "https://docs.example.test:8443/start"
FIRST = "https://docs.example.test:8443/first"
SECOND = "https://other.example.test/next"


class CrawlAPI:
    def __init__(self, service, result=None):
        self.service = service
        self.result = (
            result
            if result is not None
            else {
                "start_url": SEED,
                "results": [
                    {"url": FIRST, "url_hash": "aaa", "status": "success"},
                    {"url": f"{SEED}/gone", "status": "error", "error": "gone"},
                    {"url": SECOND, "url_hash": "bbb", "status": "success"},
                ],
            }
        )
        self.paths = []

    def __call__(self, request):
        path = request.url.path.removeprefix("/api/v1")
        self.paths.append(path)
        if request.method == "POST":
            assert path == f"/task/{self.service}"
            assert json.loads(request.content) == {"url": SEED, "parameters": {"max_pages": 3}}
            return httpx.Response(200, json={"task_id": "abc"})
        if path == f"/task/{self.service}/abc":
            return httpx.Response(200, json={"status": "complete", "result": self.result})
        domain = "docs.example.test:8443"
        second_domain = domain if self.service == "sitemap_crawl" else "other.example.test"
        pages = {
            f"/hash/md/{domain}/aaa": (FIRST, "aaa", "# First"),
            f"/hash/md/{second_domain}/bbb": (SECOND, "bbb", "# Second"),
        }
        if path in pages:
            url, url_hash, content = pages[path]
            return httpx.Response(200, json={"url": url, "url_hash": url_hash, "content": content})
        raise AssertionError(f"Unexpected request: {request.method} {path}")


@pytest.mark.parametrize("service", ["recursive_crawl", "sitemap_crawl"])
def test_crawl_markdown_fetches_only_consumed_successful_pages(service):
    api = CrawlAPI(service)
    with MdcrawlClient(transport=httpx.MockTransport(api)) as client:
        pages = client.crawl_markdown(service, SEED, {"max_pages": 3})
        assert api.paths == []
        assert next(pages) == {"url": FIRST, "url_hash": "aaa", "content": "# First"}
        assert len(api.paths) == 3
        assert list(pages) == [{"url": SECOND, "url_hash": "bbb", "content": "# Second"}]
        assert len(api.paths) == 4


@pytest.mark.parametrize("service", ["recursive_crawl", "sitemap_crawl"])
async def test_async_crawl_markdown_is_an_async_iterator(service):
    api = CrawlAPI(service)
    async with AsyncMdcrawlClient(transport=httpx.MockTransport(api)) as client:
        pages = client.crawl_markdown(service, SEED, {"max_pages": 3})
        assert api.paths == []
        assert await anext(pages) == {"url": FIRST, "url_hash": "aaa", "content": "# First"}
        assert len(api.paths) == 3
        assert [p async for p in pages] == [
            {"url": SECOND, "url_hash": "bbb", "content": "# Second"}
        ]
        assert len(api.paths) == 4


def test_empty_and_failed_crawls_do_not_fetch_pages():
    for result in ({"results": []}, {"status": "error", "error": "No sitemap found"}):
        api = CrawlAPI("sitemap_crawl", result=result)
        with MdcrawlClient(transport=httpx.MockTransport(api)) as client:
            pages = client.crawl_markdown("sitemap_crawl", SEED, {"max_pages": 3})
            if "results" in result:
                assert list(pages) == []
            else:
                with pytest.raises(MdcrawlError, match="No sitemap found"):
                    list(pages)
        assert len(api.paths) == 2
