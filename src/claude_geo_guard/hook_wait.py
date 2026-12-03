"""Keep the host's original operation pending; never save or replay its input."""

import time

from . import config, verdict_cache
from .hook_wake import hint

WAIT_SECONDS = 1


def wait(paths, checker, sleep=time.sleep):
    waiting = False
    while True:
        try:
            enabled = config.load(paths)["enabled"]
        except (OSError, ValueError):
            enabled = True  # A broken policy waits for repair, never releases.
            decision = verdict_cache.current(paths, checker)
        else:
            if not enabled:
                verdict_cache.disabled(paths)
                return
            decision = verdict_cache.current(paths, checker)
        if decision == "allow" or (decision == "unverified" and not waiting):
            return
        if not waiting:
            waiting = True
            hint(paths)
        # current() has released the shared lock before this sleep. Only active
        # waiters do recurring work; the healthy shell path still starts no Python.
        sleep(WAIT_SECONDS)
