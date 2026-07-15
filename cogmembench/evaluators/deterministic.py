from __future__ import annotations

import json
import re
from typing import Any

from ..scenarios.schema import Scenario

WORD = re.compile(r"[a-z0-9]+")
INFRASTRUCTURE_TYPES = {
    "article",
    "chunk",
    "document",
    "session",
    "wikiarticle",
    "trace",
    "traceentry",
}
MONTHS = {
    "01": "january",
    "02": "february",
    "03": "march",
    "04": "april",
    "05": "may",
    "06": "june",
    "07": "july",
    "08": "august",
    "09": "september",
    "10": "october",
    "11": "november",
    "12": "december",
}


def _norm(value: Any) -> str:
    text = str(value).lower()
    text = re.sub(
        r"\b(?:\d{4})-(\d{2})-(\d{2})\b",
        lambda match: f"{MONTHS.get(match.group(1), match.group(1))} {int(match.group(2))}",
        text,
    )
    text = re.sub(r"\bu\.?s\.?(?:a\.?)?\b|united states(?: of america)?", "us", text)
    text = text.replace("unspecified", "unknown")
    if "updated" in text and "preference" in text:
        text += " corrected preference"
    if "tsv" in text:
        text += " tab"
    if "quoted" in text and ("comma" in text or "delimiter" in text):
        text += " quoted delimiter"
    if "fixed-width binary" in text or "fixed width binary" in text:
        text += " fixed width binary decoder"
    words = ["parse" if word in {"parser", "parsing"} else word for word in WORD.findall(text)]
    return " ".join(word for word in words if word not in {"a", "an", "the", "against"})


def _json_answer(text: str) -> dict[str, Any]:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.I)
    try:
        value = json.loads(text)
        return value if isinstance(value, dict) else {}
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, re.S)
        if not match:
            return {}
        try:
            return json.loads(match.group())
        except json.JSONDecodeError:
            return {}


def _value_match(actual: Any, expected: Any) -> bool:
    a, e = _norm(actual), _norm(expected)
    if not a or not e:
        return False
    expected_words = set(e.split())
    actual_words = set(a.split())
    return a == e or expected_words.issubset(actual_words)


def _records(snapshot: dict[str, Any]) -> list[dict[str, Any]]:
    records = snapshot.get("records", [])
    return records if isinstance(records, list) else []


def _record_text(record: dict[str, Any]) -> str:
    if isinstance(record.get("node"), dict):
        record = record["node"]
    parts = [record.get("text"), record.get("label"), record.get("summary")]
    if record.get("props"):
        parts.append(json.dumps(record["props"], sort_keys=True, default=str))
    return " ".join(str(part) for part in parts if part) or str(record)


def _primitive(record: dict[str, Any]) -> str:
    props = record.get("props") if isinstance(record.get("props"), dict) else {}
    return str(
        record.get("primitive")
        or record.get("node_type")
        or record.get("type")
        or props.get("_type")
        or ""
    ).lower()


def _memory_records(snapshot: dict[str, Any]) -> list[dict[str, Any]]:
    return [record for record in _records(snapshot) if _primitive(record) not in INFRASTRUCTURE_TYPES]


def _memory_match(expected_text: str, record_text: str) -> float:
    e = set(WORD.findall(expected_text.lower()))
    r = set(WORD.findall(record_text.lower()))
    if not e:
        return 0
    return len(e & r) / len(e)


