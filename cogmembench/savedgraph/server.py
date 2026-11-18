"""A mindgraph-server process on a loopback port, opened on an existing database directory.

Used only to read a saved graph (``replay-graph`` and ``saved-graphs verify --open``). It is
not the campaign launcher: that one refuses an existing database, this one requires one.

Provider credentials (``*_KEY``, ``*_TOKEN``, ``*_SECRET``, ``*_PASSWORD``; the list is
``store.CREDENTIAL_SUFFIXES``) are removed from the server's environment. A key reaches the server only through ``extra_env``, which the commands fill from
an explicit ``--server-env``. A replay server still embeds each query, so with a key it spends.
"""

from __future__ import annotations

import os
import signal
import socket
import subprocess
import time
import urllib.error
import urllib.request
import weakref
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from ..artifacts import wait_for_health
from .store import CREDENTIAL_SUFFIXES, file_sha256


class ServerStartError(RuntimeError):
    """The server exited or never became healthy."""


class UncleanShutdown(RuntimeError):
    """The server did not exit after SIGTERM and was killed."""


def strip_credentials(env: Mapping[str, str]) -> dict[str, str]:
    return {key: value for key, value in env.items() if not key.endswith(CREDENTIAL_SUFFIXES)}


def credential_keys(env: Mapping[str, str]) -> list[str]:
    return sorted(key for key in env if key.endswith(CREDENTIAL_SUFFIXES))


def free_loopback_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


class _ExitedDuringStartup(Exception):
    def __init__(self, code: int) -> None:
        super().__init__(code)
        self.code = code


def _terminate(process: subprocess.Popen) -> None:
    if process.poll() is None:
        process.kill()


class LocalMindGraphServer:
    """Start, health-check and stop one server; usable as a context manager."""

    def __init__(
        self,
        binary: Path,
        db_path: Path,
        *,
        port: int | None = None,
        env: Mapping[str, str] | None = None,
        extra_env: Mapping[str, str] | None = None,
        log_path: Path | None = None,
        startup_timeout: float = 60.0,
        stop_timeout: float = 30.0,
        popen: Callable[..., Any] = subprocess.Popen,
        monotonic: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        opener: Callable[..., Any] = urllib.request.urlopen,
    ) -> None:
        self.binary = Path(binary)
        self.db_path = Path(db_path)
        if not self.db_path.is_dir():
            raise ValueError(f"database directory not found: {self.db_path}")
        if not self.binary.is_file():
            raise ValueError(f"server binary not found: {self.binary}")
        self.port = port or free_loopback_port()
        self.base_url = f"http://127.0.0.1:{self.port}"
        self.binary_sha256 = file_sha256(self.binary)
        self._env = dict(env if env is not None else os.environ)
        self._extra_env = dict(extra_env or {})
        self.log_path = Path(log_path) if log_path else self.db_path.parent / "server.log"
        self.startup_timeout = startup_timeout
        self.stop_timeout = stop_timeout
        self._popen = popen
        self._monotonic = monotonic
        self._sleep = sleep
        self._opener = opener
        self.process: Any = None
        self._log_handle: Any = None
        self._finalizer: Any = None

    def child_env(self) -> dict[str, str]:
        env = strip_credentials(self._env)
        env.update(
            {
                "MINDGRAPH_BIND": "127.0.0.1",
                "MINDGRAPH_DB_PATH": str(self.db_path),
                "MINDGRAPH_PORT": str(self.port),
            }
        )
        env.update(self._extra_env)
        return env

    def _log_tail(self, lines: int = 20) -> str:
        try:
            return "\n".join(self.log_path.read_text(errors="replace").splitlines()[-lines:])
        except OSError:
            return ""

    def start(self) -> str:
        if self.process is not None:
            raise RuntimeError("server already started")
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self._log_handle = self.log_path.open("ab")
        self.process = self._popen(
            [str(self.binary)],
            env=self.child_env(),
            stdout=self._log_handle,
            stderr=subprocess.STDOUT,
        )
        self._finalizer = weakref.finalize(self, _terminate, self.process)

        def pause(seconds: float) -> None:
            code = self.process.poll()
            if code is not None:
                raise _ExitedDuringStartup(code)
            self._sleep(seconds)

        try:
            pause(0)
            wait_for_health(
                self.base_url,
                timeout=self.startup_timeout,
                poll=0.25,
                opener=self._opener,
                sleep=pause,
                monotonic=self._monotonic,
            )
        except _ExitedDuringStartup as exited:
            self._close_log()
            raise ServerStartError(
                f"server exited with code {exited.code} during startup; log tail:\n"
                f"{self._log_tail()}"
            ) from None
        except TimeoutError:
            self.stop()
            raise ServerStartError(
                f"server not healthy within {self.startup_timeout:.0f}s; log tail:\n"
                f"{self._log_tail()}"
            ) from None
        return self.base_url

    def _close_log(self) -> None:
        if self._log_handle is not None:
            self._log_handle.close()
            self._log_handle = None

    def stop(self) -> int:
        process = self.process
        if process is None:
            return 0
        try:
            if process.poll() is None:
                process.send_signal(signal.SIGTERM)
                try:
                    code = process.wait(timeout=self.stop_timeout)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                    raise UncleanShutdown(
                        f"server did not exit within {self.stop_timeout:.0f}s of SIGTERM; killed"
                    ) from None
            else:
                code = process.returncode
        finally:
            self._close_log()
            if self._finalizer is not None:
                self._finalizer.detach()
            self.process = None
        return int(code)

    def __enter__(self) -> LocalMindGraphServer:  # noqa: PYI034 - no typing.Self on 3.10
        self.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self.stop()
