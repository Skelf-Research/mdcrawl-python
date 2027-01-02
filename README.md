# mdcrawl-python

[![CI](https://github.com/Skelf-Research/mdcrawl-python/actions/workflows/ci.yml/badge.svg)](https://github.com/Skelf-Research/mdcrawl-python/actions/workflows/ci.yml) [![Release](https://img.shields.io/github/v/release/Skelf-Research/mdcrawl-python?sort=semver)](https://github.com/Skelf-Research/mdcrawl-python/releases) [![License](https://img.shields.io/github/license/Skelf-Research/mdcrawl-python)](LICENSE)

Python client for [mdcrawl](https://github.com/Skelf-Research/mdcrawl), a
self-hosted service that turns web pages into clean Markdown for LLMs. It has
a synchronous and an asynchronous client with the same methods. Its only
dependency is [httpx](https://www.python-httpx.org/).

This repository used to be the client for a hosted API. It now talks to an
mdcrawl server that you run yourself.

## Install

The package is not on PyPI. Install it from GitHub:

```bash
uv add "mdcrawl-client @ git+https://github.com/Skelf-Research/mdcrawl-python"
# or
pip install "git+https://github.com/Skelf-Research/mdcrawl-python"
```

You also need a running server. The quickest way:

```bash
git clone https://github.com/Skelf-Research/mdcrawl.git
cd mdcrawl && docker compose up -d --build   # API on http://localhost:8000
```

## Quick start

```python
from mdcrawl_client import MdcrawlClient

with MdcrawlClient("http://localhost:8000") as client:
    print(client.markdown("https://example.com"))

    result = client.run_task(
        "recursive_crawl",
        "https://docs.python.org/3/tutorial/",
        {"max_pages": 3},
    )
    for page in result["results"]:
        print(page["status"], page["url"])
```

Async:

```python
import asyncio
from mdcrawl_client import AsyncMdcrawlClient


async def main():
    async with AsyncMdcrawlClient() as client:
        print(await client.markdown("https://example.com"))


asyncio.run(main())
```

## Configuration

| Argument | Environment variable | Default |
| --- | --- | --- |
| `base_url` | `MDCRAWL_URL` | `http://localhost:8000` |
| `api_key` | `MDCRAWL_API_KEY` | none (only needed if the server sets `MDCRAWL_API_KEYS`) |
| `timeout` | | `60` seconds per request |

`base_url` can be the server root or the API root (`.../api/v1`); both work.

## API

Both clients have these methods. On the async client, use `async for` for
`crawl_markdown()` and `await` for the other methods:

| Method | Returns |
| --- | --- |
| `health()` | `{"status": "healthy", ...}` |
| `list_services()` | Page services (`md`, `raw`). |
| `page(url, service="md", refresh=False)` | `{"service", "url", "url_hash", "content"}` |
| `markdown(url, refresh=False)` | Markdown string. |
| `raw(url, refresh=False)` | HTML string. |
| `get_by_hash(domain, url_hash, service="md")` | A cached page, e.g. one stored by a crawl. |
| `list_tasks()` | Background tasks and their parameters. |
| `create_task(service, url, parameters=None)` | `{"task_id", "status_url", ...}` |
| `get_task(service, task_id)` | Task status, with `result` once complete. |
| `wait_for_task(service, task_id, poll_interval=1.0, timeout=600)` | Final status. |
| `run_task(service, url, parameters=None, ...)` | Creates, waits and returns the task `result`. |
| `crawl_markdown(service, url, parameters=None, ...)` | Runs a crawl, then yields each successful cached page, including its URL and Markdown content. |

```python
with MdcrawlClient() as client:
    for page in client.crawl_markdown("recursive_crawl", "https://example.com", {"max_pages": 3}):
        print(page["url"], page["content"])
```

Both `recursive_crawl` and `sitemap_crawl` are supported. Iteration waits for
the task to finish, skips individual failed result entries and fetches cached
pages one at a time, in result order. Stopping iteration avoids further
cache requests; it does not cancel the crawl.

Errors from the server raise `MdcrawlError` (with `status_code` and `detail`).
A task that ends as `failed` or `not_found` raises `TaskFailedError`; running
out of time raises `TimeoutError`.

Background tasks need the server's worker and Redis (both included in its
`docker compose` setup). See the server README for the task parameters.

## Use with LangChain

Install the optional integration (the base package does not import LangChain):

```bash
pip install "mdcrawl-client[langchain] @ git+https://github.com/Skelf-Research/mdcrawl-python"
```

```python
from mdcrawl_client.langchain import MdcrawlLoader

loader = MdcrawlLoader(
    ["https://example.com"],
    base_url="http://localhost:8000",
    refresh=False,
)
documents = loader.load()  # one Markdown Document per page
# documents[0].metadata: source, url_hash, loader="mdcrawl"

# Crawl each site's sitemap; use mode="recursive" to follow links instead.
site = MdcrawlLoader("https://example.com", mode="sitemap", max_pages=20)
for document in site.lazy_load():
    print(document.metadata["source"])
```

Crawl modes wait for the background task, then yield cached Markdown pages.
They require the server's Redis and worker. `max_pages` limits each crawl;
omitting it uses the server default. `refresh=True` asks the server to refetch.
By default failed pages or crawls are logged and skipped; set
`continue_on_failure=False` to raise the first error.

Async loading uses `AsyncMdcrawlClient`, including nonblocking task polling:

```python
# Inside an async function:
documents = await MdcrawlLoader("https://example.com").aload()
```

Pass `client=MdcrawlClient(...)` for a caller-managed synchronous client, or
`async_client=AsyncMdcrawlClient(...)` for async loading. Supply both if the
same loader needs both paths. A supplied client is never closed or recreated
by the loader, so its authentication, headers, timeout and transport stay in
use. Configure `base_url` and `api_key` on those clients, rather than on the
loader. Calling the other loading path without its matching supplied client
raises `ValueError`. Without supplied clients, the loader uses `base_url` and
`api_key` (or the usual environment defaults) and closes each client after
iteration. When stopping lazy iteration early, use `contextlib.closing` on
`lazy_load()` or `contextlib.aclosing` on `alazy_load()` to release it promptly.

For a retrieval pipeline, install `langchain-text-splitters` separately. This
illustrative function accepts your configured embeddings and uses LangChain's
in-memory vector store; running it loads pages and invokes those embeddings:

```python
from langchain_core.vectorstores import InMemoryVectorStore
from langchain_text_splitters import RecursiveCharacterTextSplitter


def build_index(embeddings):
    documents = MdcrawlLoader("https://example.com").load()
    splitter = RecursiveCharacterTextSplitter(chunk_size=1000, chunk_overlap=150)
    chunks = splitter.split_documents(documents)
    return InMemoryVectorStore.from_documents(chunks, embedding=embeddings)
```

## Use with LlamaIndex

With the `llama-index` extra, `MdcrawlReader` yields one LlamaIndex `Document`
per page for ingestion pipelines. Each document's `id_` is the page's stable
`url_hash`, and its metadata carries `url` and `url_hash`, so re-ingesting a
crawl updates documents in place instead of duplicating them:

```bash
pip install "mdcrawl-client[llama-index] @ git+https://github.com/Skelf-Research/mdcrawl-python"
```

```python
from llama_index.core import VectorStoreIndex

from mdcrawl_client.llama_index import MdcrawlReader

reader = MdcrawlReader(mode="sitemap", max_pages=50)
documents = reader.load_data(["https://docs.example.com/"])
index = VectorStoreIndex.from_documents(documents)
```

`mode` is `"page"` (default), `"sitemap"` or `"recursive"`; `base_url`,
`api_key` and `refresh` behave as above. `aload_data` is the async form, and
the API key is excluded from `model_dump()`.

## Development

```bash
uv run pytest
uv run --extra langchain --extra llama-index pytest  # exercise both loaders
MDCRAWL_TEST_URL=http://localhost:8000 uv run pytest   # also hit a real server
uv run ruff check . && uv run ruff format --check .
```

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Security issues: [SECURITY.md](SECURITY.md).

## License

MIT. See [LICENSE](LICENSE).

### Request headers

Both clients send `User-Agent: mdcrawl-client/<version>` by default. Pass
`headers={"User-Agent": "my-crawler/1.0"}` to either constructor to override it
or add custom request headers. Existing API-key and JSON Accept headers are
preserved unless explicitly overridden (header names are case-insensitive).
