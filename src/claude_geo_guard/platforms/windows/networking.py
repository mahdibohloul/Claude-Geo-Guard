"""Read the user's proxy configuration and select local routes without sending packets."""

import ctypes
import socket
from ctypes import wintypes
from dataclasses import dataclass


class ProxyConfig(ctypes.Structure):
    _fields_ = [
        ("auto_detect", wintypes.BOOL),
        ("auto_config_url", ctypes.c_void_p),
        ("proxy", ctypes.c_void_p),
        ("bypass", ctypes.c_void_p),
    ]


def check_proxy():
    settings = ProxyConfig()
    if not ctypes.windll.winhttp.WinHttpGetIEProxyConfigForCurrentUser(ctypes.byref(settings)):
        raise OSError("cannot read Windows proxy settings")
    try:
        if settings.auto_detect or settings.auto_config_url or settings.proxy:
            raise ValueError("automatic or explicit system proxy")
    finally:
        for pointer in (settings.auto_config_url, settings.proxy, settings.bypass):
            if pointer:
                ctypes.windll.kernel32.GlobalFree(ctypes.c_void_p(pointer))


@dataclass(frozen=True)
class NetworkState:
    families: tuple
    fingerprint: tuple


def snapshot():
    check_proxy()
    routes = []
    for version, family, target in (
        (4, socket.AF_INET, "1.1.1.1"),
        (6, socket.AF_INET6, "2606:4700:4700::1111"),
    ):
        try:
            with socket.socket(family, socket.SOCK_DGRAM) as probe:
                probe.connect((target, 443))
                routes.append((version, probe.getsockname()[0]))
        except OSError as error:
            if error.winerror not in (10047, 10051, 10065):
                raise
    return NetworkState(tuple(version for version, _ in routes), tuple(routes))
