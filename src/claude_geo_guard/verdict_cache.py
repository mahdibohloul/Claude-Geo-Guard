"""The latest connection verdict, shared by the monitor and concurrent hooks.

One line that the hook wrapper reads without starting Python:
"<expiry epoch seconds> <allow|unverified|deny>". Confirmed failures remain
latched until a passing check. Transient results cannot clear an active
incident, including across monitor restarts.
"""

import os
import tempfile
import time
from pathlib import Path
from typing import NamedTuple

from . import config
from .checker import DEADLINE_SECONDS
from .storage import lock

HOOK_SECONDS = 15
# The monitor's next check starts one interval after the previous one finished.
MONITOR_SLACK_SECONDS = DEADLINE_SECONDS
PROXIES = ("http_proxy", "https_proxy", "all_proxy", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY")
HOSTS = Path("/etc/hosts")
STATES = ("allow", "unverified", "deny")


def state(verdict):
    if verdict.allowed:
        return "allow"
    return "unverified" if verdict.transient else "deny"


def store(paths, verdict, seconds, started_ns=None):
    kind = state(verdict)
    if kind == "deny":
        if not paths.verdict_hold.exists():
            _write(paths.verdict_hold, "hold\n")
    elif kind == "allow" and started_ns is not None:
        for source in (paths.guard_config, HOSTS):
            try:
                if source.stat().st_mtime_ns >= started_ns:
                    return "deny"
            except OSError:
                return "deny"
        try:
            if paths.verdict_hold.stat().st_mtime_ns >= started_ns:
                return "deny"  # This check predates the incident it would clear.
            if paths.verdict.stat().st_mtime_ns >= started_ns:
                return "deny"  # A more recent check still found the incident active.
        except FileNotFoundError:
            pass
    elif kind == "unverified" and paths.verdict_hold.exists():
        kind = "deny"
    if kind == "deny":
        seconds = min(seconds, HOOK_SECONDS)
    expires = int(time.time() + seconds)
    _write(paths.verdict, f"{expires} {kind}\n", started_ns if kind != "deny" else None)
    if kind == "allow":
        paths.verdict_hold.unlink(missing_ok=True)
    return kind


def clear(paths):
    try:
        paths.verdict.unlink(missing_ok=True)
    except OSError:
        pass


def hold_invalid_policy(paths):
    """Latch the invalid policy for later hooks, even after an inconclusive repair."""
    with lock(paths.verdict.with_name("verdict.lock")):
        try:
            config.load(paths)
        except (ValueError, OSError):
            if not paths.verdict_hold.exists():
                _write(paths.verdict_hold, "hold\n")
            clear(paths)


def disabled(paths):
    """An explicit disable ends the incident, including after a later re-enable."""
    with lock(paths.verdict.with_name("verdict.lock")):
        # Revalidate after waiting for a potentially slow concurrent check.
        if not config.load(paths)["enabled"]:
            clear(paths)
            paths.verdict_hold.unlink(missing_ok=True)
            return True
        return False


def _write(path, text, checked_ns=None):
    # A disposable cache: no fsync, so frequent monitor updates cost no disk flushes.
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".verdict-", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as stream:
            stream.write(text)
        # Use the same clock as check start times. Filesystem-assigned mtimes
        # can lag the write on Linux, reversing the order of overlapping checks.
        stamp = time.time_ns() if checked_ns is None else checked_ns
        os.utime(name, ns=(stamp, stamp))
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


class Entry(NamedTuple):
    state: str
    written: float
    expires: int


def read(paths):
    try:
        with paths.verdict.open() as stream:
            info = os.fstat(stream.fileno())
            line = stream.readline()
        for source in (paths.guard_config, HOSTS):
            try:
                if source.stat().st_mtime_ns >= info.st_mtime_ns:
                    return None  # Policy or name resolution changed after this check.
            except FileNotFoundError:
                return None
        expires, kind, *_ = line.rstrip("\n").split(" ", 2)
        expires = int(expires)
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    if kind not in STATES:
        return None
    if paths.verdict_hold.exists():
        kind = "deny"
    return Entry(kind, info.st_mtime, expires)


def current(paths, checker, environ=None):
    """Return the decision for a hook. Parallel hooks share one check."""
    env = os.environ if environ is None else environ
    if any(env.get(name) for name in PROXIES):
        verdict = checker()  # Denied locally from this process's environment, no request.
        return "deny" if paths.verdict_hold.exists() else state(verdict)
    entry = read(paths)
    if entry is not None and entry.expires > time.time():
        return entry.state
    started = time.time()
    # Elect one hook to probe, while letting the monitor publish its own check
    # and continue maintaining a pause throughout this hook's network I/O.
    with lock(paths.verdict.with_name("hook-probe.lock")):
        entry = read(paths)
        if entry is not None and (entry.expires > time.time() or entry.written >= started):
            return entry.state
        checked_ns = time.time_ns()
        verdict = checker()
        try:
            with lock(paths.verdict.with_name("verdict.lock")):
                decision = store(paths, verdict, HOOK_SECONDS, checked_ns)
                if decision != "deny" and read(paths) is None:
                    return "deny"  # Policy or hosts changed during this check.
                return decision
        except OSError:
            pass
        return "deny" if paths.verdict_hold.exists() else state(verdict)
