"""Read tools for the ``automatic-active`` diagnostic cell.

The substrate captures on its own, as in ``automatic-passive``. The tested agent then reads
memory over several steps instead of receiving one prefetched context. Three rules keep the
cell comparable with the passive one:

- The agent has read tools only. Nothing it does changes the substrate.
- Every read of a checkpoint draws on one token budget: the budget a passive read spends in a
  single call. A gain therefore cannot come from reading more. Only evidence text is counted,
  as in the passive cell, whose framing line is not counted either.
- The harness never lets the budget be exceeded: a result longer than its limit is cut to the
  limit and marked, and once the budget is spent the model is asked to answer.

``memory_search`` is the benchmark-standard tool and works on every adapter through
``retrieve``. An adapter may offer more tools of its own by implementing
:class:`NativeReadTools`; the cell then reports which tools the agent had.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

from ..substrate import RetrievalBudget, SubstrateAdapter, render_retrieved_artifact
from ..telemetry.tokens import count_tokens, truncate_tokens

MEMORY_SEARCH = "memory_search"
# A read smaller than this cannot hold one evidence line; the budget counts as spent below it.
MIN_READ_TOKENS = 16
# A call that names no size gets this share of the checkpoint's budget, so that a first search
# cannot spend everything and leave nothing for a follow-up.
DEFAULT_SHARE = 3

MEMORY_SEARCH_TOOL: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": MEMORY_SEARCH,
        "description": (
            "Search persistent memory and return the most relevant stored evidence. "
            "Search again with names or identifiers found in earlier results when the "
            "first results do not answer the question."
        ),
        "parameters": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "query": {"type": "string"},
                "max_tokens": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "Size of this read. Defaults to a third of the read budget.",
                },
            },
            "required": ["query"],
        },
    },
}

CLOSING_NOTE = (
    "Your memory reads for this question are listed below. No further reads are possible. "
    "Answer now with the requested JSON only."
)


def render_reads(exchange: list[tuple[str, dict[str, Any], str]]) -> str:
    """The reads of a checkpoint as plain text, for the closing call.

    The closing call offers no tools. Providers differ on whether a request may carry tool
    messages without a tool list, so the exchange is restated as text instead.
    """
    import json

    lines = [CLOSING_NOTE]
    for index, (name, arguments, observation) in enumerate(exchange, start=1):
        lines.append(f"\n({index}) {name} {json.dumps(arguments, sort_keys=True)}\n{observation}")
    return "\n".join(lines)


READ_AGENT_NOTE = (
    "You can read persistent memory with the tools provided before you answer. "
    "Read budget for this question: {budget} tokens across all tool calls. "
    "Tool steps available: {steps}. Stop reading when you have what the question needs, "
    "then return the requested JSON only."
)


@dataclass(frozen=True)
class ReadToolResult:
    """What a native read tool returns: the evidence text and whether it was cut short."""

    text: str
    truncated: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)


@runtime_checkable
class NativeReadTools(Protocol):
    """Optional adapter surface: read tools beyond ``memory_search``.

    ``read_tools`` returns tool specifications in the provider's function format.
    ``call_read_tool`` must not change the substrate and must keep its text within
    ``max_tokens`` of the benchmark counter; the harness cuts and marks a longer result.
    """

    def read_tools(self) -> list[dict[str, Any]]: ...

    def call_read_tool(
        self,
        name: str,
        arguments: dict[str, Any],
        *,
        max_tokens: int,
        logical_time: int,
        valid_at: int | None,
        known_at: int | None,
    ) -> ReadToolResult: ...


class ReadSession:
    """One checkpoint's reads: the tool set, the shared budget and the record of moves."""

    def __init__(
        self,
        adapter: SubstrateAdapter,
        *,
        budget_tokens: int,
        retrieval_k: int,
        logical_time: int,
        valid_at: int | None = None,
        known_at: int | None = None,
        allowed: frozenset[str] | None = None,
    ) -> None:
        if budget_tokens <= 0:
            raise ValueError("budget_tokens must be positive")
        self.adapter = adapter
        self.budget_tokens = int(budget_tokens)
        self.retrieval_k = retrieval_k
        self.logical_time = logical_time
        self.valid_at = valid_at
        self.known_at = known_at
        self.used = 0
        self.moves: list[dict[str, Any]] = []
        self.texts: list[str] = []
        self.items: list[dict[str, Any]] = []
        specs = [MEMORY_SEARCH_TOOL]
        if isinstance(adapter, NativeReadTools):
            specs.extend(adapter.read_tools())
        names = [spec["function"]["name"] for spec in specs]
        if len(set(names)) != len(names):
            raise ValueError(f"read tool names must be distinct: {names}")
        if allowed is not None:
            unknown = sorted(allowed - set(names))
            if unknown:
                raise ValueError(f"read tools not offered by this adapter: {unknown}")
            specs = [spec for spec in specs if spec["function"]["name"] in allowed]
        if not specs:
            raise ValueError("a read agent needs at least one read tool")
        self.tools = specs
        self.tool_names = tuple(spec["function"]["name"] for spec in specs)
        begin = getattr(adapter, "begin_read_checkpoint", None)
        if callable(begin):
            begin()

    @property
    def remaining(self) -> int:
        return self.budget_tokens - self.used

    @property
    def exhausted(self) -> bool:
        return self.remaining < MIN_READ_TOKENS

    def _status(self) -> str:
        return f"[read budget: {max(self.remaining, 0)} of {self.budget_tokens} tokens left]"

    def _limit(self, arguments: dict[str, Any]) -> int:
        requested = arguments.get("max_tokens")
        if isinstance(requested, bool) or not isinstance(requested, int) or requested <= 0:
            requested = max(self.budget_tokens // DEFAULT_SHARE, MIN_READ_TOKENS)
        return min(requested, self.remaining)

    def call(self, name: str, arguments: dict[str, Any]) -> str:
        """Run one tool call and return the text the model sees."""
        started = time.perf_counter()
        move: dict[str, Any] = {"tool": name, "arguments": dict(arguments), "tokens": 0}
        self.moves.append(move)

        def finish(message: str, **fields: Any) -> str:
            move.update(fields)
            move["wall_ms"] = (time.perf_counter() - started) * 1000
            return message

        if name not in self.tool_names:
            return finish(f"Unknown tool: {name}.", error="unknown_tool")
        if self.exhausted:
            return finish(
                "The read budget for this question is spent. Answer now.",
                error="budget_exhausted",
            )
        limit = self._limit(arguments)
        move["limit"] = limit
        if name == MEMORY_SEARCH:
            query = arguments.get("query")
            if not isinstance(query, str) or not query.strip():
                return finish("memory_search needs a non-empty query.", error="bad_arguments")
            if getattr(self.adapter, "handles_memory_search", False) and isinstance(
                self.adapter, NativeReadTools
            ):
                native = self.adapter.call_read_tool(
                    MEMORY_SEARCH,
                    dict(arguments),
                    max_tokens=limit,
                    logical_time=self.logical_time,
                    valid_at=self.valid_at,
                    known_at=self.known_at,
                )
                text = native.text
                truncated = bool(native.truncated)
                meta = dict(native.metadata)
                if "read_path" in meta:
                    move["read_path"] = meta["read_path"]
                rows = (
                    [
                        {
                            "artifact_id": f"{name}:{len(self.moves)}",
                            "content": text,
                            "score": 1.0,
                            "metadata": meta,
                        }
                    ]
                    if text
                    else []
                )
            else:
                result = self.adapter.retrieve(
                    query,
                    RetrievalBudget(self.retrieval_k, max_context_tokens=limit),
                    self.logical_time,
                    valid_at=self.valid_at,
                    known_at=self.known_at,
                )
                representation = self.adapter.capability_manifest().retrieval_representation
                rows = [
                    {
                        "artifact_id": item.artifact.artifact_id,
                        "content": render_retrieved_artifact(item.artifact, representation),
                        "score": item.score,
                        "metadata": item.metadata,
                    }
                    for item in result.items
                ]
                text = "\n".join(str(row["content"]) for row in rows)
                truncated = bool(result.truncated)
                # An adapter may render differently by read size (MindGraph: a framed block, or
                # item lines below the server's minimum). Keep which one served this move.
                paths = sorted({str(row["metadata"]["read_path"]) for row in rows
                                if isinstance(row["metadata"], dict) and "read_path" in row["metadata"]})
                if paths:
                    move["read_path"] = paths[0] if len(paths) == 1 else paths
        else:
            native = self.adapter.call_read_tool(  # type: ignore[attr-defined]
                name,
                dict(arguments),
                max_tokens=limit,
                logical_time=self.logical_time,
                valid_at=self.valid_at,
                known_at=self.known_at,
            )
            text = native.text
            truncated = bool(native.truncated)
            meta = dict(native.metadata)
            if "read_path" in meta:
                move["read_path"] = meta["read_path"]
            rows = [{"artifact_id": f"{name}:{len(self.moves)}", "content": text,
                     "score": 1.0, "metadata": meta}] if text else []
        overran = count_tokens(text) > limit
        if overran:
            # The adapter did not keep its own limit. The budget is the harness's to keep.
            text = truncate_tokens(text, limit)
            truncated = True
            cut_meta = dict(rows[0]["metadata"]) if rows and isinstance(rows[0].get("metadata"), dict) else {}
            if "read_path" in move and "read_path" not in cut_meta:
                cut_meta["read_path"] = move["read_path"]
            rows = [{"artifact_id": f"{name}:{len(self.moves)}:cut", "content": text,
                     "score": 1.0, "metadata": {**cut_meta, "cut_by_harness": True}}]
        tokens = count_tokens(text)
        self.used += tokens
        if text:
            self.texts.append(text)
            self.items.extend(rows)
        body = text if text else "Nothing found."
        return finish(
            f"{body}\n\n{self._status()}",
            tokens=tokens,
            truncated=truncated,
            overran_limit=overran,
            items=len(rows) if text else 0,
        )

    def prefetch(
        self,
        name: str,
        arguments: dict[str, Any],
        *,
        max_tokens: int | None = None,
    ) -> str:
        """Run one native read before the model's first call, charged to the same budget."""
        if not isinstance(self.adapter, NativeReadTools):
            raise ValueError("prefetch requires an adapter implementing NativeReadTools")
        started = time.perf_counter()
        limit = min(
            max_tokens if max_tokens is not None and max_tokens > 0 else self._limit(arguments),
            self.remaining,
        )
        move: dict[str, Any] = {
            "tool": name,
            "arguments": dict(arguments),
            "prefetched": True,
            "limit": limit,
            "tokens": 0,
        }
        self.moves.append(move)
        native = self.adapter.call_read_tool(
            name,
            dict(arguments),
            max_tokens=limit,
            logical_time=self.logical_time,
            valid_at=self.valid_at,
            known_at=self.known_at,
        )
        text = native.text
        truncated = bool(native.truncated)
        meta = dict(native.metadata)
        if "read_path" in meta:
            move["read_path"] = meta["read_path"]
        rows = (
            [
                {
                    "artifact_id": f"{name}:prefetch:{len(self.moves)}",
                    "content": text,
                    "score": 1.0,
                    "metadata": meta,
                }
            ]
            if text
            else []
        )
        overran = count_tokens(text) > limit
        if overran:
            text = truncate_tokens(text, limit)
            truncated = True
            rows = [
                {
                    "artifact_id": f"{name}:prefetch:{len(self.moves)}:cut",
                    "content": text,
                    "score": 1.0,
                    "metadata": {**meta, "cut_by_harness": True},
                }
            ]
        tokens = count_tokens(text)
        self.used += tokens
        if text:
            self.texts.append(text)
            self.items.extend(rows)
        move.update(
            tokens=tokens,
            truncated=truncated,
            overran_limit=overran,
            items=len(rows) if text else 0,
            wall_ms=(time.perf_counter() - started) * 1000,
        )
        body = text if text else "Nothing found."
        return f"{body}\n\n{self._status()}"

    def record(self, *, model_calls: int, forced_answer: bool) -> dict[str, Any]:
        """The checkpoint's retrieval record, in the shape the passive cell writes."""
        context = "\n".join(self.texts)
        # The same evidence read twice was paid for twice and stays in the context, but it is
        # one item: precision over items must not count the copy.
        seen: set[str] = set()
        items = []
        for row in self.items:
            content = str(row["content"])
            if content not in seen:
                seen.add(content)
                items.append(row)
        return {
            "artifact_ids": [row["artifact_id"] for row in items],
            "items": items,
            "duplicate_items_removed": len(self.items) - len(items),
            "context": context,
            "context_tokens": count_tokens(context),
            "budget_tokens": self.budget_tokens,
            "within_budget": count_tokens(context) <= self.budget_tokens,
            "tools": list(self.tool_names),
            "moves": self.moves,
            "model_calls": model_calls,
            "forced_answer": forced_answer,
            "budget_exhausted": self.exhausted,
        }
