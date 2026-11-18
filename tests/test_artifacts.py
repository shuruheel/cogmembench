from __future__ import annotations

import urllib.error
from pathlib import Path
from types import SimpleNamespace

import pytest

from cogmembench.artifacts import (
    ARTIFACTS_ENV,
    InsufficientDisk,
    check_free_space,
    default_artifacts_root,
    graphs_root,
    wait_for_health,
)

REPO = Path(__file__).resolve().parents[2]


def test_default_root_is_outside_the_repository(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(ARTIFACTS_ENV, raising=False)
    root = default_artifacts_root()

    assert root == Path.home() / ".local" / "share" / "cogmembench"
    assert not root.resolve().is_relative_to(REPO.resolve())


def test_the_environment_overrides_the_root(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv(ARTIFACTS_ENV, f"  {tmp_path}  ")
    assert default_artifacts_root() == tmp_path
    monkeypatch.setenv(ARTIFACTS_ENV, "   ")
    assert default_artifacts_root() == Path.home() / ".local" / "share" / "cogmembench"


def test_graphs_live_under_the_root(tmp_path: Path) -> None:
    assert graphs_root(tmp_path) == tmp_path / "graphs"
    assert graphs_root(str(tmp_path)) == tmp_path / "graphs"


def _usage(free: int, seen: list[Path]):
    def disk_usage(path):
        seen.append(Path(path))
        return SimpleNamespace(free=free)

    return disk_usage


def test_check_free_space_measures_the_nearest_existing_ancestor(tmp_path: Path) -> None:
    seen: list[Path] = []
    check_free_space(
        tmp_path / "not" / "yet", needed_bytes=10, min_free_bytes=90, disk_usage=_usage(100, seen)
    )
    assert seen == [tmp_path]


def test_check_free_space_refuses_to_leave_too_little(tmp_path: Path) -> None:
    with pytest.raises(InsufficientDisk, match="at least 90"):
        check_free_space(tmp_path, needed_bytes=11, min_free_bytes=90, disk_usage=_usage(100, []))
    with pytest.raises(InsufficientDisk):
        check_free_space(tmp_path, disk_usage=_usage((1 << 30) - 1, []))
    assert issubclass(InsufficientDisk, RuntimeError)


class _Response:
    def __init__(self, status: int) -> None:
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> None:
        return None


class _Clock:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def test_wait_for_health_polls_until_healthy() -> None:
    clock = _Clock()
    answers = [urllib.error.URLError("refused"), ConnectionResetError(), _Response(503), _Response(200)]
    urls: list[str] = []

    def opener(url, timeout):
        urls.append(url)
        answer = answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer

    wait_for_health(
        "http://127.0.0.1:1/", timeout=10, poll=0.5, opener=opener,
        sleep=clock.sleep, monotonic=clock.monotonic,
    )  # fmt: skip
    assert urls == ["http://127.0.0.1:1/health"] * 4
    assert clock.sleeps == [0.5, 0.5, 0.5]


def test_wait_for_health_times_out() -> None:
    clock = _Clock()

    def opener(url, timeout):
        raise urllib.error.URLError("refused")

    with pytest.raises(TimeoutError, match="within 2"):
        wait_for_health(
            "http://127.0.0.1:1", timeout=2, poll=0.5, opener=opener,
            sleep=clock.sleep, monotonic=clock.monotonic,
        )  # fmt: skip
    assert clock.now == pytest.approx(2.0)
