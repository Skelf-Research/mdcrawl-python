"""Python client for a self-hosted mdcrawl server."""

from .client import (
    AsyncMdcrawlClient,
    MdcrawlClient,
    MdcrawlError,
    TaskFailedError,
)

__version__ = "0.2.0"

__all__ = [
    "AsyncMdcrawlClient",
    "MdcrawlClient",
    "MdcrawlError",
    "TaskFailedError",
    "__version__",
]
