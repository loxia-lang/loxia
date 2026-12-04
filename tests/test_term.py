# SPDX-License-Identifier: MIT OR Apache-2.0
"""PTY contract for `term.size`, `term.raw` and `term.read` (ADR-0166).

The process is the unit: raw mode is termios on fd 0/1, and the restore contract is
observable only after exit, panic or a signal. Tests keep the slave fd open so they
can read the termios back after the child dies.
"""

from __future__ import annotations

import fcntl
import os
import pty
import select
import signal
import struct
import subprocess
import sys
import termios
import time
from collections.abc import Callable
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
ENTRYPOINT = ROOT / "main.py"
TIMEOUT = 180


def _set_size(fd: int, columns: int, rows: int) -> None:
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, columns, 0, 0))


def _spawn(
    path: Path, args: list[str], *, master: int, slave: int, cache: Path
) -> subprocess.Popen[bytes]:
    environment = dict(os.environ)
    environment["LOX_BUILD_CACHE"] = str(cache)
    environment.setdefault("NO_COLOR", "1")
    return subprocess.Popen(
        [sys.executable, str(ENTRYPOINT), *args, str(path)],
        cwd=ROOT,
        stdin=slave,
        stdout=slave,
        stderr=subprocess.PIPE,
        env=environment,
        start_new_session=True,
    )


def _read_master(master: int, timeout: float = 5.0) -> bytes:
    deadline = time.monotonic() + timeout
    output = bytearray()
    while time.monotonic() < deadline:
        ready, _, _ = select.select([master], [], [], 0.05)
        if not ready:
            continue
        try:
            chunk = os.read(master, 4096)
        except OSError:
            break
        if not chunk:
            break
        output.extend(chunk)
    return bytes(output)


def _wait_for(master: int, needle: bytes, timeout: float = 10.0) -> bytes:
    deadline = time.monotonic() + timeout
    output = bytearray()
    while time.monotonic() < deadline:
        output.extend(_read_master(master, 0.05))
        if needle in output:
            return bytes(output)
    raise AssertionError(f"timeout waiting for {needle!r}; got {bytes(output)!r}")


def _run_pty(
    tmp_path: Path,
    source: str,
    *,
    native: bool,
    action: Callable[[int, int, subprocess.Popen[bytes]], None] | None = None,
    window: tuple[int, int] = (42, 7),
) -> tuple[int, bytes, bytes, list[object], list[object]]:
    path = tmp_path / "term.lx"
    path.write_text(source, encoding="utf-8")
    master, slave = pty.openpty()
    _set_size(slave, *window)
    before = termios.tcgetattr(slave)
    args = ["run"] if native else ["run", "--engine=tree"]
    process = _spawn(path, args, master=master, slave=slave, cache=tmp_path / "cache")
    try:
        if action is not None:
            action(master, slave, process)
        process.wait(timeout=TIMEOUT)
        output = _read_master(master, 2.0)
        errors = process.stderr.read() if process.stderr is not None else b""
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=10)
        after = termios.tcgetattr(slave)
        os.close(master)
        os.close(slave)
    return process.returncode, output, errors, before, after


SIZE_RAW = """\
fn main() -> Result[Nil, String] {
  val dimensions = term.size()
  io.write("${dimensions[0]}x${dimensions[1]}\\n")
  term.raw(true)
  term.raw(false)
  io.write("done\\n")
  return Result.Ok(nil)
}
"""


@pytest.mark.parametrize(
    "native",
    [False, pytest.param(True, marks=pytest.mark.backend)],
    ids=["tree", "native"],
)
def test_term_size_and_raw_round_trip(tmp_path: Path, native: bool) -> None:
    if native:
        pytest.importorskip("llvmlite")
    code, output, errors, before, after = _run_pty(tmp_path, SIZE_RAW, native=native)
    assert code == 0, errors.decode(errors="replace")
    assert b"42x7" in output
    assert b"done" in output
    assert before == after


