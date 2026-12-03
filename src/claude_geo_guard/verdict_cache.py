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


def store(paths, verdict, seconds):
    kind = state(verdict)
    if kind == "deny":
        if not paths.verdict_hold.exists():
            _write(paths.verdict_hold, "hold\n")
    elif kind == "allow":
        paths.verdict_hold.unlink(missing_ok=True)
    elif paths.verdict_hold.exists():
        kind = "deny"
    expires = int(time.time()) + seconds
    _write(paths.verdict, f"{expires} {kind}\n")


def clear(paths):
    try:
        paths.verdict.unlink(missing_ok=True)
    except OSError:
        pass


def disabled(paths):
    """An explicit disable ends the incident, including after a later re-enable."""
    with lock(paths.verdict.with_name("verdict.lock")):
        # Revalidate after waiting for a potentially slow concurrent check.
        from . import config

        if not config.load(paths)["enabled"]:
            clear(paths)
            paths.verdict_hold.unlink(missing_ok=True)


def _write(path, text):
    # A disposable cache: no fsync, so frequent monitor updates cost no disk flushes.
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".verdict-", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as stream:
            stream.write(text)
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
        info = paths.verdict.stat()
        for source in (paths.guard_config, HOSTS):
            try:
                if source.stat().st_mtime_ns >= info.st_mtime_ns:
                    return None  # Policy or name resolution changed after this check.
            except FileNotFoundError:
                return None
        expires, kind, *_ = paths.verdict.read_text().rstrip("\n").split(" ", 2)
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
    with lock(paths.verdict.with_name("verdict.lock")):
        entry = read(paths)
        if entry is not None and (entry.expires > time.time() or entry.written >= started):
            return entry.state
        verdict = checker()
        try:
            store(paths, verdict, HOOK_SECONDS)
        except OSError:
            pass
        return "deny" if paths.verdict_hold.exists() else state(verdict)
