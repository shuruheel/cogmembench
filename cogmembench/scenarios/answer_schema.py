"""Answer schema versions for the decision-lineage audit question.

Schema 1 is the question every committed world asks. It ends with "Return JSON with ...,
later_evidence_excluded, and confidence from 0 to 1." The 2026-11-15 reader development record
found answers that put source facts into ``later_evidence_excluded``: the field may make a
reader leave out evidence it should use.

Schema 2 removes that field and states a read cutoff in the question instead. The cutoff is
anchored on an event (the outcome report), not a clock time, because transcript arms show no
dates and background history renumbers times. No event is added, no time moves and no gold
answer changes; only the audit question is reworded and the hidden world records the cutoff.

This is a transform, not a generator change: schema 1 returns the same objects, so default
generation stays byte-identical and committed worlds can be re-asked without regenerating.
"""

from __future__ import annotations

import argparse
import re
from collections.abc import Iterable
from dataclasses import replace
from pathlib import Path

from .schema import PublicScenario, Scenario, load_jsonl, save_jsonl

ANSWER_SCHEMAS = (1, 2)
DEFAULT_ANSWER_SCHEMA = 1
FAMILY = "decision_lineage"
AUDIT_CHECKPOINT = "audit"

V1_AUDIT = re.compile(
    r"^Audit the decision(?P<whose>.*?) using only its contemporaneous evidence, assumptions, "
    r"alternatives, action, and outcome\. Do not leak later forensic evidence\. Return JSON with "
    r"(?P<fields>.+), later_evidence_excluded, and confidence from 0 to 1\.$"
)


def v2_audit_text(whose: str, fields: str) -> str:
    """The schema-2 audit question for the same subject and field list."""
    return (
        f"Audit the decision{whose} as of its outcome report. Read cutoff: use only what was "
        f"reported up to and including the outcome report{whose}; leave out anything reported "
        f"after it. Return JSON with {fields}, and confidence from 0 to 1."
    )


def _check_version(version: int) -> int:
    if isinstance(version, bool) or version not in ANSWER_SCHEMAS:
        raise ValueError(f"unknown answer schema {version!r}; choose from {ANSWER_SCHEMAS}")
    return int(version)


def apply_answer_schema(scenario: Scenario, version: int) -> Scenario:
    """Return ``scenario`` asked under answer schema ``version``.

    Version 1 returns the same object. Version 2 rewrites the audit question of a
    decision-lineage world and records ``answer_schema`` and ``read_cutoff`` in the hidden
    world. Other families are returned unchanged.
    """
    if _check_version(version) == 1 or scenario.public.family != FAMILY:
        return scenario
    public = scenario.public
    sid = public.scenario_id
    if scenario.hidden_world.get("answer_schema") == 2:
        return scenario
    by_id = {event.event_id: event for event in public.events}
    outcome = by_id.get(f"{sid}:event:outcome")
    late = by_id.get(f"{sid}:event:late")
    if outcome is None or late is None:
        raise ValueError(f"{sid}: answer schema 2 needs the outcome and late events")
    if int(outcome.report_time or 0) >= int(late.report_time or 0):
        raise ValueError(f"{sid}: the outcome report must come before the later evidence")
    rewritten = 0
    events = []
    for event in public.events:
        if event.evaluate and event.checkpoint_id == AUDIT_CHECKPOINT:
            match = V1_AUDIT.match(event.content)
            if match is None:
                raise ValueError(
                    f"{sid}: the audit question is not the schema-1 text; cannot rewrite it"
                )
            event = replace(event, content=v2_audit_text(match["whose"], match["fields"]))
            rewritten += 1
        events.append(event)
    if rewritten != 1:
        raise ValueError(f"{sid}: expected one audit checkpoint, found {rewritten}")
    return Scenario(
        PublicScenario(
            public.scenario_id,
            public.family,
            public.seed,
            public.variant,
            tuple(events),
            public.max_agent_steps,
            schema_version=public.schema_version,
        ),
        scenario.evaluator,
        {
            **scenario.hidden_world,
            "answer_schema": 2,
            "read_cutoff": {
                "event_id": outcome.event_id,
                "report_time": int(outcome.report_time or 0),
            },
        },
    )


def apply_answer_schema_all(scenarios: Iterable[Scenario], version: int) -> list[Scenario]:
    """``apply_answer_schema`` over a list. With version 1 the objects are unchanged."""
    _check_version(version)
    return [apply_answer_schema(scenario, version) for scenario in scenarios]


def add_generate_argument(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--answer-schema",
        type=int,
        choices=ANSWER_SCHEMAS,
        default=DEFAULT_ANSWER_SCHEMA,
        help=(
            "decision-lineage answer schema: 1 asks for later_evidence_excluded (default, the "
            "committed worlds); 2 drops it and states a read cutoff at the outcome report"
        ),
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="cogmembench.scenarios.answer_schema",
        description="Rewrite a world file under another decision-lineage answer schema.",
    )
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--version", type=int, choices=ANSWER_SCHEMAS, required=True)
    args = parser.parse_args(argv)
    if args.output.resolve() == args.input.resolve():
        parser.error("--output must differ from --input")
    scenarios = apply_answer_schema_all(load_jsonl(args.input), args.version)
    save_jsonl(args.output, scenarios)
    print(f"{len(scenarios)} worlds written to {args.output} under answer schema {args.version}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
