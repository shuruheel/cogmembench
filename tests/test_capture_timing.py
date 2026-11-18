"""Capture timing: time from an ingest call to readable memory, observed by polling."""

from __future__ import annotations

from test_mindgraph_natural import FakeMindGraph
from test_supermemory_natural import Clock, FakeSupermemory
from test_supermemory_natural import _adapter as _supermemory_adapter

from cogmembench.scenarios.schema import Event
from cogmembench.substrate.adapter import RetrievalBudget
from cogmembench.substrate.capture_timing import CaptureTimer, nearest_rank
from cogmembench.substrate.mindgraph_natural import (
    MindGraphNaturalAdapter,
    NaturalSettings,
    _job_seconds,
)


def _event(session: str, time: int, content: str) -> Event:
    return Event(session, 1, "user", content, event_time=time, report_time=time, event_id=f"e{time}")


def _mindgraph(server: FakeMindGraph, clock: Clock) -> MindGraphNaturalAdapter:
    return MindGraphNaturalAdapter(
        dedicated=True,
        settings=NaturalSettings(poll_seconds=0),
        transport=server,
        sleep=clock.sleep,
        monotonic=clock.monotonic,
    )


def test_nearest_rank_percentiles_and_empty_sets() -> None:
    assert nearest_rank([], 0.5) is None
    assert nearest_rank([3.0, 1.0, 2.0], 0.5) == 2.0
    assert nearest_rank([1.0, 2.0, 3.0, 4.0], 0.5) == 2.0
    assert nearest_rank([float(value) for value in range(1, 11)], 0.9) == 9.0


def test_a_submission_seen_pending_is_measured_and_one_ready_at_first_poll_is_censored() -> None:
    now = [0.0]
    timer = CaptureTimer(lambda: now[0])
    timer.submitted("a")
    timer.submitted("b")
    now[0] = 2.0
    timer.polled("a", ready=False)
    now[0] = 5.0
    timer.polled("a", ready=True, server_seconds=3.5)
    timer.polled("b", ready=True)
    timer.polled("unknown", ready=True)

    summary = timer.summary()

    assert (summary["submitted"], summary["ready"]) == (2, 2)
    assert (summary["measured"], summary["censored"]) == (1, 1)
    assert summary["ready_seconds"]["p50"] == 5.0
    assert summary["ready_upper_bound_seconds"]["p50"] == 5.0
    assert summary["server_reported_seconds"] == {
        "p50": 3.5,
        "p90": 3.5,
        "max": 3.5,
        "observations": 1,
    }
    assert summary["method"] == "client-poll"


def test_an_empty_timer_reports_none_never_zero() -> None:
    summary = CaptureTimer(lambda: 0.0).summary()

    assert summary["ready_seconds"] == {"p50": None, "p90": None, "max": None, "mean": None}
    assert summary["ready_upper_bound_seconds"] == {"p50": None, "max": None}
    assert summary["server_reported_seconds"]["p50"] is None
    assert summary["read_wait_seconds"] is None
    assert summary["reads_waited"] == 0


def test_read_wait_adds_up_and_nested_waits_count_once() -> None:
    now = [0.0]
    timer = CaptureTimer(lambda: now[0])
    with timer.waiting():
        now[0] = 3.0
        with timer.waiting():
            now[0] = 4.0
    with timer.waiting():
        now[0] = 6.0

    summary = timer.summary()

    assert summary["read_wait_seconds"] == 6.0
    assert summary["reads_waited"] == 2


def test_mindgraph_natural_reports_capture_timing() -> None:
    clock = Clock()
    server = FakeMindGraph(polls_until_done=2)
    adapter = _mindgraph(server, clock)
    adapter.reset("world")
    adapter.observe(_event("s1", 5, "The launch date is April 11."), 5)
    adapter.close_session("s1", 6)
    adapter.observe(_event("s2", 7, "The review is on April 10."), 7)
    adapter.retrieve("launch date", RetrievalBudget(8, 1200), 9)

    timing = adapter.usage_report().metadata["capture_timing"]

    assert (timing["submitted"], timing["ready"]) == (2, 2)
    assert (timing["measured"], timing["censored"]) == (2, 0)
    assert all(value > 0 for value in timing["measured_values"])
    assert timing["read_wait_seconds"] > 0
    assert timing["reads_waited"] == 1
    # The fake reports no job timestamps, so there is no server time, not a zero.
    assert timing["server_reported_seconds"]["observations"] == 0