RAW_SLEEP = """\
fn main() -> Result[Nil, String] {
  term.raw(true)
  io.write("ready\\n")
  time.sleep(5000)
  return Result.Ok(nil)
}
"""


@pytest.mark.parametrize("signal_number", [signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT])
@pytest.mark.parametrize(
    "native",
    [False, pytest.param(True, marks=pytest.mark.backend)],
    ids=["tree", "native"],
)
def test_term_raw_is_active_until_signal_and_restored(
    tmp_path: Path, native: bool, signal_number: int
) -> None:
    if native:
        pytest.importorskip("llvmlite")

    def terminate(master: int, slave: int, process: subprocess.Popen[bytes]) -> None:
        _wait_for(master, b"ready")
        active = termios.tcgetattr(slave)
        assert not (active[3] & termios.ECHO)
        assert not (active[3] & termios.ICANON)
        process.send_signal(signal_number)

    code, _output, errors, before, after = _run_pty(
        tmp_path, RAW_SLEEP, native=native, action=terminate
    )
    assert before == after, errors.decode(errors="replace")
    assert code != 0


PANIC_RAW = """\
fn main() -> Result[Nil, String] {
  term.raw(true)
  val divisor = 0
  io.write("${1 // divisor}\\n")
  return Result.Ok(nil)
}
"""


@pytest.mark.parametrize(
    "native",
    [False, pytest.param(True, marks=pytest.mark.backend)],
    ids=["tree", "native"],
)
def test_term_raw_is_restored_on_panic(tmp_path: Path, native: bool) -> None:
    if native:
        pytest.importorskip("llvmlite")
    code, _output, errors, before, after = _run_pty(tmp_path, PANIC_RAW, native=native)
    assert code == 70, errors.decode(errors="replace")
    assert before == after


READ = """\
fn main() -> Result[Nil, String] {
  term.raw(true)
  io.write("ready\\n")
  val value = term.read(100, 8)
  term.raw(false)
  if value == nil {
    io.write("timeout\\n")
  } elif len(value) == 0 {
    io.write("eof\\n")
  } else {
    io.write("data:${len(value)}\\n")
  }
  return Result.Ok(nil)
}
"""


@pytest.mark.parametrize(
    "native",
    [False, pytest.param(True, marks=pytest.mark.backend)],
    ids=["tree", "native"],
)
def test_term_read_timeout_data_and_eof(tmp_path: Path, native: bool) -> None:
    if native:
        pytest.importorskip("llvmlite")

    def send_data(master: int, _slave: int, process: subprocess.Popen[bytes]) -> None:
        _wait_for(master, b"ready")
        os.write(master, b"abc")

    code, output, errors, _before, _after = _run_pty(
        tmp_path, READ, native=native, action=send_data
    )
    assert code == 0, errors.decode(errors="replace")
    assert b"data:3" in output

    # No writer: the timeout path.
    code, output, errors, _before, _after = _run_pty(tmp_path, READ, native=native)
    assert code == 0, errors.decode(errors="replace")
    assert b"timeout" in output


SIZE_PIPE = """\
fn main() -> Result[Nil, String] {
  val dimensions = term.size()
  io.write("${dimensions[0]},${dimensions[1]}\\n")
  return Result.Ok(nil)
}
"""


