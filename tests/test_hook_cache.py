"""Hooks share one verdict: parallel tool calls cost one check, a fresh one costs no Python."""

import json
import os
import signal
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from claude_geo_guard import checker, config, installer, monitor, verdict_cache
from claude_geo_guard.checker import Verdict
from claude_geo_guard.platforms.linux import processes
from claude_geo_guard.storage import atomic_write, json_bytes

APP = processes.Process(10, 1, 1, "/opt/claude")
ALLOWED = Verdict(True, "verified", {4: "GB"}, "GB")
MISMATCH = Verdict(False, "egress outside configured country GB", {4: "FR"}, "GB")
COUNTING = """
from pathlib import Path as _Path
_here = _Path(__file__).parent
with open(_here / "calls", "a") as _log:
    _log.write("call\\n")
if (_here / "DELAY").exists():
    import time as _time
    _time.sleep(float((_here / "DELAY").read_text()))
"""


class Guard:
    def __init__(self, paths, bins):
        self.paths, self.bins = paths, bins
        self.command = paths.bin / "claude-geo-guard"

    def calls(self):
        log = self.bins / "calls"
        return len(log.read_text().splitlines()) if log.exists() else 0

    def reset(self):
        (self.bins / "calls").unlink(missing_ok=True)

    def hook(self, event=None, **env):
        payload = json.dumps({"hook_event_name": event}) if event else ""
        return subprocess.run(
            [self.command, "hook"],
            input=payload,
            capture_output=True,
            text=True,
            timeout=10,
            env={**os.environ, **env},
        )


@pytest.fixture
def guard(environment):
    paths, bins = environment["paths"], environment["bins"]
    installer.install(paths, installer.preflight(paths, skip_desktop=True))
    curl = bins / "curl"
    shebang, body = curl.read_text().split("\n", 1)
    curl.write_text(shebang + COUNTING + body)
    return Guard(paths, bins)


def test_parallel_tool_calls_share_one_check(guard):
    subprocess.run([guard.command, "check"], check=True, capture_output=True)
    per_check = guard.calls()
    guard.reset()
    (guard.bins / "DELAY").write_text("1")
    with ThreadPoolExecutor(5) as pool:
        results = list(pool.map(lambda _: guard.hook("PreToolUse"), range(5)))
    assert [(r.returncode, r.stdout, r.stderr) for r in results] == [(0, "", "")] * 5
    assert guard.calls() == per_check


def test_fresh_verdict_answers_without_python(guard):
    assert guard.hook().returncode == 0
    guard.reset()
    # Any Python start now fails visibly; a disposable install, never the user's.
    (guard.paths.root / "lib/bootstrap.py").write_text("raise SystemExit(9)\n")
    started = time.perf_counter()
    for _ in range(20):
        assert guard.hook("PreToolUse").returncode == 0
    per_call = (time.perf_counter() - started) / 20
    assert guard.calls() == 0
    assert per_call < 0.05, f"fast path took {per_call * 1000:.1f} ms"
    # These must reach the full hook instead.
    assert guard.hook(HTTPS_PROXY="http://localhost:1").returncode == 9
    assert guard.hook(CURSOR_VERSION="3.0.0").returncode == 9
    future = time.time() + 2
    os.utime(guard.paths.guard_config, (future, future))  # A policy edit after the check.
    assert guard.hook().returncode == 9


def test_stale_verdict_reaches_the_full_hook(guard):
    assert guard.hook().returncode == 0
    guard.paths.verdict.write_text(f"{int(time.time()) - 1} allow\n")
    (guard.paths.root / "lib/bootstrap.py").write_text("raise SystemExit(9)\n")
    assert guard.hook().returncode == 9


def test_unverifiable_network_never_blocks(guard):
    (guard.bins / "FAKE_CURL_EXIT").write_text("28")
    first = guard.hook("PreToolUse")
    assert (first.returncode, first.stdout, first.stderr) == (0, "", "")
    calls = guard.calls()
    assert guard.hook("PreToolUse").returncode == 0
    assert guard.calls() == calls  # The outage is checked once, not per tool call.


