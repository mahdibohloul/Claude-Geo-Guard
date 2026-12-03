"""Silent synchronous waits, shared incidents and event-driven monitor hints."""

import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock

import pytest

from claude_geo_guard import config, hook_wait, monitor, verdict_cache
from claude_geo_guard.checker import Verdict
from claude_geo_guard.hook_wake import Listener, hint
from claude_geo_guard.storage import atomic_write, json_bytes

PASS = Verdict(True, "verified", {4: "GB"}, "GB")
FAIL = Verdict(False, "mismatch", {4: "FR"}, "GB")
OFFLINE = Verdict(False, "unreachable", {}, "GB", transient=True)


def prepare(paths):
    atomic_write(paths.guard_config, json_bytes(config.DEFAULTS))
    os.utime(paths.guard_config, (1, 1))


def test_wait_latches_failure_until_a_pass(isolated, monkeypatch):
    prepare(isolated)
    results = iter([FAIL, OFFLINE, FAIL, PASS])
    probe = Mock(side_effect=lambda: next(results))
    wake = Mock()
    monkeypatch.setattr(hook_wait, "hint", wake)
    sleeps = []

    def sleep(seconds):
        sleeps.append(seconds)
        isolated.verdict.unlink(missing_ok=True)

    hook_wait.wait(isolated, probe, sleep)
    assert len(sleeps) == 3 and probe.call_count == 4
    wake.assert_called_once_with(isolated)
    assert not isolated.verdict_hold.exists()


def test_initial_transient_allows_without_wait_or_hint(isolated, monkeypatch):
    prepare(isolated)
    wake, sleep = Mock(), Mock()
    monkeypatch.setattr(hook_wait, "hint", wake)
    hook_wait.wait(isolated, lambda: OFFLINE, sleep)
    wake.assert_not_called()
    sleep.assert_not_called()


def test_parallel_waiters_share_probe_and_do_not_lose_failure(isolated):
    prepare(isolated)
    verdict_cache.store(isolated, FAIL, 0)
    probe = Mock(return_value=OFFLINE)
    with ThreadPoolExecutor(12) as pool:
        decisions = list(pool.map(lambda _: verdict_cache.current(isolated, probe, {}), range(12)))
    assert decisions == ["deny"] * 12
    assert probe.call_count == 1
    # Clearing the disposable verdict on monitor shutdown retains the incident.
    verdict_cache.clear(isolated)
    assert verdict_cache.current(isolated, probe, {}) == "deny"


def test_proxy_wait_cannot_use_a_monitor_pass(isolated, monkeypatch):
    prepare(isolated)
    monkeypatch.setenv("HTTPS_PROXY", "http://localhost:1")
    verdict_cache.store(isolated, PASS, 100)
    probe = Mock(side_effect=[FAIL, FAIL, PASS])
    sleep = Mock()
    hook_wait.wait(isolated, probe, sleep)
    assert probe.call_count == 3 and sleep.call_count == 2


def test_disabled_and_repaired_policy_release_wait(isolated):
    prepare(isolated)
    probe = Mock(return_value=FAIL)

    def disable(_):
        atomic_write(isolated.guard_config, json_bytes(dict(config.DEFAULTS, enabled=False)))

    hook_wait.wait(isolated, probe, disable)
    assert probe.call_count == 1
    atomic_write(isolated.guard_config, b"{")

    def repair(_):
        atomic_write(isolated.guard_config, json_bytes(config.DEFAULTS))

    probe.return_value = PASS
    hook_wait.wait(isolated, probe, repair)
    assert not isolated.verdict_hold.exists()


def test_hint_wakes_unchanged_routes_and_coalesces_followup(isolated):
    wake = monitor.Wake()
    listener = Listener(isolated, wake.verify)
    try:
        hint(isolated)
        assert wake.sleep(2)
        assert wake.verification_due()
        # A hint during an in-flight check survives for one follow-up check.
        for _ in range(10):
            wake.verify()
        assert wake.verification_due()
        assert not wake.verification_due()
        probe = Mock(return_value=PASS)
        monitor.tick(set(), scanner=lambda *_: [], checker=probe, check_due=True)
        probe.assert_not_called()  # Nothing protected: no Desktop probe.
    finally:
        listener.close()
    assert not isolated.hook_wake.exists()
    hint(isolated)  # An absent monitor never blocks.


def test_channel_is_private_and_idle_does_no_work(isolated):
    callback = Mock()
    listener = Listener(isolated, callback)
    try:
        time.sleep(0.1)
        callback.assert_not_called()
        assert isolated.hook_wake.stat().st_mode & 0o077 == 0
        assert listener.worker.is_alive()
    finally:
        listener.close()
    assert not listener.worker.is_alive()


def test_shared_incident_sends_one_hint_and_rearms_after_a_pass(isolated):
    prepare(isolated)
    callback = Mock()
    listener = Listener(isolated, callback)
    try:
        verdict_cache.store(isolated, FAIL, 15)
        with ThreadPoolExecutor(12) as pool:
            list(pool.map(lambda _: hint(isolated), range(12)))
        deadline = time.monotonic() + 2
        while callback.call_count < 1 and time.monotonic() < deadline:
            time.sleep(0.01)
        assert callback.call_count == 1
        verdict_cache.store(isolated, OFFLINE, 15)
        hint(isolated)
        assert callback.call_count == 1
        verdict_cache.store(isolated, PASS, 15)
        verdict_cache.store(isolated, FAIL, 15)
        hint(isolated)
        deadline = time.monotonic() + 2
        while callback.call_count < 2 and time.monotonic() < deadline:
            time.sleep(0.01)
        assert callback.call_count == 2
    finally:
        listener.close()


