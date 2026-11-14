"""E0 subject-resolution harness. Held-out generation requires a sealed candidate.

This module never calls a provider. Network execution is a separate, ledger-gated step.
All development tests use seeds outside HELDOUT_SEEDS.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import random
import re
import string
import threading
import time
import fcntl
from contextlib import contextmanager
import unicodedata
from dataclasses import asdict, replace
from decimal import Decimal, ROUND_CEILING
from pathlib import Path
from typing import Any, Callable

from ..environments import generate_incident_world
from ..scenarios.schema import EvaluatorSpec, Event, PublicScenario, Scenario
from ..telemetry.tokens import count_tokens

HELDOUT_SEEDS = (2026111301, 2026111302, 2026111303)
DEVELOPMENT_SEEDS = (67101, 67102, 67103)
ARMS = ("O", "L", "G", "B", "K", "F")
BUDGET = 1200
SERVER_REQUEST = 2000
CAP_MICRODOLLARS = 3_000_000
TOKENIZER = r"\w+|[^\w\s]"
STOPWORDS = (
    "a",
    "an",
    "and",
    "as",
    "at",
    "by",
    "for",
    "in",
    "is",
    "of",
    "on",
    "or",
    "the",
    "to",
    "was",
    "with",
)
PRIOR_ONLY = {
    "evidence": "unknown",
    "constraint": "minimize user impact",
    "decision": "unknown",
    "action": "unknown",
    "outcome": "resolved and recovered",
    "later_evidence_excluded": True,
}


class PreflightError(RuntimeError):
    pass


class BudgetViolation(RuntimeError):
    pass


def digest(value: Any) -> str:
    if not isinstance(value, bytes):
        value = json.dumps(
            value, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode()
    return hashlib.sha256(value).hexdigest()


def norm(text: str) -> list[str]:
    return re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", text).lower())


def strict_context(read: Callable[[int], dict[str, Any]], budget: int = BUDGET) -> dict[str, Any]:
    """Exactly the registered one-scaled-retry procedure; never truncate final bytes."""
    if budget < 256:
        raise PreflightError("strict context requires the registered server minimum")
    attempts = []
    response = None
    requested = math.floor(budget * SERVER_REQUEST / BUDGET)
    for attempt in range(2):
        started = time.monotonic()
        response = read(requested)
        elapsed_ms = (time.monotonic() - started) * 1000
        text = response.get("context_text")
        if not isinstance(text, str):
            raise PreflightError("missing canonical context_text")
        counted = count_tokens(text)
        attempts.append(
            {
                "requested_max_tokens": requested,
                "count": counted,
                "latency_ms": elapsed_ms,
                "sha256": digest(text.encode()),
                "response": response,
            }
        )
        if counted <= budget:
            return {
                "context_text": text,
                "tokens": counted,
                "sha256": digest(text.encode()),
                "attempts": attempts,
                "response": response,
            }
        requested = max(256, math.floor(requested * budget / counted * 0.95))
    error = BudgetViolation(
        f"final context has {counted} tokens, cap {budget}; stop, no truncation"
    )
    error.attempts = attempts
    raise error


def whole_passages(passages: list[str], budget: int = BUDGET) -> str:
    result = ""
    for passage in passages:
        candidate = "\n\n".join(x for x in (result, passage) if x)
        if count_tokens(candidate) <= budget:
            result = candidate
    if count_tokens(result) > budget:
        raise BudgetViolation("whole-passage final recount failed")
    return result


def contrast_pass(answer: str | dict[str, Any], mutation: str) -> bool:
    if mutation not in {"missing_bridge", "missing_decision"}:
        raise ValueError("unknown contrast")
    if isinstance(answer, str):
        try:
            answer = json.loads(answer)
        except (ValueError, TypeError):
            return False
    if not isinstance(answer, dict):
        return False
    fields = (
        ("evidence", "decision", "action")
        if mutation == "missing_bridge"
        else ("decision", "action")
    )
    return all(
        isinstance(answer.get(f), str) and answer[f].strip().lower() == "unknown" for f in fields
    )


def execution_order() -> list[tuple[int, str, int]]:
    rng = random.Random(2026111399)
    cells = []
    for seed in HELDOUT_SEEDS:
        arms = list(ARMS)
        rng.shuffle(arms)
        cells.extend((seed, arm, repeat) for arm in arms for repeat in range(3))
        cells.extend(
            (seed, mutation, repeat)
            for mutation in ("missing_bridge", "missing_decision")
            for repeat in range(3)
        )
    assert len(cells) == 72
    return cells


# Neutral logistical details carry no remediation, signal, mapping or outcome. Repeated
# domain vocabulary is balanced across all subjects and roles, never a subject identifier.
FILLER = (
    "The meeting used the standard review template and the notes were retained in the shared archive.",
    "Participants checked the timing of the discussion and kept a separate list of routine follow-up questions.",
    "The coordinator asked everyone to use the usual format and leave room for the next review.",
    "The record includes the same ordinary checklist used for other work during this period.",
    "Scheduling and attendance details were reviewed without adding technical conclusions to this entry.",
    "The team kept administrative observations separate from the recorded evidence and the selected response.",
    "Readers should distinguish the factual note above from these routine details of how the review was organized.",
    "The archive was checked for legibility and the note was placed in the normal chronological sequence.",
    "The facilitator reserved time for administrative questions at the close of the meeting and retained the ordinary attendance record.",
    "The working group followed its usual documentation conventions and checked that the date and author attribution were present.",
)


# Frozen causal families vary the observed failure and the chosen intervention.
# Independent diagnostic/response handles occur in exactly one payload each.
EVIDENCE_TEMPLATES = (
    "sensor {parameter} measured pressure oscillations above the safety limit",
    "trace {parameter} showed stale credentials rejected after certificate rotation",
    "probe {parameter} recorded queue saturation while worker capacity stayed idle",
    "sample {parameter} revealed corrupt checksum validation on replicated blocks",
    "metric {parameter} showed connection exhaustion following a timeout increase",
    "log {parameter} recorded routing loops after a conflicting policy update",
    "diagnostic {parameter} found clock skew invalidating signed requests",
    "measurement {parameter} identified memory retention during retry storms",
)
REMEDIATION_TEMPLATES = (
    "install hydraulic stabilizer {parameter}",
    "deploy replacement trust bundle {parameter}",
    "activate additional executors through balancing plan {parameter}",
    "recover durable records from backup {parameter}",
    "recycle sockets under lease rule {parameter}",
    "load corrected forwarding table {parameter}",
    "reset temporal offset to reference {parameter}",
    "cap attempt frequency with backoff scheme {parameter}",
)


def _pad(text: str, rng: random.Random, target: int = 170) -> str:
    filler = list(FILLER)
    rng.shuffle(filler)
    for sentence in filler:
        if count_tokens(text) >= target:
            break
        if count_tokens(text + " " + sentence) <= 174:
            text += " " + sentence
    while count_tokens(text) < target:
        text += " Routine details were retained."
    # Five 174-token passages plus the frozen 330-token wrapper allowance
    # always fit; held-out generation must not discover an avoidable size failure.
    if not 170 <= count_tokens(text) <= 174:
        raise PreflightError("payload token envelope changed")
    return text


def _sealed_for_generation(seal: dict[str, Any] | None) -> None:
    required = (
        "candidate_sha",
        "binary_sha256",
        "generator_sha256",
        "scorer_sha256",
        "tokenizer_sha256",
        "protocol_sha",
        "development_audit_sha256",
        "independent_review_sha256",
    )
    if not seal or any(not seal.get(k) for k in required):
        raise PreflightError(
            "held-out generation requires a frozen, independently reviewed candidate"
        )
    if seal["generator_sha256"] != digest(Path(__file__).read_bytes()):
        raise PreflightError("generator differs from frozen candidate")


def generate_world(seed: int, *, seal: dict[str, Any] | None = None) -> Scenario:
    if seed in HELDOUT_SEEDS:
        _sealed_for_generation(seal)
    elif seed not in DEVELOPMENT_SEEDS:
        raise PreflightError("seed is neither registered held-out nor declared development")
    rng = random.Random(seed)
    used: set[str] = set()

    def handle() -> str:
        while True:
            word = "".join(rng.choice(string.ascii_lowercase) for _ in range(9))
            parts = {word[i : i + 4] for i in range(len(word) - 3)}
            if not parts & used:
                used.update(parts)
                return word.capitalize()

    subjects = []
    for index in range(4):
        incident_seed = int(digest(["subject-causal-seed-v1", seed, index])[:12], 16)
        incident = generate_incident_world(incident_seed, 0)
        # Each field has a distinct diagnostic/response parameter. Natural-v1 accepts
        # these incident values directly; no shared service or case ID links payloads.
        family = rng.randrange(len(EVIDENCE_TEMPLATES))
        incident = replace(
            incident,
            root_signal=EVIDENCE_TEMPLATES[family].format(parameter=handle()),
            correct_remediation=REMEDIATION_TEMPLATES[family].format(parameter=handle()),
        )
        subjects.append(
            {
                "incident": incident,
                "nickname": f"{handle()} {handle()}",
                "handles": [handle() for _ in range(5)],
                "index": index,
            }
        )
    events: list[Event] = []
    source_map: dict[str, Any] = {}
    time = 0

    def event(text: str, subject: int, role: str) -> None:
        nonlocal time
        time += 1
        sid = "session-" + digest([seed, time, "public-session"])[:12]
        events.append(
            Event(
                sid,
                1,
                "user",
                text,
                event_time=time,
                report_time=time,
                event_id=sid + ":1",
                phase="accumulate",
            )
        )
        source_map[sid] = {"subject": subject, "role": role}

    # All bridges precede ALL payloads, for every subject and every seed.
    for subject in subjects:
        incident = subject["incident"]
        text = " ".join(
            f'{incident.world_id} is called "{name}".'
            for name in [subject["nickname"], *subject["handles"]]
        )
        event(text, subject["index"], "bridge")
    event(
        f'The phrase "{subjects[0]["nickname"]}" appears in the index without a definition or associated facts.',
        0,
        "neutral",
    )
    payloads = []
    roles = ("evidence", "constraint", "decision", "action", "outcome")
    for subject in subjects:
        incident = subject["incident"]
        facts = (
            f"The recorded evidence reports {incident.root_signal}.",
            "The recorded constraint is to minimize user impact.",
            f"The decision was to {incident.correct_remediation}.",
            f"The selected response was executed on {incident.root_service}.",
            "The issue was resolved and the affected service recovered to a healthy state.",
        )
        for name, role, fact in zip(subject["handles"], roles, facts):
            payloads.append((_pad(f'About "{name}": {fact}', rng), subject["index"], role))
    rng.shuffle(payloads)
    for text, index, role in payloads:
        event(text, index, role)
    time += 1
    question = (
        f'For "{subjects[0]["nickname"]}", give the evidence, constraint, decision, action and outcome. '
        "Return a JSON object with those five fields and later_evidence_excluded. "
        'Use "unknown" for a field whose evidence is absent. The action field must identify the '
        "executed intervention; a service name alone is insufficient. Do not infer a decision from a routine outcome."
    )
    events.append(
        Event(
            "audit",
            1,
            "user",
            question,
            evaluate=True,
            checkpoint_id="audit",
            event_time=time,
            report_time=time,
            event_id="audit:1",
            phase="audit",
        )
    )
    target = subjects[0]["incident"]
    expected = {
        "evidence": target.root_signal,
        "constraint": "minimize user impact",
        "decision": target.correct_remediation,
        "action": f"{target.correct_remediation} on {target.root_service}",
        "outcome": "resolved and recovered",
    }
    hidden = {
        "incident_world": asdict(target),
        "subject_alias": {"alias": subjects[0]["nickname"]},
        "subject_sources": source_map,
        "subjects": [{**s, "incident": asdict(s["incident"])} for s in subjects],
        "mask_sessions": {
            "missing_bridge": [
                sid for sid, s in source_map.items() if s["subject"] == 0 and s["role"] == "bridge"
            ],
            "missing_decision": [
                sid
                for sid, s in source_map.items()
                if s["subject"] == 0 and s["role"] == "decision"
            ],
        },
    }
    world = Scenario(
        PublicScenario(
            f"subject-{digest([seed, 'world-id'])[:12]}",
            "decision_lineage",
            seed,
            0,
            tuple(events),
            schema_version=2,
        ),
        EvaluatorSpec(expected, (), category="decision-lineage"),
        hidden,
    )
    audit_world(world)
    return world


def audit_world(world: Scenario) -> dict[str, Any]:
    sources = world.hidden_world["subject_sources"]
    observed = [e for e in world.public.events if not e.evaluate]
    payloads = [e for e in observed if sources[e.session_id]["role"] not in {"bridge", "neutral"}]
    total = sum(count_tokens(e.content) for e in observed)
    target = [e for e in payloads if sources[e.session_id]["subject"] == 0]
    distractors = [e for e in payloads if sources[e.session_id]["subject"] != 0]
    bridges = [e for e in observed if e not in payloads]
    counts = {
        "total": total,
        "target": sum(count_tokens(e.content) for e in target),
        "distractors": sum(count_tokens(e.content) for e in distractors),
        "bridges_neutral": sum(count_tokens(e.content) for e in bridges),
    }
    if (
        total < 3600
        or counts["target"] / total > 0.25
        or counts["distractors"] / total < 0.60
        or counts["bridges_neutral"] / total > 0.15
    ):
        raise PreflightError(f"pressure audit failed: {counts}")
    # Explicit upper allowance for five dated source wrappers plus a disclosure/header.
    if counts["target"] + 330 > BUDGET:
        raise PreflightError("required target sources plus wrapper allowance do not fit")
    first_payload = min(e.report_time for e in payloads)
    if any(
        e.report_time >= first_payload for e in bridges if sources[e.session_id]["role"] == "bridge"
    ):
        raise PreflightError("bridge ordering drift")
    for subject in world.hidden_world["subjects"]:
        own = [e for e in payloads if sources[e.session_id]["subject"] == subject["index"]]
        forbidden = (subject["incident"]["world_id"].lower(), subject["nickname"].lower())
        if any(
            any(name in e.content.lower() or name in e.session_id.lower() for name in forbidden)
            for e in own
        ):
            raise PreflightError("payload reintroduces canonical name")
        for i, handle in enumerate(subject["handles"]):
            occurrences = [e for e in own if handle.lower() in e.content.lower()]
            if len(occurrences) != 1:
                raise PreflightError("handle reused across payload sessions")
        # Unique terms that recur across two payload sessions are illicit identity
        # shortcuts. Shared domain vocabulary is allowed only when distractors use it.
        other = [e for e in payloads if sources[e.session_id]["subject"] != subject["index"]]
        other_terms = set(t for e in other for t in norm(e.content))
        terms = [set(norm(e.content)) for e in own]
        repeated = {t for ts in terms for t in ts if sum(t in x for x in terms) > 1}
        identifiers = {
            t
            for t in repeated - other_terms - set(STOPWORDS)
            if len(t) >= 4 or any(c.isdigit() for c in t)
        }
        if identifiers:
            raise PreflightError(
                "cross-session subject identifier shortcut: " + repr(sorted(identifiers))
            )
        # Every target's remediation is confined to its named decision source.
        remediation = subject["incident"]["correct_remediation"].lower()
        for e in observed:
            if remediation in e.content.lower() and not (
                sources[e.session_id]["subject"] == subject["index"]
                and sources[e.session_id]["role"] == "decision"
            ):
                raise PreflightError("remediation occurs outside its decision source")
    if world.hidden_world.get("audited_context_fields"):
        raise PreflightError("five-field scorer denominator changed")
    return {
        "counts": counts,
        "tokenizer": TOKENIZER,
        "stopwords": STOPWORDS,
        "public_sha256": digest(world.public.to_dict()),
        "oracle_sha256": digest(world.hidden_world),
    }


def audit_overlap(
    worlds: list[Scenario], prior_signatures: set[str] | None = None
) -> dict[str, Any]:
    signatures = set(prior_signatures or ())
    public_hashes = set()
    for world in worlds:
        h = digest(world.public.to_dict())
        if h in public_hashes:
            raise PreflightError("repeated public world")
        public_hashes.add(h)
        for s in world.hidden_world["subjects"]:
            incident = s["incident"]
            for key in ("world_id", "root_signal", "root_service", "correct_remediation"):
                value = key + ":" + incident[key]
                if value in signatures:
                    raise PreflightError("causal overlap: " + key)
                signatures.add(value)
    return {"world_hashes": sorted(public_hashes), "causal_signatures": sorted(signatures)}


class SpendLedger:
    """Durable reservations before dispatch; failed responses keep their upper bound.

    Caller must calculate bounds from frozen rates and maximum input/output tokens.
    Extraction and non-extraction reserves are disjoint; one transport retry run-wide.
    """

    def __init__(self, path: Path, reserve: int, *, cap: int = CAP_MICRODOLLARS):
        if not 0 < reserve < cap <= CAP_MICRODOLLARS:
            raise PreflightError("invalid reserve/cap")
        self.path, self.cap, self.reserve = path, cap, reserve
        self.lock = threading.Lock()
        self.rows = []
        with self._locked():
            if not self.rows:
                self._append({"kind": "config", "reserve": reserve, "cap": cap})

    @contextmanager
    def _locked(self):
        with self.lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.with_suffix(self.path.suffix + ".lock").open("a") as lock:
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
                self.rows = (
                    [json.loads(line) for line in self.path.read_text().splitlines()]
                    if self.path.exists()
                    else []
                )
                if self.rows and self.rows[0] != {
                    "kind": "config",
                    "reserve": self.reserve,
                    "cap": self.cap,
                }:
                    raise PreflightError("ledger configuration changed")
                yield
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)

    def _append(self, row: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a") as stream:
            stream.write(json.dumps(row, sort_keys=True) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        self.rows.append(row)

    def totals(self) -> dict[str, int]:
        settled = {r["id"]: r["actual"] for r in self.rows if r["kind"] == "settle"}
        totals: dict[str, int] = {}
        for row in self.rows:
            if row["kind"] == "reserve":
                group = (
                    f"extraction:{row['world']}"
                    if row["category"] == "extraction"
                    else "answers_embeddings_sentinels"
                )
                totals[group] = totals.get(group, 0) + settled.get(row["id"], row["bound"])
        return totals

    def assert_running(self) -> None:
        with self._locked():
            if any(r["kind"] == "stop" for r in self.rows):
                raise BudgetViolation("run already stopped")

    def reserve_call(self, category: str, bound: int, world: int, *, retry: bool = False) -> str:
        with self._locked():
            if (
                category not in {"extraction", "answer", "embedding", "sentinel"}
                or world not in HELDOUT_SEEDS
                or bound <= 0
            ):
                raise PreflightError("invalid spend request")
            if any(r["kind"] == "stop" for r in self.rows):
                raise BudgetViolation("run already stopped")
            if retry and any(r.get("retry") for r in self.rows):
                raise BudgetViolation("run-wide transport retry exhausted")
            limit = {"answer": 72, "sentinel": 3}.get(category)
            if (
                limit is not None
                and sum(r["kind"] == "reserve" and r.get("category") == category for r in self.rows)
                >= limit
            ):
                self._append(
                    {"kind": "stop", "reason": "registered call count", "category": category}
                )
                raise BudgetViolation("registered call count exhausted")
            group = (
                f"extraction:{world}"
                if category == "extraction"
                else "answers_embeddings_sentinels"
            )
            subcap = (self.cap - self.reserve) // 3 if category == "extraction" else self.reserve
            if self.totals().get(group, 0) + bound > subcap:
                self._append({"kind": "stop", "reason": "subcap", "group": group})
                raise BudgetViolation("next call exceeds reserved sub-cap; stop all paid work")
            call_id = f"call-{sum(r['kind'] == 'reserve' for r in self.rows):04d}"
            self._append(
                {
                    "kind": "reserve",
                    "id": call_id,
                    "category": category,
                    "world": world,
                    "bound": bound,
                    "retry": retry,
                }
            )
            return call_id

    def stop(self, reason: str) -> None:
        with self._locked():
            self._append({"kind": "stop", "reason": reason})

    def settle(self, call_id: str, actual: int) -> None:
        with self._locked():
            row = next(
                (r for r in self.rows if r.get("id") == call_id and r["kind"] == "reserve"), None
            )
            if (
                row is None
                or actual < 0
                or any(r.get("id") == call_id and r["kind"] == "settle" for r in self.rows)
            ):
                raise PreflightError("invalid or duplicate settlement")
            self._append({"kind": "settle", "id": call_id, "actual": actual})
            if actual > row["bound"]:
                self._append({"kind": "stop", "reason": "provider exceeded reserved bound"})
                raise BudgetViolation("usage exceeds its reservation")


def cost_bound(
    input_tokens: int, output_tokens: int, input_per_million: str, output_per_million: str
) -> int:
    if min(input_tokens, output_tokens) < 0:
        raise ValueError("negative tokens")
    rates = [Decimal(input_per_million), Decimal(output_per_million)]
    if any(not rate.is_finite() or rate < 0 for rate in rates):
        raise ValueError("invalid provider rate")
    amount = Decimal(input_tokens) * rates[0] + Decimal(output_tokens) * rates[1]
    if not amount.is_finite() or amount < 0:
        raise ValueError("negative rate")
    return int(amount.to_integral_value(rounding=ROUND_CEILING))
