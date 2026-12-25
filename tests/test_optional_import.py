"""Base installs work without LangChain, even when the test runner has it."""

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
class NoLangChain(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname == "langchain_core" or fullname.startswith("langchain_core."):
            raise ModuleNotFoundError(fullname)
sys.meta_path.insert(0, NoLangChain())
import mdcrawl_client
assert not any(name.startswith("langchain_core") for name in sys.modules)
try:
    import mdcrawl_client.langchain
except ImportError as exc:
    assert "mdcrawl-client[langchain]" in str(exc)
else:
    raise AssertionError("expected actionable ImportError")
""",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
