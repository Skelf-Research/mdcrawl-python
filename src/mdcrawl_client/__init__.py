"""Python client for a self-hosted mdcrawl server."""

from ._version import __version__
from .client import (
    AsyncMdcrawlClient,
    MdcrawlClient,
    MdcrawlError,
    TaskFailedError,
)

__all__ = [
    "AsyncMdcrawlClient",
    "MdcrawlClient",
    "MdcrawlError",
    "TaskFailedError",
    "__version__",
]
