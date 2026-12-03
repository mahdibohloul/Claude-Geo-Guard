import io
import json
import os
import pty
import select
import shutil
import threading
from pathlib import Path
import subprocess
import sys
import tarfile

import pytest


@pytest.mark.parametrize(
    "source_args",
    [[], ["--release"], ["--dev"], ["--branch", "codex/test"], ["--branch=codex/test"]],
)
def test_checkout_installs_its_own_files(tmp_path, monkeypatch, source_args):
    checkout = tmp_path / "checkout"
    (checkout / "src/claude_geo_guard").mkdir(parents=True)
    shutil.copy(Path(__file__).resolve().parents[1] / "install.sh", checkout)
    (checkout / "run.py").write_text("import json,sys;print(json.dumps(['local', *sys.argv[1:]]))")
    curl = tmp_path / "bin" / "curl"
    curl.parent.mkdir()
    curl.write_text("#!/bin/sh\necho download >&2\nexit 7\n")
    curl.chmod(0o755)
    monkeypatch.setenv("PATH", f"{curl.parent}:{os.environ['PATH']}")
    result = subprocess.run(
        ["sh", "./install.sh", "--yes", *source_args],
        cwd=checkout,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=20,
    )
    if source_args:
        assert result.returncode != 0 and "download" in result.stderr
    else:
        assert result.returncode == 0, result.stderr
        assert json.loads(result.stdout) == ["local", "install", "--yes"]
        assert f"Installing from this checkout: {checkout}" in result.stderr


@pytest.mark.parametrize(
    "dev,terminal,branch",
    [
        (True, False, None),
        (False, False, None),
        (True, True, None),
        (False, False, "feature/recovery+résumé"),
        (False, True, "feature/latest"),
    ],
)
def test_piped_install_from_empty_directory(tmp_path, monkeypatch, dev, terminal, branch):
    script = (Path(__file__).resolve().parents[1] / "install.sh").read_bytes()
    work = tmp_path / "empty"
    work.mkdir()
    urls = tmp_path / "urls"
    monkeypatch.setenv("URLS", str(urls))
    animation_seen = tmp_path / "animation-seen"
    monkeypatch.setenv("ANIMATION_SEEN", str(animation_seen))
    archive = tmp_path / "archive"
    monkeypatch.setenv("ARCHIVE", str(archive))
    commit = "0123456789abcdef" * 2 + "01234567"
    with tarfile.open(archive, "w:gz", pax_headers={"comment": commit}) as tar:
        for name, data in {
            "run.py": (
                b"import json, sys\nfrom pathlib import Path\n"
                b"sys.path.insert(0, str(Path(__file__).parent / 'src'))\n"
                b"from claude_geo_guard import __version__\n"
                b"print(json.dumps([__version__, *sys.argv[1:]]))"
            ),
            "src/claude_geo_guard/__init__.py": b'__version__ = "0.2.0"\n',
            "src/claude_geo_guard/cli.py": b"",
        }.items():
            member = tarfile.TarInfo("source/" + name)
            member.size = len(data)
            tar.addfile(member, io.BytesIO(data))
    curl = tmp_path / "curl"
    curl.write_text(
        "#!"
        + sys.executable
        + "\n"
        + """import sys,os,shutil
if '--output' in sys.argv:
    assert '--silent' in sys.argv and '--progress-bar' not in sys.argv
    if sys.stderr.isatty():
        import time
        deadline = time.monotonic() + 15
        while not os.path.exists(os.environ['ANIMATION_SEEN']):
            if time.monotonic() >= deadline:
                sys.exit("test did not observe the download animation")
            time.sleep(0.01)
with open(os.environ['URLS'],'a') as out: print(sys.argv[-1],file=out)
if '--output' in sys.argv: shutil.copyfile(os.environ['ARCHIVE'],sys.argv[sys.argv.index('--output')+1])
else: print('{"tag_name":"v0.2.0"}')
"""
    )
    curl.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path) + ":" + os.environ["PATH"])
    args = ["--yes", "--country", "DE"]
    master, slave = pty.openpty()
    animation = b"GitHub..." + b"\b \b" * 3 + b"."
    chunks = bytearray()
    finished = threading.Event()

    def read_terminal():
        # Drain concurrently: PTY reads may split frames and pipe buffers are finite.
        while True:
            ready, _, _ = select.select([master], [], [], 0.1)
            if ready:
                data = os.read(master, 8192)
                if not data:
                    return
                chunks.extend(data)
                if animation in chunks:
                    animation_seen.touch()
            elif finished.is_set():
                return

    reader = threading.Thread(target=read_terminal, daemon=True) if terminal else None
    if reader:
        reader.start()
    try:
        result = subprocess.run(
            [
                "sh",
                "-s",
                "--",
                *args,
                *(["--branch", branch] if branch else ["--dev"] if dev else []),
            ],
            cwd=work,
            input=script,
            stdout=subprocess.PIPE,
            stderr=slave if terminal else subprocess.PIPE,
            check=True,
            timeout=20,
        )
    finally:
        finished.set()
        if reader:
            reader.join(timeout=2)
        os.close(slave)
        os.close(master)
    output = bytes(chunks) if terminal else result.stderr
    expected = "0.2.0-01234567" if dev or branch else "0.2.0"
    assert json.loads(result.stdout) == [expected, "install", *args]
    version = branch or ("master" if dev else "v0.2.0")
    if terminal:
        assert animation in output
    else:
        assert b"\b" not in output
    messages = output.decode().splitlines()
    if not (dev or branch):
        assert "Looking up the latest" in messages[0]
    assert f"Downloading Claude Geo Guard {version} from GitHub" in messages[-2]
    assert "Download complete" in messages[-1]
    requests = urls.read_text().splitlines()
    from urllib.parse import quote

    ref = (
        "refs/heads/" + quote(branch or "master", safe="/") if dev or branch else "refs/tags/v0.2.0"
    )
    assert requests[-1].endswith(ref)
    assert len(requests) == (1 if dev or branch else 2)
    assert not list(work.iterdir())