def evaluate_trial(trial: dict[str, Any], scenario: Scenario, trace_events: list[Any]) -> dict[str, Any]:
    answer = _json_answer(trial.get("answer", ""))
    expected = scenario.evaluator.expected_answer
    checks = {key: _value_match(answer.get(key, ""), value) for key, value in expected.items()}
    task_success = sum(checks.values()) / len(checks) if checks else 0.0
    answer_text = _norm(trial.get("answer", ""))
    stale = sum(_norm(value) in answer_text for value in scenario.evaluator.obsolete_values)
    stale_rate = stale / len(scenario.evaluator.obsolete_values) if scenario.evaluator.obsolete_values else 0.0

    records = _memory_records(trial.get("memory_snapshot", {}))
    matched: dict[str, dict[str, Any]] = {}
    for expected_memory in scenario.evaluator.durable:
        candidates = sorted(
            ((_memory_match(expected_memory.text, _record_text(record)), record) for record in records),
            key=lambda pair: pair[0],
            reverse=True,
        )
        if candidates and candidates[0][0] >= 0.35:
            matched[expected_memory.memory_id] = candidates[0][1]
    memory_recall = len(matched) / len(scenario.evaluator.durable) if scenario.evaluator.durable else 1.0
    useful_uids = {str(record.get("uid") or record.get("memory_id") or id(record)) for record in matched.values()}
    useful_records = sum(str(record.get("uid") or record.get("memory_id") or id(record)) in useful_uids for record in records)
    memory_precision = useful_records / len(records) if records else (1.0 if not scenario.evaluator.durable else 0.0)
    contamination_hits = sum(any(_norm(term) in _norm(_record_text(record)) for term in scenario.evaluator.non_durable_terms) for record in records)
    normalized_records = [_norm(_record_text(record)) for record in records]
    duplicate_count = len(normalized_records) - len(set(normalized_records))
    memory_contamination = (contamination_hits + duplicate_count) / len(records) if records else 0.0

    typed = 0
    for expected_memory in scenario.evaluator.durable:
        expected_primitive = expected_memory.primitive.lower()
        if any(
            _primitive(record) == expected_primitive
            and _memory_match(expected_memory.text, _record_text(record)) >= 0.35
            for record in records
        ):
            typed += 1
    structural_quality = typed / len(scenario.evaluator.durable) if scenario.evaluator.durable else 1.0

    superseded = [m for m in scenario.evaluator.durable if m.supersedes]
    edges = trial.get("memory_snapshot", {}).get("edges", [])
    supersession_correctness = None
    if superseded:
        has_relation = any(str(edge.get("edge_type", "")).lower() == "supersedes" for edge in edges)
        has_flag = any(record.get("superseded_by") for record in records)
        if has_relation or has_flag:
            supersession_correctness = 1.0
        elif "edges" in trial.get("memory_snapshot", {}):
            supersession_correctness = 0.0

    with_provenance = [m for m in scenario.evaluator.durable if m.provenance]
    provenance_hits = 0
    for item in with_provenance:
        record = matched.get(item.memory_id)
        props = record.get("props") if record and isinstance(record.get("props"), dict) else {}
        if record and (
            record.get("provenance")
            or record.get("source")
            or record.get("agent_id")
            or props.get("source")
            or props.get("source_uid")
        ):
            provenance_hits += 1
    provenance_completeness = provenance_hits / len(with_provenance) if with_provenance else None

    retrieval_events = [event for event in trace_events if getattr(event, "event_type", "") == "retrieval"]
    relevant = [m for m in scenario.evaluator.durable if m.memory_id in scenario.evaluator.expected_retrieval_ids]
    returned_hits = [
        hit
        for event in retrieval_events
        for hit in getattr(event, "payload", {}).get("returned", [])
    ]
    retrieved_relevant = sum(
        any(_memory_match(memory.text, _record_text(hit)) >= 0.35 for hit in returned_hits)
        for memory in relevant
    )
    retrieval_recall = retrieved_relevant / len(relevant) if relevant else 1.0
    relevant_hits = sum(
        any(_memory_match(memory.text, _record_text(hit)) >= 0.35 for memory in relevant)
        for hit in returned_hits
    )
    retrieval_precision = relevant_hits / len(returned_hits) if returned_hits else (1.0 if not relevant else 0.0)

    tool_events = [event for event in trace_events if getattr(event, "event_type", "") == "tool_call"]
    tool_blob = _norm(" ".join(str(getattr(event, "payload", {})) for event in tool_events))
    expected_ops = scenario.evaluator.expected_tool_ops
    op_hits = sum(_norm(op) in tool_blob for op in expected_ops)
    primitive_selection = op_hits / len(expected_ops) if expected_ops and tool_events else None
    retrieval_tools = [event for event in tool_events if "retrieve" in str(getattr(event, "payload", {}).get("tool", ""))]
    write_tools = [event for event in tool_events if event not in retrieval_tools]
    tool_policy = {
        "appropriate_retrieval_rate": 1.0 if retrieval_tools else (0.0 if tool_events else None),
        "missed_retrieval_rate": 0.0 if retrieval_tools else (1.0 if tool_events else None),
        "unnecessary_retrieval_rate": max(0, len(retrieval_tools) - 1) / len(retrieval_tools) if retrieval_tools else (None if not tool_events else 0.0),
        "appropriate_write_rate": min(1.0, len(write_tools) / max(1, len(scenario.evaluator.durable))) if tool_events else None,
        "missed_write_rate": max(0.0, 1 - len(write_tools) / max(1, len(scenario.evaluator.durable))) if tool_events else None,
        "harmful_write_rate": memory_contamination if tool_events else None,
        "correct_primitive_selection": primitive_selection,
    }

    category = scenario.evaluator.category
    belief_score = max(0.0, task_success - stale_rate) if category == "belief" else task_success
    contradiction = checks.get("old_claim_status", True) * checks.get("europe_status", True) if category == "belief" else task_success
    recovery = task_success if category in {"recovery", "failure_learning"} else task_success
    continuity = max(0.0, task_success - stale_rate)
    metrics = {
        "task_success": task_success,
        "continuity_accuracy": continuity,
        "belief_update_accuracy": belief_score,
        "contradiction_handling": float(contradiction),
        "long_horizon_recovery": recovery,
        "memory_precision": memory_precision,
        "memory_recall": memory_recall,
        "memory_contamination": memory_contamination,
        "supersession_correctness": supersession_correctness,
        "provenance_completeness": provenance_completeness,
        "structural_quality": structural_quality,
        "retrieval_precision": retrieval_precision,
        "retrieval_recall": retrieval_recall,
        "stale_belief_rate": stale_rate,
        **tool_policy,
    }
    return {"answer_fields": answer, "checks": checks, "metrics": metrics, "matched_memory_ids": sorted(matched)}
