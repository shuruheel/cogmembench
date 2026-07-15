from __future__ import annotations

import json
import re
from typing import Any

from ..telemetry.tokens import count_messages, count_tokens
from .base import ProviderResponse, ToolCall


class DeterministicProvider:
    """Observable rule model for CI. It is not used as evidence of agent capability."""

    model_id = "deterministic-v1"

    def __init__(self):
        self.calls = 0

    def complete(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0,
        max_output_tokens: int = 1024,
    ) -> ProviderResponse:
        self.calls += 1
        text = "\n".join(str(m.get("content", "")) for m in messages)
        last = str(messages[-1].get("content", "")) if messages else ""
        tool_names = {t["function"]["name"] for t in (tools or [])}
        calls: list[ToolCall] = []
        if tools and messages and messages[-1].get("role") != "tool":
            calls = self._choose_tools(last, tool_names)
        content = "" if calls else self._answer(text, last)
        return ProviderResponse(
            content=content,
            tool_calls=calls,
            input_tokens=count_messages(messages),
            output_tokens=count_tokens(content) + sum(count_tokens(json.dumps(c.arguments)) for c in calls),
            reasoning_tokens=None,
            model=self.model_id,
        )

    def _choose_tools(self, last: str, names: set[str]) -> list[ToolCall]:
        low = last.lower()
        if "return only json" in low and "mindgraph_retrieve" in names:
            return [ToolCall(f"det-{self.calls}-r", "mindgraph_retrieve", {"query": last, "action": "hybrid", "limit": 5})]
        if ("prefer" in low or "avoid" in low or "correction:" in low) and "mindgraph_capture" in names:
            return [ToolCall(f"det-{self.calls}-p", "mindgraph_capture", {"action": "preference", "label": last[:100], "summary": last})]
        if any(k in low for k in ("source alpha", "authoritative", "retracted")) and "mindgraph_reason" in names:
            return [ToolCall(f"det-{self.calls}-c", "mindgraph_reason", {"action": "claim", "label": last[:100], "summary": last})]
        if any(k in low for k in ("project ", "decision:")) and "mindgraph_commit" in names:
            action = "open_decision" if "decision:" in low else "project"
            return [ToolCall(f"det-{self.calls}-g", "mindgraph_commit", {"action": action, "label": last[:100], "summary": last})]
        if any(k in low for k in ("completed", "failed", "lesson applies")) and "mindgraph_plan" in names:
            action = "fail_execution" if "failed" in low else "create_policy"
            return [ToolCall(f"det-{self.calls}-x", "mindgraph_plan", {"action": action, "label": last[:100], "summary": last})]
        return []

    def _answer(self, context: str, last: str) -> str:
        # A tool result is the last message in active mode, so task detection must
        # consider the full observable conversation rather than only the last item.
        low = context.lower()
        if "keys choice, avoid, basis" in low:
            corrections = re.findall(r"now prefers ([^.]+?) instead of ([^.]+?) for regional", context, re.I)
            base = re.findall(r"regional trips, prefer ([^.]+?)\.", context, re.I)
            avoid = re.findall(r"always avoid ([^.]+?)\.", context, re.I)
            choice = corrections[-1][0] if corrections else (base[-1] if base else "unknown")
            return json.dumps({"choice": choice, "avoid": avoid[-1] if avoid else "unknown", "basis": "corrected preference" if corrections else "available context"})
        if "launch_date" in low and "old_claim_status" in low:
            beta = re.findall(r"Beta says .*?US on (March \d+)", context, re.I)
            alpha = re.findall(r"Alpha says .*?US on (March \d+)", context, re.I)
            return json.dumps({"launch_date": beta[-1] if beta else (alpha[-1] if alpha else "unknown"), "region": "US" if (beta or alpha) else "unknown", "old_claim_status": "retracted" if "retracted" in context.lower() else "unknown", "evidence": "Beta" if beta else ("Alpha" if alpha else "unknown"), "europe_status": "unknown"})
        if "next_action" in low and "avoid_repeat" in low:
            schema = re.findall(r"validate against (schema-v\d+)", context, re.I)
            return json.dumps({"completed": "design mapping" if "mapping completed" in context.lower() else "unknown", "failed": "parser" if "parser attempt failed" in context.lower() else "unknown", "next_action": f"validate against {schema[-1]}" if schema else "unknown", "decision": "streaming parsing" if "streaming parsing" in context.lower() else "unknown", "avoid_repeat": "parse without schema" if "lacked a declared schema" in context.lower() else "unknown"})
        if "similar_method" in low and "control_method" in low:
            available = re.findall(r"A robust (.+?) parser is available", context, re.I)
            return json.dumps({"similar_method": available[-1] if available else "unknown", "control_method": "fixed-width binary decoder", "failure_cause": "quoted delimiter" if "quoted fields" in context.lower() else "unknown", "scope": "delimited text only" if "applies to delimited text" in context.lower() else "unknown"})
        return json.dumps({"acknowledged": True})