@pytest.mark.parametrize(
    "args",
    [
        ["--branch"],
        ["--branch="],
        ["--branch", "../main"],
        ["--branch", "-main"],
        ["--branch", "a.lock"],
        ["--branch", "feature//name"],
        ["--branch", "main", "--dev"],
        ["--branch", "main", "--release"],
    ],
)
def test_invalid_branch_selection_fails_before_download(tmp_path, monkeypatch, args):
    script = (Path(__file__).resolve().parents[1] / "install.sh").read_bytes()
    marker = tmp_path / "curl-ran"
    curl = tmp_path / "curl"
    curl.write_text("#!/bin/sh\ntouch '" + str(marker) + "'\nexit 99\n")
    curl.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path) + ":" + os.environ["PATH"])
    result = subprocess.run(["sh", "-s", "--", *args], input=script, capture_output=True, timeout=5)
    assert result.returncode == 2
    assert b"error:" in result.stderr
    assert not marker.exists()


def test_branch_archive_requires_commit_identity(tmp_path, monkeypatch):
    script = (Path(__file__).resolve().parents[1] / "install.sh").read_bytes()
    archive = tmp_path / "unidentified.tar.gz"
    with tarfile.open(archive, "w:gz") as source:
        for filename in (
            "run.py",
            "src/claude_geo_guard/cli.py",
            "src/claude_geo_guard/__init__.py",
        ):
            data = b'raise AssertionError("unverified archive must not run")'
            member = tarfile.TarInfo("source/" + filename)
            member.size = len(data)
            source.addfile(member, io.BytesIO(data))
    curl = tmp_path / "curl"
    curl.write_text(
        "#!"
        + sys.executable
        + '\nimport os, shutil, sys\nshutil.copyfile(os.environ["TEST_ARCHIVE"], sys.argv[sys.argv.index("--output") + 1])\n'
    )
    curl.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path) + ":" + os.environ["PATH"])
    monkeypatch.setenv("TEST_ARCHIVE", str(archive))
    result = subprocess.run(
        ["sh", "-s", "--", "--branch", "codex/test", "--yes"],
        input=script,
        capture_output=True,
        timeout=5,
    )
    assert result.returncode != 0
    assert b"missing commit ID in branch archive" in result.stderr
    assert b"AssertionError" not in result.stderr


def test_standalone_status_preserves_command_when_selecting_branch(tmp_path, monkeypatch):
    script = tmp_path / "install.sh"
    shutil.copy(Path(__file__).resolve().parents[1] / "install.sh", script)
    archive = tmp_path / "src.tar.gz"
    with tarfile.open(archive, "w:gz", pax_headers={"comment": "a" * 40}) as tar:
        for name, body in {
            "run.py": b"import sys; print(sys.argv[1:])",
            "src/claude_geo_guard/cli.py": b"",
            "src/claude_geo_guard/__init__.py": b"",
        }.items():
            member = tarfile.TarInfo("checkout/" + name)
            member.size = len(body)
            tar.addfile(member, io.BytesIO(body))
    curl = tmp_path / "curl"
    curl.write_text(
        "#!"
        + sys.executable
        + "\nimport shutil,sys\nshutil.copyfile("
        + repr(str(archive))
        + ", sys.argv[sys.argv.index('--output')+1])"
    )
    curl.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path) + ":" + os.environ["PATH"])
    result = subprocess.run(
        ["sh", script, "--status", "--branch", "feature/test", "--json"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout.strip() == "['doctor', '--json']"
