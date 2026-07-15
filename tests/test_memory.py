from __future__ import annotations

from cogmembench.memory import FlatMemoryStore, MindGraphHTTPMemory, ReferenceCognitiveMemory
from cogmembench.memory.reset import contamination_test


def test_flat_bm25_prefers_matching_record():
    store = FlatMemoryStore()
    store.add("prefers trains and avoids red eyes", "s1")
    store.add("unrelated weather note", "s1")
    hits = store.search("train preference red eyes", 1)
    assert hits and "trains" in hits[0]["text"]


def test_reference_reset_has_no_stale_retrieval():
    result = contamination_test(ReferenceCognitiveMemory())
    assert result["passed"]
    assert "SENTINEL_ALPHA" not in str(result["stale_hits"])


def test_supersession_is_observable():
    store = ReferenceCognitiveMemory()
    first = store.write("preference", "prefer train", "s1")
    second = store.write("preference", "Correction: prefer bus; supersedes train", "s2")
    snapshot = store.snapshot()
    assert first.superseded_by == second.uid
    assert any(edge["edge_type"] == "Supersedes" for edge in snapshot["edges"])


def test_http_snapshot_captures_edges():
    memory = MindGraphHTTPMemory("http://example.test", backend_label="mindgraph-local")
    calls = []

    def request(method, path, body=None):
        calls.append((method, path, body))
        if path == "/stats":
            return {"total_nodes": 2, "total_edges": 1}
        if path.startswith("/nodes"):
            return {"items": [{"uid": "a"}, {"uid": "b"}]}
        return [{"uid": "e", "from_uid": "a", "to_uid": "b", "edge_type": "Supports"}]

    memory._request = request  # type: ignore[method-assign]
    snapshot = memory.snapshot()
    assert snapshot["edges"][0]["edge_type"] == "Supports"
    assert ("POST", "/edges/batch", {"uids": ["a", "b"]}) in calls