def test_a_job_already_finished_at_the_first_poll_is_censored() -> None:
    clock = Clock()
    adapter = _mindgraph(FakeMindGraph(polls_until_done=0), clock)
    adapter.reset("world")
    adapter.observe(_event("s1", 5, "The launch date is April 11."), 5)
    adapter.close_session("s1", 6)
    adapter.retrieve("launch date", RetrievalBudget(8, 1200), 9)

    timing = adapter.usage_report().metadata["capture_timing"]

    assert (timing["measured"], timing["censored"]) == (0, 1)
    assert timing["ready_seconds"]["p50"] is None


def test_reset_starts_a_new_timer_for_each_trial() -> None:
    clock = Clock()
    adapter = _mindgraph(FakeMindGraph(polls_until_done=1), clock)
    adapter.reset("world")
    adapter.observe(_event("s1", 5, "The launch date is April 11."), 5)
    adapter.close_session("s1", 6)
    adapter.retrieve("launch date", RetrievalBudget(8, 1200), 9)
    adapter.reset("world-2")

    assert adapter.usage_report().metadata["capture_timing"]["submitted"] == 0


def test_job_seconds_needs_two_parseable_timestamps() -> None:
    assert _job_seconds(
        {"started_at": "2026-11-17T10:00:00Z", "finished_at": "2026-11-17T10:00:42Z"}
    ) == 42.0
    assert _job_seconds(
        {"started_at": "2026-11-17T10:00:00+00:00", "completed_at": "2026-11-17T10:01:00+00:00"}
    ) == 60.0
    assert _job_seconds({"started_at": "2026-11-17T10:00:00Z"}) is None
    assert _job_seconds({"started_at": "yesterday", "finished_at": "today"}) is None
    assert _job_seconds(
        {"started_at": "2026-11-17T10:01:00Z", "finished_at": "2026-11-17T10:00:00Z"}
    ) is None
    assert _job_seconds(None) is None


def test_supermemory_natural_reports_capture_timing() -> None:
    clock = Clock()
    server = FakeSupermemory(polls_until_done=2)
    adapter = _supermemory_adapter(server, clock)
    adapter.reset("world")
    adapter.observe(_event("s1", 5, "The launch date is April 11."), 5)
    adapter.close_session("s1", 6)
    adapter.observe(_event("s2", 7, "The review date is April 10."), 7)
    adapter.retrieve("launch date", RetrievalBudget(8, 1200), 9)

    timing = adapter.usage_report().metadata["capture_timing"]

    assert (timing["submitted"], timing["ready"]) == (2, 2)
    assert timing["measured"] == 2
    assert timing["read_wait_seconds"] > 0
    # Supermemory's documented document shape has no processing time.
    assert timing["server_reported_seconds"]["observations"] == 0


def test_the_final_drain_in_usage_report_is_not_counted_as_read_wait() -> None:
    from test_mem0_natural import FakeMem0
    from test_mem0_natural import _adapter as _mem0_adapter
    from test_zep_natural import FakeZep
    from test_zep_natural import _adapter as _zep_adapter

    for adapter in (_mem0_adapter(FakeMem0(polls_until_done=2)), _zep_adapter(FakeZep())):
        adapter.reset("world")
        adapter.observe(_event("s1", 1, "The vault code is ORCHID-11."), 1)
        adapter.close_session("s1", 2)

        usage = adapter.usage_report()
        timing = usage.metadata["capture_timing"]

        assert usage.read_operations == 0
        assert timing["submitted"] == 1
        assert timing["reads_waited"] == 0, adapter.adapter_name
        assert timing["read_wait_seconds"] is None, adapter.adapter_name
