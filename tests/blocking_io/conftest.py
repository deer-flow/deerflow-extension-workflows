"""Run extension blocking-I/O tests under the strict detector."""

from contextlib import contextmanager
from pathlib import Path

import pytest
from blockbuster import BlockBuster, BlockBusterFunction

ROOT = Path(__file__).resolve().parent
MODULES = ["app", "deerflow", "deerflow_extension_workflows"]


@contextmanager
def detect_blocking_io():
    detector = BlockBuster(scanned_modules=MODULES)
    detector.functions["socket.getaddrinfo"] = BlockBusterFunction(None, "socket.getaddrinfo", scanned_modules=MODULES)
    detector.activate()
    try:
        yield
    finally:
        detector.deactivate()


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_protocol(item):
    if not Path(item.path).is_relative_to(ROOT):
        yield
        return
    with detect_blocking_io():
        yield