def test_wake_does_not_lose_hints_under_concurrency():
    wake = monitor.Wake()
    thread = threading.Thread(target=wake.verify)
    thread.start()
    thread.join()
    assert wake.sleep(0)
    assert wake.verification_due()


def test_unsafe_channel_is_rejected(isolated):
    isolated.hook_wake.parent.mkdir(parents=True)
    isolated.hook_wake.write_text("not a FIFO")
    with pytest.raises(OSError, match="unsafe"):
        Listener(isolated, Mock())


def test_monitor_forces_followup_on_same_route_without_moving_deadline(isolated, monkeypatch):
    from types import SimpleNamespace
    from claude_geo_guard.platforms.linux.processes import Process

    prepare(isolated)
    wake = monitor.Wake()
    monkeypatch.setattr(monitor, "Wake", lambda: wake)
    monkeypatch.setattr(monitor.signal, "signal", Mock())
    monkeypatch.setattr(monitor, "RouteWatch", Mock())
    coverage = SimpleNamespace(binaries={"/disposable/app"}, refresh=lambda: None)
    monkeypatch.setattr(monitor, "Coverage", lambda _: coverage)
    connectivity = monitor.Connectivity(routes=lambda: SimpleNamespace(fingerprint="same"))
    monkeypatch.setattr(monitor, "Connectivity", lambda **_: connectivity)
    app = Process(42, 1, 1, "/disposable/app")
    ticks, sleeps = [], []
    original_tick, original_rest = monitor.tick, monitor._rest

    def probe():
        ticks.append(1)
        if len(ticks) < 3:
            # Simulate a hint received during network I/O. Several hints coalesce.
            for _ in range(10):
                wake.verify()
        else:
            wake.halt()
        return Verdict(True, "verified", {4: "GB"}, "GB", fingerprint="same")

    def tick(*args, **kwargs):
        return original_tick(*args, **dict(kwargs, scanner=lambda *_: [app]))

    def rest(wake, seconds, quarantine):
        sleeps.append(seconds)
        return original_rest(wake, seconds, quarantine)

    monkeypatch.setattr(monitor, "check", probe)
    monkeypatch.setattr(monitor, "tick", tick)
    monkeypatch.setattr(monitor, "_rest", rest)
    monitor.run(isolated)
    assert len(ticks) == 3
    assert 0 < sleeps[2] <= sleeps[1] <= sleeps[0] == config.DEFAULTS["interval"]
    assert not isolated.hook_wake.exists()


def test_inflight_monitor_pass_cannot_clear_new_hook_incident(isolated):
    prepare(isolated)
    old_check = monitor._sharer(isolated, 15)
    verdict_cache.store(isolated, FAIL, 2.5)
    old_check(PASS)
    assert verdict_cache.read(isolated).state == "deny"
    assert isolated.verdict_hold.exists()


def test_policy_edit_during_pass_does_not_clear_hold(isolated):
    prepare(isolated)
    verdict_cache.store(isolated, FAIL, 0)
    start = time.time_ns()
    os.utime(isolated.guard_config, ns=(start + 1, start + 1))
    assert verdict_cache.store(isolated, PASS, 15, start) == "deny"
    assert isolated.verdict_hold.exists()


def test_fractional_monitor_interval_produces_readable_cache(isolated):
    prepare(isolated)
    monitor._sharer(isolated, 5.5)(PASS)
    assert verdict_cache.read(isolated).state == "allow"


def test_invalid_policy_then_offline_keeps_new_hooks_waiting(isolated):
    prepare(isolated)
    verdict_cache.store(isolated, PASS, 60)
    isolated.guard_config.write_text("{")
    os.utime(isolated.guard_config, (1, 1))  # Older mtime cannot mask a known parse failure.

    def repair(_):
        atomic_write(isolated.guard_config, json_bytes(config.DEFAULTS))
        assert verdict_cache.current(isolated, lambda: OFFLINE, {}) == "deny"
        isolated.verdict.unlink(missing_ok=True)

    hook_wait.wait(isolated, lambda: PASS, repair)
    assert not isolated.verdict_hold.exists()


def test_monitor_can_publish_while_a_hook_probes(isolated):
    prepare(isolated)
    entered, finish = threading.Event(), threading.Event()

    def slow_pass():
        entered.set()
        assert finish.wait(5)
        return PASS

    with ThreadPoolExecutor(2) as pool:
        hook = pool.submit(verdict_cache.current, isolated, slow_pass, {})
        try:
            assert entered.wait(2)
            publish = pool.submit(monitor._sharer(isolated, 15), FAIL)
            publish.result(timeout=2)
        finally:
            finish.set()
        assert hook.result(timeout=2) == "deny"
        assert isolated.verdict_hold.exists()
