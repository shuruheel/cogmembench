"""run-campaign, analyze-paired-worlds and the new power/compare flags, offline."""

from __future__ import annotations

import json
import random
import sys
from pathlib import Path

import pytest

from cogmembench import cli
from cogmembench.evaluators.outcome_v2 import SCORING_VERSION
from cogmembench.runners import campaign as cp
from cogmembench.runners import campaign_cli
from cogmembench.scenarios.generators import generate_bitemporal_belief_revision
from cogmembench.scenarios.schema import save_jsonl


@pytest.fixture
def bank(tmp_path: Path) -> Path:
    path = tmp_path / "bank.jsonl"
    save_jsonl(path, generate_bitemporal_belief_revision(42, variants=2))
    return path


def _campaign(tmp_path: Path, bank: Path, *extra: str) -> list[str]:
    return [
        "run-campaign",
        "--campaign-id",
        "c1",
        "--arm",
        "mg",
        "--scenarios",
        str(bank),
        "--results-root",
        str(tmp_path / "campaigns"),
        "--graphs-dir",
        str(tmp_path / "graphs"),
        *extra,
    ]


def test_an_unqualified_reader_exits_2_and_runs_nothing(tmp_path, bank, capsys) -> None:
    record = tmp_path / "other-reader.json"

    def run() -> int:
        return cli.main(
            _campaign(
                tmp_path,
                bank,
                "--server-url",
                "http://127.0.0.1:1",
                "--model",
                "open-model",
                "--reader-qualification",
                "require",
                "--reader-qualification-record",
                str(record),
            )
        )

    assert run() == 2
    assert "no reader qualification record" in capsys.readouterr().err
    # A record for another reader config is a mismatch, refused under require.
    record.write_text(
        json.dumps(
            {
                "record_version": "reader-qualification-v1",
                "record_id": "other-reader",
                "ladder_version": "reader-ladder-v1",
                "reader_config_sha256": "0" * 64,
                "scoring_version": SCORING_VERSION,
                "passed": True,
                "rungs": {},
            }
        )
    )
    assert run() == 2
    assert "reader qualification mismatch" in capsys.readouterr().err
    assert not (tmp_path / "campaigns" / "c1" / "campaign.json").exists()


def test_unacknowledged_paid_campaign_exits_2_and_runs_nothing(tmp_path, bank, capsys) -> None:
    code = cli.main(
        _campaign(
            tmp_path,
            bank,
            "--server-command",
            f"{sys.executable} -c 'raise SystemExit(9)'",
            "--max-campaign-usd",
            "100",
        )
    )
    out, err = capsys.readouterr()
    assert code == 2
    assert out.startswith("Estimated $")
    assert "--acknowledge-estimate" in err and "--max-campaign-usd" in err
    assert not (tmp_path / "campaigns" / "c1" / "campaign.json").exists()
    assert not (tmp_path / "graphs").exists()


def test_free_campaign_runs_units_in_subprocesses(tmp_path, bank, capsys) -> None:
    code = cli.main(
        _campaign(
            tmp_path,
            bank,
            "--adapter",
            "bm25-content",
            "--extractions",
            "1",
            "--conditions",
            "stateless,automatic-passive",
        )
    )
    out, _ = capsys.readouterr()
    assert code == 0
    summary = json.loads(out[out.index("{") :])
    assert summary["finished"] == summary["planned"] == 2 and summary["failed"] == []
    evaluated = sorted((tmp_path / "campaigns" / "c1" / "evaluated").glob("*.jsonl"))
    assert len(evaluated) == 2


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (("--adapter", "bm25-content", "--extractions", "2"), "repeated extraction"),
        (("--adapter", "bm25-content", "--extractions", "1", "--parallel", "2"), "--parallel 1"),
        (("--extractions", "2"), "needs --server-command"),
        (
            ("--conditions", "agent-directed-active", "--server-url", "http://127.0.0.1:1"),
            "captures automatically only",
        ),
    ],
)
def test_invalid_plans_exit_2(tmp_path, bank, capsys, args, message) -> None:
    assert cli.main(_campaign(tmp_path, bank, *args)) == 2
    assert message in capsys.readouterr().err


def test_acknowledgement_and_cap_reach_the_campaign_and_exit_codes_map(
    tmp_path, bank, capsys, monkeypatch
) -> None:
    seen: dict = {}

    def fake_run(spec, **kwargs):
        seen.update(kwargs)
        return cp.CampaignResult(
            spec.campaign_id,
            planned=4,
            finished=["a"],
            stopped_at_cap=True,
            stopped_reason="stopped_at_cap: test",
            spent_usd=1.5,
        )

    monkeypatch.setattr(campaign_cli, "run_campaign", fake_run)
    code = cli.main(
        _campaign(
            tmp_path,
            bank,
            "--server-command",
            "mindgraph-server",
            "--acknowledge-estimate",
            "2.50",
            "--max-campaign-usd",
            "3",
            "--continue-on-invalid",
        )
    )
    assert code == 3
    assert seen["acknowledged_usd"] == 2.5 and seen["cap_usd"] == 3.0
    assert seen["stop_on_invalid"] is False
    assert isinstance(seen["launcher"], cp.SubprocessServer)
    assert json.loads(capsys.readouterr().out)["stopped_reason"] == "stopped_at_cap: test"

    monkeypatch.setattr(
        campaign_cli,
        "run_campaign",
        lambda spec, **kwargs: cp.CampaignResult(spec.campaign_id, planned=1, failed=["u"]),
    )
    assert cli.main(_campaign(tmp_path, bank, "--server-url", "http://127.0.0.1:1")) == 1


