"""Runs against a real mdcrawl server when MDCRAWL_TEST_URL is set."""

import os

import pytest

from mdcrawl_client import MdcrawlClient

SERVER = os.getenv("MDCRAWL_TEST_URL")
pytestmark = pytest.mark.skipif(not SERVER, reason="set MDCRAWL_TEST_URL to a running server")


def test_against_real_server():
    with MdcrawlClient(SERVER) as client:
        assert client.health()["status"] == "healthy"
        assert {s["name"] for s in client.list_services()} >= {"md", "raw"}
        page = client.page("https://example.com")
        assert "documentation examples" in page["content"]
        again = client.get_by_hash("example.com", page["url_hash"])
        assert again["content"] == page["content"]
