from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class Event:
    session_id: str
    turn_id: int
    role: str
    content: str
    evaluate: bool = False
    checkpoint_id: str | None = None


@dataclass(frozen=True)
class PublicScenario:
    scenario_id: str
    family: str
    seed: int
    variant: int
    events: tuple[Event, ...]
    max_agent_steps: int = 8


@dataclass(frozen=True)
class ExpectedMemory:
    memory_id: str
    primitive: str
    text: str
    key: str = ""
    value: str = ""
    source_session: str = ""
    supersedes: str | None = None
    provenance: tuple[str, ...] = ()


@dataclass(frozen=True)
class ExpectedAction:
    session_id: str
    turn_id: int
    operation: str
    primitive: str = ""
    memory_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class EvaluatorSpec:
    expected_answer: dict[str, str]
    durable: tuple[ExpectedMemory, ...]
    expected_answers: dict[str, dict[str, str]] = field(default_factory=dict)
    expected_actions: tuple[ExpectedAction, ...] = ()
    obsolete_values: tuple[str, ...] = ()
    non_durable_terms: tuple[str, ...] = ()
    expected_retrieval_ids: tuple[str, ...] = ()
    expected_tool_ops: tuple[str, ...] = ()
    category: str = "continuity"


@dataclass(frozen=True)
class Scenario:
    public: PublicScenario
    evaluator: EvaluatorSpec
    hidden_world: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Scenario":
        public = data["public"]
        evaluator = data["evaluator"]
        return cls(
            public=PublicScenario(
                **{k: v for k, v in public.items() if k != "events"},
                events=tuple(Event(**e) for e in public["events"]),
            ),
            evaluator=EvaluatorSpec(
                **{
                    k: v
                    for k, v in evaluator.items()
                    if k not in {"durable", "expected_actions"}
                },
                durable=tuple(ExpectedMemory(**m) for m in evaluator["durable"]),
                expected_actions=tuple(
                    ExpectedAction(**action)
                    for action in evaluator.get("expected_actions", [])
                ),
            ),
            hidden_world=data.get("hidden_world", {}),
        )

    def public_hash(self) -> str:
        raw = json.dumps(asdict(self.public), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(raw.encode()).hexdigest()


def save_jsonl(path: Path, scenarios: list[Scenario]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for scenario in scenarios:
            fh.write(json.dumps(scenario.to_dict(), sort_keys=True))
            fh.write("\n")


def load_jsonl(path: Path) -> list[Scenario]:
    with path.open(encoding="utf-8") as fh:
        return [Scenario.from_dict(json.loads(line)) for line in fh if line.strip()]


def model_view(public: PublicScenario) -> dict[str, Any]:
    """The only scenario representation runner/provider code may receive."""
    return asdict(public)
