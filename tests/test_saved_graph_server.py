from __future__ import annotations

import signal
import subprocess
from pathlib import Path
from typing import Any

import pytest

from cogmembench.savedgraph.server import (
    LocalMindGraphServer,
    ServerStartError,
    UncleanShutdown,
    strip_credentials,
)


class FakeProcess:
    def __init__(self, *, exit_on_start: int | None = None, ignores_sigterm: bool = False) -> None:
        self.returncode = exit_on_start
        self.ignores_sigterm = ignores_sigterm
        self.signals: list[int] = []
        self.killed = False

    def poll(self) -> int | None:
        return self.returncode

    def send_signal(self, sig: int) -> None:
        self.signals.append(sig)
        if not self.ignores_sigterm:
            self.returncode = 0

    def wait(self, timeout: float | None = None) -> int:
        if self.returncode is None:
            if self.killed:
                self.returncode = -9
            else:
                raise subprocess.TimeoutExpired("server", timeout or 0)
        return self.returncode

    def kill(self) -> None:
        self.killed = True
        self.returncode = -9


class _Healthy:
    status = 200

    def __enter__(self) -> _Healthy:  # noqa: PYI034 - no typing.Self on 3.10
        return self

    def __exit__(self, *exc: object) -> None:
        return None


def _opener(healthy: bool):
    def opener(url: str, timeout: float) -> _Healthy:
        assert url == "http://127.0.0.1:19999/health"
        if not healthy:
            raise OSError("connection refused")
        return _Healthy()

    return opener


def _server(tmp_path: Path, process: FakeProcess, *, healthy: bool = True, **kwargs: Any):
    binary = tmp_path / "mindgraph-server"
    binary.write_bytes(b"binary")
    db = tmp_path / "work" / "db"
    db.mkdir(parents=True)
    launched: dict[str, Any] = {}

    def popen(argv, **popen_kwargs):
        launched["argv"] = argv
        launched.update(popen_kwargs)
        return process

    ticks = iter(range(0, 10_000, 10))
    server = LocalMindGraphServer(
        binary,
        db,
        port=19999,
        popen=popen,
        sleep=lambda _s: None,
        monotonic=lambda: next(ticks),
        opener=_opener(healthy),
        startup_timeout=30,
        **kwargs,
    )
    return server, launched


def test_credentials_never_reach_the_server_unless_passed(tmp_path: Path) -> None:
    env = {"PATH": "/bin", "OPENAI_API_KEY": "sk", "MINDGRAPH_TOKEN": "t", "AWS_SECRET": "s",
           "MINDGRAPH_CONTEXT_SOURCE_DEFAULT": "chunks"}
    server, launched = _server(tmp_path, FakeProcess(), env=env,
                               extra_env={"OPENROUTER_API_KEY": "explicit"})

    with server as running:
        assert running.base_url == "http://127.0.0.1:19999"

    child = launched["env"]
    assert "OPENAI_API_KEY" not in child and "MINDGRAPH_TOKEN" not in child
    assert "AWS_SECRET" not in child
    assert child["OPENROUTER_API_KEY"] == "explicit"
    assert child["MINDGRAPH_DB_PATH"] == str(tmp_path / "work" / "db")
    assert child["MINDGRAPH_PORT"] == "19999"
    assert child["MINDGRAPH_BIND"] == "127.0.0.1"
    assert child["MINDGRAPH_CONTEXT_SOURCE_DEFAULT"] == "chunks"
    assert launched["argv"] == [str(tmp_path / "mindgraph-server")]
    assert strip_credentials({"A_API_KEY": "x", "B": "y"}) == {"B": "y"}


def test_stop_sends_sigterm(tmp_path: Path) -> None:
    process = FakeProcess()
    server, _ = _server(tmp_path, process)
    server.start()
    assert server.stop() == 0
    assert process.signals == [signal.SIGTERM]
    assert server.stop() == 0  # idempotent


def test_a_server_that_ignores_sigterm_is_killed_and_reported(tmp_path: Path) -> None:
    process = FakeProcess(ignores_sigterm=True)
    server, _ = _server(tmp_path, process)
    server.start()
    with pytest.raises(UncleanShutdown):
        server.stop()
    assert process.killed


def test_a_server_that_exits_during_startup_reports_its_log(tmp_path: Path) -> None:
    server, _ = _server(tmp_path, FakeProcess(exit_on_start=3))
    server.log_path.write_text("error: database locked\n")
    with pytest.raises(ServerStartError, match="database locked"):
        server.start()


def test_a_server_that_never_becomes_healthy_is_stopped(tmp_path: Path) -> None:
    process = FakeProcess()
    server, _ = _server(tmp_path, process, healthy=False)
    with pytest.raises(ServerStartError, match="not healthy"):
        server.start()
    assert process.signals == [signal.SIGTERM]


def test_the_database_and_binary_must_exist(tmp_path: Path) -> None:
    binary = tmp_path / "bin"
    binary.write_bytes(b"x")
    with pytest.raises(ValueError, match="database"):
        LocalMindGraphServer(binary, tmp_path / "missing")
    with pytest.raises(ValueError, match="binary"):
        LocalMindGraphServer(tmp_path / "nobin", tmp_path)
