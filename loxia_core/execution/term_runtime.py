# SPDX-License-Identifier: MIT OR Apache-2.0
"""Terminal host state for the `term.*` primitives (ADR-0166).

`term.raw` is process-wide state (termios), so it hangs off the interpreter like the
file table. The C runtime owns the same contract in `runtime/term.c`; keep the messages
and the timeout/EOF convention in sync.
"""

from __future__ import annotations

import atexit
import contextlib
import os
import select
import signal
import sys
import termios
from typing import Any

from loxia_core.diagnostics.errors import NativeError


class TermState:
    """Saved termios for one interpreter; raw mode is idempotent."""

    def __init__(self) -> None:
        self.saved: list[Any] | None = None
        self.active = False
        self._handlers: dict[int, Any] = {}

    def enable(self) -> None:
        if self.active:
            return
        try:
            saved = termios.tcgetattr(0)
        except (OSError, termios.error):
            raise NativeError("term.raw() requires a terminal.") from None
        raw = [
            saved[0],
            saved[1],
            saved[2],
            saved[3],
            saved[4],
            saved[5],
            list(saved[6]),
        ]
        raw[0] &= ~(termios.BRKINT | termios.ICRNL | termios.INPCK | termios.ISTRIP | termios.IXON)
        raw[1] &= ~termios.OPOST
        raw[2] |= termios.CS8
        raw[3] &= ~(termios.ECHO | termios.ICANON | termios.IEXTEN | termios.ISIG)
        raw[6][termios.VMIN] = 0
        raw[6][termios.VTIME] = 0
        try:
            termios.tcsetattr(0, termios.TCSAFLUSH, raw)
        except (OSError, termios.error):
            raise NativeError("term.raw() requires a terminal.") from None
        self.saved = saved
        self.active = True
        atexit.register(self.restore)
        self._install_signals()

    def _install_signals(self) -> None:
        for number in (signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT):
            self._handlers[number] = signal.getsignal(number)
            signal.signal(number, self._on_signal)

    def _restore_signals(self) -> None:
        for number, handler in self._handlers.items():
            signal.signal(number, handler)
        self._handlers.clear()

    def _on_signal(self, number: int, _frame: object) -> None:
        self.restore()
        previous = self._handlers.get(number, signal.SIG_DFL)
        if callable(previous):
            previous(number, None)
            return
        signal.signal(number, previous)
        os.kill(os.getpid(), number)

    def restore(self) -> None:
        if not self.active or self.saved is None:
            return
        self.active = False
        with contextlib.suppress(OSError, termios.error):
            termios.tcsetattr(0, termios.TCSAFLUSH, self.saved)
        self.saved = None
        self._restore_signals()

    def set_raw(self, enabled: bool) -> None:
        if enabled:
            self.enable()
        else:
            self.restore()


def _state(interpreter: object) -> TermState:
    state = getattr(interpreter, "term_state", None)
    if not isinstance(state, TermState):
        state = TermState()
        setattr(interpreter, "term_state", state)  # noqa: B010
    return state


def size() -> tuple[int, int]:
    """Current `(columns, rows)`; `(0, 0)` when stdout is not a terminal."""
    try:
        dimensions = os.get_terminal_size(sys.stdout.fileno())
    except (OSError, ValueError):
        return (0, 0)
    return (dimensions.columns, dimensions.lines)


def set_raw(interpreter: object, enabled: bool) -> None:
    _state(interpreter).set_raw(enabled)


def read(timeout_ms: int, max_bytes: int) -> bytes | None:
    """Reads raw bytes: `None` timeout, `b""` EOF, otherwise data (possibly partial)."""
    if timeout_ms < 0:
        raise NativeError("term.read() expects a non-negative timeout.")
    if max_bytes <= 0:
        raise NativeError("term.read() expects a positive maxBytes.")
    try:
        ready, _, _ = select.select([0], [], [], timeout_ms / 1000.0)
    except OSError:
        raise NativeError("term.read() failed.") from None
    if not ready:
        return None
    try:
        return os.read(0, max_bytes)
    except BlockingIOError:
        # `select` said readable but another reader won the race; the C runtime
        # treats EAGAIN/EWOULDBLOCK as timeout, so the oracle must too.
        return None
    except OSError:
        raise NativeError("term.read() failed.") from None