def _rows(path: Path, condition: str, values: dict[str, float]) -> None:
    rows = [
        {
            "trial_id": f"{path.stem}-{world}-{condition}",
            "scenario_id": world,
            "family": "f",
            "condition": condition,
            "backend": "none" if condition == "transcript" else "mindgraph-natural",
            "valid": True,
            "evaluation": {
                "scoring_version": SCORING_VERSION,
                "metrics": {"answer_accuracy": value},
            },
        }
        for world, value in values.items()
    ]
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))


def test_analyze_paired_worlds_from_run_files(tmp_path, capsys) -> None:
    rng = random.Random(3)
    worlds = {f"w{i}": rng.uniform(0.2, 0.8) for i in range(8)}
    for run in ("r1", "r2"):
        _rows(
            tmp_path / f"{run}.jsonl",
            "automatic-passive",
            {w: v + 0.1 + rng.gauss(0, 0.05) for w, v in worlds.items()},
        )
        _rows(tmp_path / f"{run}-control.jsonl", "transcript", worlds)
    output = tmp_path / "out" / "paired.json"
    code = cli.main(
        [
            "analyze-paired-worlds",
            "--arm",
            f"mg={tmp_path}/r?.jsonl@automatic-passive",
            "--arm",
            f"tx={tmp_path}/r?-control.jsonl@transcript",
            "--treatment",
            "mg",
            "--baseline",
            "tx",
            "--bootstrap-iterations",
            "200",
            "--output",
            str(output),
            "--markdown",
            str(tmp_path / "out" / "paired.md"),
        ]
    )
    capsys.readouterr()
    assert code == 0
    analysis = json.loads(output.read_text())
    assert analysis["scoring_version"] == SCORING_VERSION
    assert analysis["contrast"] == "one-extracted"
    assert analysis["components"]["treatment"]["mean_extractions"] == 2
    assert analysis["mean_difference"] == pytest.approx(0.1, abs=0.05)
    assert (tmp_path / "out" / "paired.md").exists()
    # An arm that matches nothing is an error, not an empty analysis.
    assert (
        cli.main(
            ["analyze-paired-worlds", "--arm", f"mg={tmp_path}/none*.jsonl"]
            + ["--treatment", "mg", "--baseline", "tx"]
        )
        == 2
    )
    # Rows stored under natural-v2 (the default) are not read as natural-v1; without worlds
    # they are refused.
    assert (
        cli.main(
            ["analyze-paired-worlds", "--arm", f"mg={tmp_path}/r?.jsonl@automatic-passive"]
            + ["--arm", f"tx={tmp_path}/r?-control.jsonl@transcript"]
            + ["--treatment", "mg", "--baseline", "tx", "--scoring-version", "natural-v1"]
        )
        == 2
    )
    assert "not 'natural-v1'" in capsys.readouterr().err


def test_power_and_compare_flags_are_wired(tmp_path, capsys, monkeypatch) -> None:
    rows = tmp_path / "rows.jsonl"
    _rows(rows, "automatic-passive", {f"w{i}": 0.5 + 0.03 * i for i in range(6)})
    with rows.open("a") as handle:
        for i in range(6):
            handle.write(
                json.dumps(
                    {
                        "scenario_id": f"w{i}",
                        "family": "f",
                        "condition": "transcript",
                        "valid": True,
                        "evaluation": {
                            "scoring_version": SCORING_VERSION,
                            "metrics": {"answer_accuracy": 0.4 + 0.01 * i * i},
                        },
                    }
                )
                + "\n"
            )
    code = cli.main(
        [
            "power-cognitive-v2",
            "--evaluated",
            str(rows),
            "--metric",
            "answer_accuracy",
            "--minimum-effect",
            "0.1",
            "--design-extractions",
            "1,3",
            "--extraction-variance",
            "0.015",
            "--agent-variance",
            "0.002",
        ]
    )
    result = json.loads(capsys.readouterr().out)
    assert code == 0
    assert [r["extractions"] for r in result["design"]["table"]["rows"]] == [1, 3]

    captured: dict = {}

    class Stop(Exception):
        pass

    def fake_compare(runs, weights, **kwargs):
        captured.update(kwargs)
        raise Stop

    monkeypatch.setattr(cli, "load_evaluated_runs", lambda root, ids: [])
    monkeypatch.setattr(cli, "compare_repetitions", fake_compare)
    with pytest.raises(Stop):
        cli.main(["compare", "--run-ids", "a,b", "--output-id", "x", "--world-clustered"])
    assert captured == {"world_clustered": True}