@pytest.mark.parametrize(
    "native",
    [False, pytest.param(True, marks=pytest.mark.backend)],
    ids=["tree", "native"],
)
def test_term_size_is_zero_on_a_pipe(tmp_path: Path, native: bool) -> None:
    if native:
        pytest.importorskip("llvmlite")
    path = tmp_path / "size.lx"
    path.write_text(SIZE_PIPE, encoding="utf-8")
    environment = dict(os.environ)
    environment["LOX_BUILD_CACHE"] = str(tmp_path / "cache")
    args = ["run"] if native else ["run", "--engine=tree"]
    result = subprocess.run(
        [sys.executable, str(ENTRYPOINT), *args, str(path)],
        cwd=ROOT,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=TIMEOUT,
        env=environment,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "0,0"


READ_INVALID = """\
fn main() -> Result[Nil, String] {
  try {
    term.read(-1, 8)
  } except RuntimeError as error {
    io.write("timeout: ${error.message}\\n")
  }
  try {
    term.read(100, 0)
  } except RuntimeError as error {
    io.write("bytes: ${error.message}\\n")
  }
  return Result.Ok(nil)
}
"""


@pytest.mark.parametrize(
    "native",
    [False, pytest.param(True, marks=pytest.mark.backend)],
    ids=["tree", "native"],
)
def test_term_read_validates_arguments(tmp_path: Path, native: bool) -> None:
    if native:
        pytest.importorskip("llvmlite")
    path = tmp_path / "read_invalid.lx"
    path.write_text(READ_INVALID, encoding="utf-8")
    environment = dict(os.environ)
    environment["LOX_BUILD_CACHE"] = str(tmp_path / "cache")
    args = ["run"] if native else ["run", "--engine=tree"]
    result = subprocess.run(
        [sys.executable, str(ENTRYPOINT), *args, str(path)],
        cwd=ROOT,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=TIMEOUT,
        env=environment,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "non-negative timeout" in result.stdout
    assert "positive maxBytes" in result.stdout


STD_TERM_INVALID = """\
import std.term as host

fn main() -> Result[Nil, String] {
  val result = host.read(-1, 8)
  val line = match result {
    Result.Ok(_) => "ok"
    Result.Err(error) => "${error.kind}|${error.message}"
  }
  io.write(line + "\\n")
  return Result.Ok(nil)
}
"""


@pytest.mark.parametrize(
    "native",
    [False, pytest.param(True, marks=pytest.mark.backend)],
    ids=["tree", "native"],
)
def test_std_term_maps_invalid_argument_kind(tmp_path: Path, native: bool) -> None:
    if native:
        pytest.importorskip("llvmlite")
    path = tmp_path / "std_term.lx"
    path.write_text(STD_TERM_INVALID, encoding="utf-8")
    environment = dict(os.environ)
    environment["LOX_BUILD_CACHE"] = str(tmp_path / "cache")
    args = ["run"] if native else ["run", "--engine=tree"]
    result = subprocess.run(
        [sys.executable, str(ENTRYPOINT), *args, str(path)],
        cwd=ROOT,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=TIMEOUT,
        env=environment,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "invalidArgument|term.read() expects a non-negative timeout." in result.stdout


def test_python_oracle_treats_eagain_as_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    from loxia_core.execution import term_runtime

    monkeypatch.setattr(
        "loxia_core.execution.term_runtime.select.select", lambda *_args: ([0], [], [])
    )

    def blocked(_fd: int, _count: int) -> bytes:
        raise BlockingIOError

    monkeypatch.setattr("loxia_core.execution.term_runtime.os.read", blocked)
    assert term_runtime.read(10, 8) is None


READ_EOF = """\
fn main() -> Result[Nil, String] {
  val value = term.read(1000, 8)
  if value == nil {
    io.write("timeout\\n")
  } elif len(value) == 0 {
    io.write("eof\\n")
  } else {
    io.write("data\\n")
  }
  return Result.Ok(nil)
}
"""


@pytest.mark.parametrize(
    "native",
    [False, pytest.param(True, marks=pytest.mark.backend)],
    ids=["tree", "native"],
)
def test_term_read_empty_bytes_is_eof_on_a_pipe(tmp_path: Path, native: bool) -> None:
    if native:
        pytest.importorskip("llvmlite")
    path = tmp_path / "eof.lx"
    path.write_text(READ_EOF, encoding="utf-8")
    environment = dict(os.environ)
    environment["LOX_BUILD_CACHE"] = str(tmp_path / "cache")
    args = ["run"] if native else ["run", "--engine=tree"]
    result = subprocess.run(
        [sys.executable, str(ENTRYPOINT), *args, str(path)],
        cwd=ROOT,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=TIMEOUT,
        env=environment,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "eof" in result.stdout
