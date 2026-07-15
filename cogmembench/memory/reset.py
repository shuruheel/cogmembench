from __future__ import annotations

from typing import Any


def contamination_test(memory: Any) -> dict[str, Any]:
    memory.reset()
    if hasattr(memory, "write"):
        memory.write("observation", "COGMEMBENCH_SENTINEL_ALPHA", "reset-a")
    elif hasattr(memory, "add"):
        memory.add("COGMEMBENCH_SENTINEL_ALPHA", "reset-a")
    else:
        # Actual API: exercise the public capture tool.
        memory.execute_tool("mindgraph_capture", {"action": "observation", "label": "sentinel alpha", "summary": "COGMEMBENCH_SENTINEL_ALPHA"}, "reset-a")
    memory.reset()
    if hasattr(memory, "write"):
        memory.write("observation", "COGMEMBENCH_SENTINEL_BETA", "reset-b")
        hits = memory.retrieve("COGMEMBENCH_SENTINEL_ALPHA", 10)
    elif hasattr(memory, "add"):
        memory.add("COGMEMBENCH_SENTINEL_BETA", "reset-b")
        hits = memory.search("COGMEMBENCH_SENTINEL_ALPHA", 10)
    else:
        memory.execute_tool("mindgraph_capture", {"action": "observation", "label": "sentinel beta", "summary": "COGMEMBENCH_SENTINEL_BETA"}, "reset-b")
        hits = memory.retrieve("COGMEMBENCH_SENTINEL_ALPHA", 10)
    contaminated = any("SENTINEL_ALPHA" in str(hit) for hit in hits)
    memory.reset()
    return {"passed": not contaminated, "stale_hits": hits}
