"""Standalone workflow artifact-store boundary tests."""

import pytest


def test_artifact_versions_are_append_only_and_owner_scoped(tmp_path):
    from deerflow_extension_workflows.store import Store

    store = Store(tmp_path / "workflows.sqlite")
    one = store.capture_artifact("alice", "workflow", "step", "report.pdf", b"original")
    two = store.capture_artifact("alice", "workflow", "step2", "report.pdf", b"edited")
    assert one["version"] != two["version"]
    assert store.artifact("alice", "workflow", one["version"])[1] == b"original"
    with pytest.raises(ValueError):
        store.artifact("bob", "workflow", one["version"])
    with pytest.raises(ValueError):
        store.capture_artifact("alice", "workflow", "step", "report.pdf", b"overwrite")
