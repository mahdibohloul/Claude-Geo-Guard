"""Reject local overrides for first-party Claude domains before contacting them."""

import sys
from pathlib import Path

DOMAINS = ("claude.ai", "claude.com", "anthropic.com")


def system_directory():
    import ctypes

    buffer = ctypes.create_unicode_buffer(32768)
    length = ctypes.windll.kernel32.GetSystemDirectoryW(buffer, len(buffer))
    if not 0 < length < len(buffer):
        raise OSError("cannot locate the Windows system directory")
    return Path(buffer.value)


def check_hosts(path=None):
    if path is None:
        path = (
            system_directory() / "drivers/etc/hosts"
            if sys.platform == "win32"
            else Path("/etc/hosts")
        )
    for line in path.read_bytes().splitlines():
        fields = line.partition(b"#")[0].split()
        for alias in fields[1:]:
            name = alias.lower().rstrip(b".")
            for domain in DOMAINS:
                suffix = domain.encode("ascii")
                if name == suffix or name.endswith(b"." + suffix):
                    raise ValueError("protected domain overridden in /etc/hosts")
