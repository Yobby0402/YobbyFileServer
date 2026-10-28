"""Keep collection-time manager initialization away from local business data."""
from scripts.isolated_runtime import isolated_runtime

_runtime = isolated_runtime()
_runtime.__enter__()


def pytest_unconfigure(config):
    _runtime.__exit__(None, None, None)
