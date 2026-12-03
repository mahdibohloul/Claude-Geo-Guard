"""A private, nonblocking FIFO carries only coalescing verification hints."""

import os
import select
import stat
import threading

from .storage import lock
from .verdict_cache import _write


def _open(path, access):
    fd = os.open(path, os.O_NONBLOCK | os.O_NOFOLLOW | access)
    info = os.fstat(fd)
    if not stat.S_ISFIFO(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        os.close(fd)
        raise OSError("unsafe hook wake channel")
    return fd


def hint(paths):
    try:
        # Concurrent hooks share a single hint for the latched incident. A
        # hook-local proxy failure has no shared latch and sends its own hint.
        with lock(paths.verdict.with_name("verdict.lock")):
            shared = paths.verdict_hold.exists()
            if shared and paths.verdict_hold.read_text() == "hinted\n":
                return
            fd = _open(paths.hook_wake, os.O_WRONLY)
            try:
                os.write(fd, b"!")
            finally:
                os.close(fd)
            if shared:
                _write(paths.verdict_hold, "hinted\n")
    except OSError:
        pass  # No monitor is needed for standalone hooks to recover.


class Listener:
    def __init__(self, paths, callback):
        self.path = paths.hook_wake
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        try:
            os.mkfifo(self.path, 0o600)
        except FileExistsError:
            pass
        self.fd = _open(self.path, os.O_RDWR)
        self.reader, self.writer = os.pipe()
        self.callback = callback
        self.worker = threading.Thread(target=self._run, daemon=True)
        self.worker.start()

    def _run(self):
        while True:
            ready, _, _ = select.select([self.fd, self.reader], [], [])
            if self.reader in ready:
                return
            if self.fd in ready:
                os.read(self.fd, 65536)
                self.callback()

    def close(self):
        os.write(self.writer, b"!")
        self.worker.join()
        for fd in (self.fd, self.reader, self.writer):
            os.close(fd)
        self.path.unlink(missing_ok=True)
