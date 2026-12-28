"""Base installs work without framework extras, even if the runner has them."""

import subprocess
import sys


def test_optional_framework_import():
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            """
import importlib.abc
import sys
class NoFrameworks(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        roots = ("langchain_core", "llama_index")
        if fullname in roots or fullname.startswith(tuple(root + "." for root in roots)):
            raise ModuleNotFoundError(fullname)
sys.meta_path.insert(0, NoFrameworks())
import mdcrawl_client
assert not any(
    name == root or name.startswith(root + ".")
    for root in ("langchain_core", "llama_index")
    for name in sys.modules
)
for module, extra in (
    ("mdcrawl_client.langchain", "mdcrawl-client[langchain]"),
    ("mdcrawl_client.llama_index", "mdcrawl-client[llama-index]"),
):
    try:
        __import__(module)
    except ImportError as exc:
        assert extra in str(exc), str(exc)
    else:
        raise AssertionError(f"expected actionable ImportError for {module}")
""",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