def test_route_inspection_failure_is_visible_in_check_but_silent_in_session(guard):
    fake_ip = guard.bins / "ip"
    fake_ip.write_text(fake_ip.read_text().replace("Network is unreachable", "Permission denied"))
    report = subprocess.run([guard.command, "check"], capture_output=True, text=True)
    assert report.returncode == 2 and "IPv6 route lookup failed" in report.stdout
    hook = guard.hook("PreToolUse")
    assert (hook.returncode, hook.stdout, hook.stderr) == (0, "", "")

    quarantine = Mock(active=False)
    quarantine.finish_if_exited.return_value = False
    killer = Mock()
    assert monitor.tick(
        {APP.executable},
        scanner=lambda *_: [APP],
        checker=checker.check,
        killer=killer,
        quarantine=quarantine,
        connectivity=monitor.Connectivity(),
    ) == [APP]
    quarantine.engage.assert_not_called()
    killer.assert_not_called()


@pytest.mark.parametrize("event", ["UserPromptSubmit", "UserPromptExpansion", "PreToolUse"])
def test_denial_waits_for_recovery_without_output(guard, event):
    (guard.bins / "FAKE_COUNTRY").write_text("FR")
    with subprocess.Popen(
        [guard.command, "hook"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    ) as pending:
        try:
            pending.stdin.write(json.dumps({"hook_event_name": event}))
            pending.stdin.close()
            pending.stdin = None
            deadline = time.monotonic() + 5
            while not guard.paths.verdict_hold.exists() and time.monotonic() < deadline:
                time.sleep(0.02)
            assert guard.paths.verdict_hold.exists()
            assert pending.poll() is None
            (guard.bins / "FAKE_COUNTRY").write_text("GB")
            guard.paths.verdict.unlink(missing_ok=True)  # Advance the disposable recheck.
            assert pending.communicate(timeout=8) == ("", "")
            assert pending.returncode == 0
        finally:
            if pending.poll() is None:
                pending.kill()
                pending.wait()


def test_monitor_publishes_until_the_next_check_and_clears_on_route_change(isolated, monkeypatch):
    atomic_write(isolated.guard_config, json_bytes(config.DEFAULTS))
    hosts = isolated.guard_config.with_name("hosts")
    hosts.write_text("127.0.0.1 localhost\n")
    monkeypatch.setattr(verdict_cache, "HOSTS", hosts)
    # Equal timestamps deliberately invalidate the cache; don't depend on filesystem precision.
    for source in (isolated.guard_config, hosts):
        os.utime(source, (1, 1))
    share = monitor._sharer(isolated, 15)
    share(ALLOWED)
    kind, _written, expires = verdict_cache.read(isolated)
    assert kind == "allow"
    assert expires >= time.time() + 15 + verdict_cache.MONITOR_SLACK_SECONDS - 2
    share(MISMATCH)
    kind, _written, expires = verdict_cache.read(isolated)
    assert kind == "deny" and expires > time.time()
    assert isolated.verdict.read_text().split() == [str(expires), "deny"]

    calls = []
    connectivity = monitor.Connectivity(routes=lambda: SimpleNamespace(fingerprint="new"))
    connectivity.known = {"old"}
    monitor.tick(
        {"/opt/claude"},
        checker=lambda: ALLOWED,
        scanner=lambda binaries, previous: [APP],
        killer=Mock(),
        notifier=Mock(),
        connectivity=connectivity,
        check_due=False,
        stop=Mock(wait=Mock(return_value=False)),
        share=calls.append,
    )
    assert calls == [None, ALLOWED]


def test_split_tunnel_endpoint_timeout_does_not_hide_a_verified_one(isolated, monkeypatch):
    atomic_write(isolated.guard_config, json_bytes(dict(config.DEFAULTS, split_tunnel=True)))
    patience = []

    def query(family, host, patient=False):
        patience.append(patient)
        if host == "api.anthropic.com":
            raise checker.ProviderFailure("IPv4: provider request timed out", transient=True)
        return checker.Egress(answer, "1.1.1.1")

    monkeypatch.setattr(checker, "query", query)
    routes = lambda: SimpleNamespace(families=(4,), fingerprint="test")  # noqa: E731
    answer = "GB"
    result = checker.check(routes=routes, environ={})
    assert result.allowed and "unreachable" in result.reason
    assert True in patience  # The retry gave the slow endpoint more time.
    answer = "FR"
    result = checker.check(routes=routes, environ={})
    assert not result.allowed and not result.transient


def test_no_verified_endpoint_stays_unverified(isolated, monkeypatch):
    def query(family, host, patient=False):
        raise checker.ProviderFailure("IPv4: provider request timed out", transient=True)

    monkeypatch.setattr(checker, "query", query)
    result = checker.check(
        routes=lambda: SimpleNamespace(families=(4,), fingerprint="test"), environ={}
    )
    assert not result.allowed and result.transient


def test_patient_query_allows_a_slow_connection_more_time(monkeypatch):
    run = Mock(
        return_value=subprocess.CompletedProcess([], 0, b"h=claude.ai\nip=1.1.1.1\nloc=GB\n200")
    )
    monkeypatch.setattr(subprocess, "run", run)
    checker.query(4, "claude.ai", patient=True)
    args = run.call_args.args[0]
    assert args[args.index("--connect-timeout") + 1] == "6"
    assert int(args[args.index("--max-time") + 1]) < run.call_args.kwargs["timeout"]


def test_missing_policy_invalidates_both_cache_paths(guard):
    assert guard.hook().returncode == 0
    guard.paths.guard_config.unlink()
    assert verdict_cache.read(guard.paths) is None
    with subprocess.Popen(
        [guard.command, "hook"], stdout=subprocess.PIPE, stderr=subprocess.PIPE
    ) as pending:
        try:
            time.sleep(0.5)
            assert pending.poll() is None
        finally:
            pending.terminate()
            assert pending.communicate(timeout=3) == (b"", b"")


def test_general_egress_alone_cannot_verify_claude(isolated, monkeypatch):
    def query(family, host, patient=False):
        if host in checker.TRACE_HOSTS:
            raise checker.ProviderFailure("unreachable", transient=True)
        return checker.Egress("GB", "1.1.1.1")

    monkeypatch.setattr(checker, "query", query)
    result = checker.check(
        routes=lambda: SimpleNamespace(families=(4,), fingerprint="test"), environ={}
    )
    assert not result.allowed and result.transient


def test_all_events_wait_beyond_old_deadline_and_continue_once(guard, tmp_path):
    """A disposable host model, not a claim about a real Claude host version."""
    (guard.bins / "FAKE_COUNTRY").write_text("FR")
    hosts = []
    script = """
import json, subprocess, sys
from pathlib import Path
result = subprocess.run([sys.argv[1], 'hook'],
                        input=json.dumps({'hook_event_name': sys.argv[2]}),
                        text=True, capture_output=True)
if result.returncode == 0 and not result.stdout and not result.stderr:
    Path(sys.argv[3]).write_text('continued once')
sys.exit(result.returncode)
"""
    import sys

    try:
        for event in ("UserPromptSubmit", "UserPromptExpansion", "PreToolUse"):
            marker = tmp_path / event
            host = subprocess.Popen(
                [sys.executable, "-c", script, guard.command, event, marker],
                start_new_session=True,
            )
            hosts.append((host, marker))
        time.sleep(31)
        assert all(host.poll() is None and not marker.exists() for host, marker in hosts)
        # A policy edit makes a current verification due without replaying input.
        preferences = config.load(guard.paths)
        preferences["allowed_country"] = "FR"
        atomic_write(guard.paths.guard_config, json_bytes(preferences))
        for host, marker in hosts:
            assert host.wait(timeout=25) == 0
            assert marker.read_text() == "continued once"
        assert guard.calls() <= 15  # At most four shared full checks plus a policy-change retry.
    finally:
        for host, _ in hosts:
            if host.poll() is None:
                os.killpg(host.pid, signal.SIGTERM)
                host.wait(timeout=5)


@pytest.mark.parametrize("exit_path", ["cancel", "deadline"])
def test_cancel_or_short_host_deadline_discards_pending_operation(guard, exit_path):
    (guard.bins / "FAKE_COUNTRY").write_text("FR")
    with subprocess.Popen(
        [guard.command, "hook"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    ) as pending:
        try:
            pending.stdin.write(json.dumps({"hook_event_name": "PreToolUse"}))
            pending.stdin.close()
            pending.stdin = None
            end = time.monotonic() + 5
            while not guard.paths.verdict_hold.exists() and time.monotonic() < end:
                time.sleep(0.02)
            assert guard.paths.verdict_hold.exists() and pending.poll() is None
            if exit_path == "deadline":
                with pytest.raises(subprocess.TimeoutExpired):
                    pending.communicate(timeout=0.1)
            pending.terminate()  # A disposable compatible host cancels at its deadline.
            assert pending.communicate(timeout=3) == ("", "")
            assert pending.returncode != 0  # Host must not continue this operation.
            (guard.bins / "FAKE_COUNTRY").write_text("GB")
            assert pending.poll() is not None  # Recovery cannot replay canceled input.
        finally:
            if pending.poll() is None:
                pending.kill()
                pending.wait(timeout=3)
