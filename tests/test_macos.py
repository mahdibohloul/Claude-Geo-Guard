import sys
from subprocess import CompletedProcess
from unittest.mock import Mock

import pytest

from claude_geo_guard import installer
from claude_geo_guard import desktop_launcher
from claude_geo_guard.checker import Verdict
from claude_geo_guard.paths import Paths
from claude_geo_guard.platforms.macos import dialogs, environment, networking


def test_cli_install_roundtrip(isolated, tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(environment.shutil, "which", lambda name: name)
    binary = tmp_path / "claude"
    binary.write_text("#!/bin/sh\necho '2.1.295 (Claude Code)'\n")
    binary.chmod(0o755)
    paths = Paths.current()
    with pytest.raises(ValueError, match="skip-desktop"):
        installer.preflight(paths, skip_desktop=True, desktop_app="/unused")
    assert not paths.guard_config.exists()
    for _ in range(2):
        plan = installer.preflight(paths, skip_desktop=True, claude_binary=str(binary))
        installer.install(paths, plan)
    assert "Application Support" in str(paths.manifest)
    assert paths.settings.exists()
    installer.uninstall(paths)
    assert not paths.settings.exists() and not paths.manifest.exists()


def test_ipv4_only(monkeypatch):
    responses = [
        (0, "<dictionary> {\n}\n", ""),
        (0, "interface: utun0", ""),
        (0, "flags=UP\n inet 10.0.0.1", ""),
        (1, "", "not in table"),
    ]
    monkeypatch.setattr(
        networking, "run", Mock(side_effect=[CompletedProcess([], *r) for r in responses])
    )
    assert networking.snapshot().families == (4,)


def test_ipv4_only_when_missing_ipv6_route_exits_successfully(monkeypatch):
    responses = [
        (0, "<dictionary> {\n}\n", ""),
        (0, "interface: utun0", ""),
        (0, "flags=UP\n inet 10.0.0.1", ""),
        (0, "", "route: writing to routing socket: not in table\n"),
    ]
    monkeypatch.setattr(
        networking, "run", Mock(side_effect=[CompletedProcess([], *r) for r in responses])
    )

    assert networking.snapshot().families == (4,)


@pytest.mark.parametrize("output", ["", "<dictionary> {\n ProxyAutoConfigEnable : 1\n}"])
def test_ambiguous_proxy_denies(monkeypatch, output):
    monkeypatch.setattr(networking, "run", Mock(return_value=CompletedProcess([], 0, output, "")))
    with pytest.raises(ValueError, match="proxy"):
        networking.snapshot()


def test_runtime_dialog_describes_unverified_connection_without_python_dicts():
    verdict = Verdict(
        False,
        "verification failed (ValueError)",
        {},
        "GB",
        allowed_ips=["194.62.249.75"],
    )
    error = desktop_launcher.LaunchBlocked(verdict.reason, kind="verification", verdict=verdict)

    message = dialogs.describe(error, runtime=True)

    assert "Claude was closed by the guard" in message
    assert "Allowed country: GB" in message
    assert "Detected country / IP: Not verified · IP not returned" in message
    assert "IP filter: Enabled" in message
    assert "Technical details: verification failed (ValueError)" in message
    assert "{}" not in message


def test_runtime_alert_requests_focus_until_dismissed(monkeypatch):
    present = Mock(return_value=True)
    monkeypatch.setattr(dialogs, "present", present)
    assert dialogs.show_error(ValueError("timeout"), runtime=True)
    script = present.call_args.args[0]
    assert script.startswith("activate\n") and "giving up" not in script


def test_runtime_dialog_formats_detected_family():
    verdict = Verdict(
        False,
        "egress outside configured country GB",
        {4: "DE"},
        "GB",
        {4: "1.2.3.4"},
    )
    error = desktop_launcher.LaunchBlocked(verdict.reason, kind="verification", verdict=verdict)

    message = dialogs.describe(error, runtime=True)

    assert "Detected IPv4: DE · 1.2.3.4" in message
    assert "Use a connection in the allowed country" in message


@pytest.mark.skipif(sys.platform != "darwin", reason="requires macOS routing tools")
def test_native_cli_only_prerequisites():
    environment.preflight(skip_desktop=True, desktop_app=None)


@pytest.mark.parametrize(
    "case", ["allowed", "denied", "inactive", "changed", "stopped", "disabled"]
)
def test_guarded_launch(isolated, monkeypatch, case):
    from claude_geo_guard.platforms.macos import application
    from claude_geo_guard.checker import Verdict
    from claude_geo_guard.storage import atomic_write, json_bytes

    from claude_geo_guard.config import DEFAULTS

    atomic_write(
        isolated.guard_config,
        json_bytes(dict(DEFAULTS, enabled=case != "disabled", timezone="Europe/London")),
    )
    record = {"path": str(isolated.home / "Claude Test.app")}
    atomic_write(isolated.manifest, json_bytes({"mac_app": record}))
    monkeypatch.setattr(
        application.service, "healthy", Mock(side_effect=[case != "inactive", case != "stopped"])
    )
    monkeypatch.setattr(
        application,
        "check",
        lambda: Verdict(case != "denied", "policy", {4: "GB"}, "GB", {4: "1.1.1.1"}),
    )
    monkeypatch.setattr(application, "identify", lambda _: {} if case == "changed" else record)
    monkeypatch.setattr(application.dialogs, "progress_command", lambda _: None)
    launch = Mock()
    monkeypatch.setattr(application.subprocess, "run", launch)
    monkeypatch.setattr(application.dialogs, "notify", Mock())
    if case == "disabled":
        warning = Mock()
        monkeypatch.setattr(application.dialogs, "present", warning)
        application.launch(isolated, [])
        assert "claude-geo-guard enable" in warning.call_args.args[1]
        application.service.healthy.assert_not_called()
        launch.assert_called_once_with(
            ["/usr/bin/open", "-a", record["path"]], check=True, timeout=15
        )
    elif case == "allowed":
        application.launch(isolated, [])
        assert (
            "Timezone for new launches: Europe/London"
            in application.dialogs.notify.call_args.args[0]
        )
        assert launch.call_args.args[0] == [
            "/usr/bin/open",
            "--env",
            "TZ=Europe/London",
            "-a",
            record["path"],
        ]
    else:
        with pytest.raises(ValueError):
            application.launch(isolated, [])
        launch.assert_not_called()


@pytest.mark.skipif(sys.platform != "darwin", reason="requires native macOS applet compiler")
def test_native_bundle_and_monitor(isolated, tmp_path):
    import subprocess
    from claude_geo_guard.platforms.macos import application, processes, service
    from claude_geo_guard.storage import atomic_write
    import plistlib

    import shlex

    marker = tmp_path / "guard-invoked"
    atomic_write(
        isolated.bin / "claude-geo-guard",
        ("#!/bin/sh\nprintf '%s' \"$1\" > " + shlex.quote(str(marker)) + "\n").encode(),
        0o755,
    )
    application.build(isolated, atomic_write)
    app = application.destination(isolated)
    subprocess.run(["/usr/bin/codesign", "--verify", "--strict", str(app)], check=True)
    subprocess.run(
        ["/usr/bin/osascript", str(app / "Contents/Resources/Scripts/main.scpt")],
        check=True,
        timeout=15,
    )
    assert marker.read_text() == "desktop"
    assert plistlib.loads(service.contents(isolated))["ProgramArguments"] == [
        str(isolated.bin / "claude-geo-guard"),
        "monitor",
    ]
    exe = tmp_path / "synthetic-app"
    subprocess.run(
        ["/usr/bin/cc", "-x", "c", "-", "-o", str(exe)],
        input="#include <unistd.h>\nint main(void) { sleep(20); return 0; }\n",
        text=True,
        check=True,
        timeout=60,
    )
    with subprocess.Popen([exe, "20"]) as child:
        try:
            found = processes.scan({str(exe.resolve())})
            assert [p.pid for p in found] == [child.pid]
            processes.terminate(found, grace=0.1)
            assert child.wait(timeout=3) < 0
        finally:
            if child.poll() is None:
                child.kill()


def test_disposable_runner_launchagent(isolated, tmp_path, monkeypatch):
    """A temporary HOME alone cannot isolate launchd; opt in on disposable CI only."""
    import os
    import uuid
    from claude_geo_guard.platforms.macos import application, service

    if (
        sys.platform != "darwin"
        or os.environ.get("GUARD_CI_LAUNCHD") != "1"
        or os.environ.get("GITHUB_ACTIONS") != "true"
    ):
        pytest.skip("requires disposable macOS runner with a GUI domain")
    monkeypatch.setattr(service, "LABEL", "local.guard-ci." + uuid.uuid4().hex)
    fake = tmp_path / "unused-claude"
    fake.write_text("#!/bin/sh\necho '2.1.295 (Claude Code)'\n")
    fake.chmod(0o755)
    record = {"path": str(tmp_path / "Example.app"), "executable": str(tmp_path / "nonrunning-app")}
    monkeypatch.setattr(application, "identify", lambda path: record)
    plan = installer.preflight(isolated, claude_binary=str(fake), desktop_app=record["path"])
    try:
        installer.install(isolated, plan)
        assert service.healthy(isolated)
        assert application.destination(isolated).is_dir()
        installer.uninstall(isolated)
        assert not service.status(isolated)
        assert not application.destination(isolated).exists()
    finally:
        service.stop(isolated)


def test_launchagent_stop_waits_until_job_is_unregistered(monkeypatch):
    from claude_geo_guard.platforms.macos import service

    monkeypatch.setattr(service, "status", Mock(side_effect=["loaded", "loaded", ""]))
    launchctl = Mock()
    delay = Mock()
    monkeypatch.setattr(service, "run", launchctl)
    monkeypatch.setattr(service.time, "sleep", delay)

    service.stop(Mock())

    launchctl.assert_called_once_with("bootout", service.domain() + "/" + service.LABEL)
    delay.assert_called_once_with(0.1)


def test_darwin_signals_revalidate_same_user_identity(monkeypatch):
    import signal
    from claude_geo_guard.platforms.macos import processes

    original = processes.Process(42, (1, 2), 1, "/fake/Claude")
    kill = Mock()
    monkeypatch.setattr(processes.os, "kill", kill)
    monkeypatch.setattr(
        processes, "inspect", lambda _: processes.Process(42, (2, 3), 1, "/fake/Claude")
    )
    assert not processes.send(original, signal.SIGSTOP)
    kill.assert_not_called()
    monkeypatch.setattr(processes, "inspect", lambda _: original)
    assert processes.send(original, signal.SIGCONT)
    kill.assert_called_once_with(42, signal.SIGCONT)


@pytest.mark.parametrize(
    "kind,keep", [(None, True), ("renderer", True), ("gpu-process", True), ("utility", False)]
)
def test_darwin_pause_roles(monkeypatch, kind, keep):
    from claude_geo_guard.platforms.macos import processes

    app = processes.Process(42, (1, 2), 1, "/fake/Claude.app/Contents/MacOS/Claude")
    output = app.executable + (" --type=" + kind if kind else "")
    monkeypatch.setattr(
        processes.subprocess, "run", Mock(return_value=CompletedProcess([], 0, output, ""))
    )
    monkeypatch.setattr(processes, "expand", lambda ps: ps)
    send = Mock(return_value=True)
    monkeypatch.setattr(processes, "send", send)
    assert processes.pause([app], {app.executable}) == ([] if keep else [app])
    assert send.call_count == int(not keep)


@pytest.mark.parametrize(
    "remote,connected",
    [
        ("127.0.0.1:80", False),
        ("[::1]:80", False),
        ("192.0.2.1:443", True),
        ("[::ffff:127.0.0.1]:80", False),
    ],
)
def test_darwin_socket_selection(monkeypatch, remote, connected):
    from claude_geo_guard.platforms.macos import processes

    app = processes.Process(42, (1, 2), 1, "/fake/Claude")
    monkeypatch.setattr(processes, "inspect", lambda _: app)
    monkeypatch.setattr(
        processes.subprocess,
        "run",
        Mock(
            return_value=CompletedProcess(
                [], 0, "n127.0.0.1:1234->" + remote + "\nTST=ESTABLISHED\n", ""
            )
        ),
    )
    assert bool(processes.connected([app])) is connected
    processes.subprocess.run.return_value = CompletedProcess([], 1, "", "permission denied")
    with pytest.raises(OSError, match="unavailable"):
        processes.connected([app])


def test_darwin_pause_recovery_normalizes_persisted_start_times(isolated):
    from claude_geo_guard.platforms.macos import processes
    from claude_geo_guard.quarantine import Quarantine

    app = processes.Process(42, (1, 2), 1, "/fake/Claude")
    helper = processes.Process(43, (2, 3), 42, "/fake/helper")
    adapter = Mock()
    adapter.pause.return_value = [helper]
    adapter.expand.return_value = [app, helper]
    adapter.connected.return_value = []
    adapter.inspect.side_effect = lambda pid: {42: app, 43: helper}.get(pid)
    first = Quarantine(isolated.state / "paused.json", adapter=adapter)
    first.engage([app, helper], {app.executable}, Verdict(False, "mismatch", {}, "GB"))
    first.since -= first.limit + 1
    first._save()
    second = Quarantine(first.state, adapter=adapter)
    second.recover({app.executable})
    assert second.active and list(second.frozen.values()) == [helper]
    assert second.expired()  # A restart cannot extend an unresolved pause indefinitely.
    assert (helper.pid, helper.start) in second.helpers
    second.release("verified")
    adapter.resume.assert_called_once_with([helper])


@pytest.mark.skipif(sys.platform != "darwin", reason="requires disposable native Darwin processes")
def test_native_disposable_pause_resume(isolated, tmp_path):
    import shutil
    import subprocess
    import time
    from claude_geo_guard.platforms.macos import processes
    from claude_geo_guard.quarantine import Quarantine

    # Every process runs a newly compiled stand-in; no installed application is inspected.
    fake = tmp_path.resolve() / "fake-claude"
    source = r"""
#include <stdio.h>
#include <unistd.h>
int main(int argc, char **argv) {
    for (int n = 0; ; n++) {
        FILE *f = fopen(argv[argc - 1], "w");
        if (f) { fprintf(f, "%d", n); fclose(f); }
        usleep(20000);
    }
}
"""
    subprocess.run(
        ["/usr/bin/cc", "-x", "c", "-", "-o", str(fake)],
        input=source,
        text=True,
        check=True,
        timeout=60,
    )
    control = tmp_path.resolve() / "unrelated-control"
    shutil.copy2(fake, control)
    children = []
    try:
        for name, args in [
            ("main", []),
            ("renderer", ["--type=renderer"]),
            ("gpu", ["--type=gpu-process"]),
            ("network", ["--type=utility"]),
            ("control", []),
        ]:
            beat = tmp_path / name
            binary = control if name == "control" else fake
            children.append((name, subprocess.Popen([binary, *args, beat]), beat))
        deadline = time.monotonic() + 5
        while not all(beat.exists() for _, _, beat in children):
            assert time.monotonic() < deadline
            time.sleep(0.02)
        selected = processes.scan({str(fake)})
        assert {p.pid for p in selected} == {
            child.pid for name, child, _ in children if name != "control"
        }
        held = Quarantine(isolated.state / "native-paused.json", adapter=processes, limit=0)
        held.engage(selected, {str(fake)}, Verdict(False, "mismatch", {}, "GB"))
        before = {name: beat.read_text() for name, _, beat in children}
        time.sleep(0.2)
        after = {name: beat.read_text() for name, _, beat in children}
        assert before["network"] == after["network"]
        assert all(before[name] != after[name] for name in ("main", "renderer", "gpu", "control"))
        held = Quarantine(held.state, adapter=processes, limit=0)
        held.recover({str(fake)})
        held.release("verified")
        time.sleep(0.1)
        assert (
            next(beat for name, _, beat in children if name == "network").read_text()
            != after["network"]
        )
        assert all(child.poll() is None for _, child, _ in children)
        held.engage(selected, {str(fake)}, Verdict(False, "mismatch", {}, "GB"))
        assert held.expired()
        held.close(Mock())
        for name, child, _ in children:
            if name == "control":
                assert child.poll() is None
            else:
                assert child.wait(timeout=3) < 0
    finally:
        for _, child, _ in children:
            if child.poll() is None:
                child.kill()
            child.wait(timeout=3)


def test_socket_inspection_failure_reports_once_and_retries_only_while_paused(caplog):
    from claude_geo_guard.platforms.macos import processes
    from claude_geo_guard.quarantine import Quarantine

    app = processes.Process(42, (1, 2), 1, "/fake/Claude")
    helper = processes.Process(43, (2, 3), 42, "/fake/helper")
    adapter = Mock()
    adapter.scan.return_value = [app, helper]
    adapter.expand.return_value = [app, helper]
    adapter.pause.return_value = [helper]
    adapter.connected.side_effect = [
        OSError("unavailable"),
        OSError("unavailable"),
        [],
        OSError("unavailable"),
    ]
    held = Quarantine(adapter=adapter)
    held.maintain()
    adapter.connected.assert_not_called()
    held.engage([app, helper], {app.executable}, Verdict(False, "mismatch", {}, "GB"))
    held.maintain()
    assert caplog.text.count("runtime_socket_inspection_failed") == 1
    assert held.active and not held.escalated
    held.maintain()  # Successful inspection ends the error state.
    held.maintain()
    assert caplog.text.count("runtime_socket_inspection_failed") == 2
    assert adapter.connected.call_count == 4
    held.release("verified", announce=False)
    held.maintain()
    assert adapter.connected.call_count == 4


def test_macos_monitor_always_pauses_and_resumes(isolated, monkeypatch):
    from types import SimpleNamespace
    from claude_geo_guard import config, monitor
    from claude_geo_guard.platforms.macos import processes
    from claude_geo_guard.storage import atomic_write, json_bytes

    atomic_write(isolated.guard_config, json_bytes(config.DEFAULTS))
    app = processes.Process(42, (1, 2), 1, "/disposable/Claude")
    worker = processes.Process(43, (2, 3), 42, "/disposable/helper")
    adapter = Mock()
    adapter.inspect.side_effect = lambda pid: {42: app, 43: worker}.get(pid)
    adapter.scan.return_value = [app, worker]
    adapter.pause.return_value = [worker]
    adapter.expand.return_value = [app, worker]
    adapter.connected.return_value = []
    monkeypatch.setattr(monitor, "backend", lambda _: adapter)
    monkeypatch.setattr(
        monitor,
        "Coverage",
        lambda _: SimpleNamespace(binaries={app.executable}, refresh=lambda: None),
    )
    monkeypatch.setattr(monitor, "RouteWatch", Mock())
    monkeypatch.setattr(monitor, "_announcer", lambda: Mock())
    monkeypatch.setattr(monitor.signal, "signal", Mock())
    verdicts = [
        Verdict(False, "mismatch", {4: "FR"}, "GB"),
        Verdict(True, "verified", {4: "GB"}, "GB"),
    ]
    checker = Mock(side_effect=verdicts)
    monkeypatch.setattr(monitor, "check", checker)
    original_tick = monitor.tick
    monkeypatch.setattr(
        monitor,
        "tick",
        lambda *args, **kwargs: original_tick(
            *args, **dict(kwargs, scanner=lambda *_: [app, worker])
        ),
    )

    def rest(wake, *_):
        if checker.call_count == 2:
            wake.halt()
        return False

    monkeypatch.setattr(monitor, "_rest", rest)
    monitor.run(isolated)
    adapter.pause.assert_called_once()
    adapter.resume.assert_called_once_with([worker])
    adapter.terminate.assert_not_called()
    adapter.halt.assert_not_called()


def test_macos_termination_has_no_graceful_option(monkeypatch):
    from claude_geo_guard.platforms.macos import processes

    halt = Mock(return_value=[])
    monkeypatch.setattr(processes, "halt", halt)
    assert processes.terminate(["disposable"], grace=30) == []
    halt.assert_called_once_with(["disposable"])


def test_macos_desktop_requires_socket_inspection(monkeypatch):
    monkeypatch.setattr(
        environment.shutil,
        "which",
        lambda command: None if command == "/usr/sbin/lsof" else command,
    )
    with pytest.raises(ValueError, match="missing /usr/sbin/lsof"):
        environment.preflight(skip_desktop=False, desktop_app=None)
    environment.preflight(skip_desktop=True, desktop_app=None)


def test_darwin_checks_other_windows_after_inspection_failure(monkeypatch):
    from claude_geo_guard.platforms.macos import processes

    a = processes.Process(42, (1, 0), 1, "/fake/app")
    b = processes.Process(43, (2, 0), 42, "/fake/renderer")
    monkeypatch.setattr(processes, "inspect", {42: a, 43: b}.get)
    monkeypatch.setattr(
        processes.subprocess,
        "run",
        Mock(
            side_effect=[
                OSError("inspection unavailable"),
                CompletedProcess([], 0, "n127.0.0.1:123->192.0.2.1:443\n", ""),
            ]
        ),
    )
    assert processes.connected([a, b]) == [b]
