"""Inspect same-user processes with libproc and revalidate immediately before kill."""

import ctypes
import os
import signal
import struct
import time
import ipaddress
import re
import subprocess
from dataclasses import dataclass
from functools import lru_cache

# proc_bsdinfo from Darwin sys/proc_info.h, PROC_PIDTBSDINFO.
PROC_UID_ONLY = 4
BSD = struct.Struct("=12I48s6I2Q")


@lru_cache
def lib():
    library = ctypes.CDLL("/usr/lib/libproc.dylib")
    library.proc_pidinfo.argtypes = [
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_uint64,
        ctypes.c_void_p,
        ctypes.c_int,
    ]
    library.proc_pidpath.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
    library.proc_listpids.argtypes = [
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_void_p,
        ctypes.c_int,
    ]
    return library


@dataclass(frozen=True)
class Process:
    pid: int
    start: tuple
    parent: int
    executable: str


def inspect(pid):
    data = ctypes.create_string_buffer(BSD.size)
    if lib().proc_pidinfo(pid, 3, 0, data, BSD.size) != BSD.size:
        return None
    fields = BSD.unpack(data.raw)
    if fields[3] != pid or fields[5] != os.getuid() or fields[7] != os.getuid():
        return None
    path = ctypes.create_string_buffer(4096)
    if lib().proc_pidpath(pid, path, len(path)) <= 0:
        return None
    return Process(pid, fields[-2:], fields[4], os.fsdecode(path.value))


def scan(binaries, previous=()):
    capacity = 256
    while True:
        pids = (ctypes.c_int * capacity)()
        size = lib().proc_listpids(PROC_UID_ONLY, os.getuid(), pids, ctypes.sizeof(pids))
        if size <= 0:
            raise OSError("could not enumerate user processes")
        if size < ctypes.sizeof(pids):
            break
        capacity *= 2
    processes = [
        p for pid in pids[: size // 4] if pid > 1 and pid != os.getpid() and (p := inspect(pid))
    ]
    known = {(p.pid, p.start, p.executable) for p in previous}
    selected = {
        p.pid: p
        for p in processes
        if p.executable in binaries or (p.pid, p.start, p.executable) in known
    }
    while True:
        children = {
            p.pid: p
            for p in processes
            if p.pid not in selected
            and p.parent in selected
            and p.start >= selected[p.parent].start
        }
        if not children:
            return list(selected.values())
        selected.update(children)


def send(p, sig):
    current = inspect(p.pid)
    if current and (current.start, current.executable) == (p.start, p.executable):
        try:
            os.kill(p.pid, sig)
            return True
        except ProcessLookupError:
            pass
    return False


def expand(processes):
    return scan(frozenset(), processes)


def interface(process, binaries):
    try:
        result = subprocess.run(
            ["/bin/ps", "-ww", "-p", str(process.pid), "-o", "command="],
            capture_output=True,
            text=True,
            timeout=2,
        )
    except (OSError, subprocess.SubprocessError):
        return False  # Unknown workers cannot be left sending during a confirmed failure.
    if result.returncode:
        return False
    options = dict(re.findall(r"--([\w-]+)=([^\s]+)", result.stdout))
    kind = options.get("type")
    if process.executable in binaries:
        return kind in {None, "renderer", "gpu-process"}
    # Helpers in the registered app bundle draw its window; embedded Code and
    # unrecognized helpers remain paused. Network utilities never count as UI.
    bundles = {
        binary.split("/Contents/MacOS/")[0] for binary in binaries if "/Contents/MacOS/" in binary
    }
    return kind in {"renderer", "gpu-process"} and any(
        process.executable.startswith(bundle + "/Contents/Frameworks/") for bundle in bundles
    )


def pause(processes, binaries=frozenset()):
    return [p for p in expand(processes) if not interface(p, binaries) and send(p, signal.SIGSTOP)]


def resume(processes):
    for process in processes:
        send(process, signal.SIGCONT)


def connected(processes):
    failure = None
    for process in processes:
        current = inspect(process.pid)
        if not current or (current.start, current.executable) != (
            process.start,
            process.executable,
        ):
            continue
        try:
            result = subprocess.run(
                ["/usr/sbin/lsof", "-nP", "-a", "-p", str(process.pid), "-i", "-F", "nT"],
                capture_output=True,
                text=True,
                timeout=2,
            )
        except (OSError, subprocess.SubprocessError) as error:
            failure = error
            continue
        if result.stderr or result.returncode not in {0, 1}:
            failure = OSError("socket inspection unavailable")
            continue
        for line in result.stdout.splitlines():
            if not line.startswith("n") or "->" not in line:
                continue
            remote = line.split("->", 1)[1].rsplit(":", 1)[0].strip("[]")
            try:
                address = ipaddress.ip_address(remote.split("%", 1)[0])
            except ValueError:
                failure = OSError("unrecognized socket address")
                continue
            address = getattr(address, "ipv4_mapped", None) or address
            if not (address.is_loopback or address.is_unspecified or address.is_link_local):
                return [process]
    if failure is not None:
        raise OSError("socket inspection unavailable") from failure
    return []


def halt(processes, timeout=2):
    stopped = {}
    pending = list(processes)
    for _ in range(20):
        fresh = [p for p in pending if (p.pid, p.start) not in stopped]
        if not fresh:
            break
        for process in fresh:
            if send(process, signal.SIGSTOP):
                stopped[process.pid, process.start] = process
        pending = expand(list(stopped.values()))
    for process in stopped.values():
        send(process, signal.SIGKILL)
    deadline = time.monotonic() + timeout
    while True:
        survivors = [
            p
            for p in stopped.values()
            if (now := inspect(p.pid)) is not None and now.start == p.start
        ]
        if not survivors or time.monotonic() >= deadline:
            return survivors
        time.sleep(0.02)


def terminate(processes, grace=5, stop=None):
    """Compatibility entry point: stop traffic before closing; never run a grace period."""
    return halt(processes)
