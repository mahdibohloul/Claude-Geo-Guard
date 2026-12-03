#!/bin/sh
# Standalone bootstrap for both ./install.sh and curl ... | sh.
set -eu
downloads_requested() {
    for arg in "$@"; do
        case "$arg" in --release|--dev|--branch|--branch=*) return 0 ;; esac
    done
    return 1
}
install_guard() {
    command -v python3 >/dev/null || { echo "Python 3.10+ is required" >&2; return 2; }
    case "$0" in
        */install.sh|install.sh)
            root=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
            case "${1:-}" in
                --check|--status)
                    if [ -f "$root/run.py" ] && ! downloads_requested "$@"; then
                        cmd=${1#--}; shift
                        if [ "$cmd" = status ]; then cmd=doctor; fi
                        exec python3 -IB "$root/run.py" "$cmd" "$@"
                    fi
                    ;;
                *)
                    # A checkout installs its own files; downloading would silently replace them.
                    if [ -f "$root/run.py" ] && [ -d "$root/src/claude_geo_guard" ] \
                        && ! downloads_requested "$@"; then
                        echo "Installing from this checkout: $root (use --release for the latest published release)" >&2
                        exec python3 -IB "$root/run.py" install "$@"
                    fi
                    ;;
            esac
            ;;
    esac
    bootstrap=$(cat <<'PY'
import json
import argparse
import re
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path
from urllib.parse import quote

if sys.version_info < (3, 10):
    sys.exit("Python 3.10+ is required")

repo = "mhbahmani/Claude-Geo-Guard"
sources = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
selection = sources.add_mutually_exclusive_group()
selection.add_argument("--branch", metavar="NAME")
selection.add_argument("--dev", action="store_true")
selection.add_argument("--release", action="store_true")
options, args = sources.parse_known_args()
branch = "master" if options.dev else options.branch
if branch is not None and (
    not branch or branch == "@" or branch.startswith(("-", "/"))
    or "@{" in branch or any(ord(c) < 33 or ord(c) == 127 or c in "~^:?*[\\" for c in branch)
    or ".." in branch or "//" in branch or branch.endswith(("/", "."))
    or any(part.startswith(".") or part.endswith(".lock") for part in branch.split("/"))
):
    sources.error("--branch requires a valid branch name")
command = "install"
if args[:1] in (["--check"], ["--status"]):
    command = args.pop(0)[2:]
    if command == "status":
        command = "doctor"
if "--help" in args or "-h" in args:
    print("Source: this checkout when run as ./install.sh, otherwise the latest published release; --release downloads the release, --dev selects master, and --branch NAME selects that branch's latest commit.", flush=True)

curl = ["curl", "-q", "--fail", "--show-error", "--location",
        "--proto", "=https", "--proto-redir", "=https", "--connect-timeout", "10", "--max-time", "90"]

def download(url, archive, version):
    label = f"Downloading Claude Geo Guard {version} from GitHub"
    command = [*curl, "--silent", "--max-filesize", "16777216", "--output", str(archive), url]
    if not sys.stderr.isatty():
        print(label + "…", file=sys.stderr, flush=True)
        subprocess.run(command, check=True)
        return

    print(label, end="", file=sys.stderr, flush=True)
    try:
        with subprocess.Popen(command) as transfer:
            dots = 0
            while True:
                try:
                    if transfer.wait(timeout=0.3):
                        raise subprocess.CalledProcessError(transfer.returncode, command)
                    break
                except subprocess.TimeoutExpired:
                    if dots == 3:
                        print("\b \b" * 3, end="", file=sys.stderr, flush=True)
                        dots = 0
                    else:
                        print(".", end="", file=sys.stderr, flush=True)
                        dots += 1
    finally:
        print(file=sys.stderr, flush=True)

def install(work):
    if branch is not None:
        version = branch
        ref = "heads/" + quote(branch, safe="/")
    else:
        print("Looking up the latest Claude Geo Guard release…", file=sys.stderr, flush=True)
        result = subprocess.check_output([*curl, "--silent", "--max-filesize", "1048576",
            f"https://api.github.com/repos/{repo}/releases/latest"])
        version = json.loads(result)["tag_name"]
        ref = "tags/" + quote(version, safe="")
    archive = work / "source.tar.gz"
    download(f"https://codeload.github.com/{repo}/tar.gz/refs/{ref}", archive, version)
    print("Download complete. Unpacking the source archive…", file=sys.stderr, flush=True)
    # Only copy the Python entry point and package. Never extract links or special files.
    seen = set()
    total = 0
    with tarfile.open(archive, "r:gz") as source:
        for member in source:
            parts = member.name.split("/")[1:]
            if not (parts == ["run.py"] or parts[:2] == ["src", "claude_geo_guard"]):
                continue
            if not member.name.endswith(".py"):
                continue
            if not member.isreg() or any(part in ("", ".", "..") for part in parts):
                raise ValueError("invalid source archive path")
            target = work.joinpath(*parts)
            total += member.size
            if target in seen or total > 16777216:
                raise ValueError("invalid source archive contents")
            seen.add(target)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(source.extractfile(member).read())
    if work / "run.py" not in seen or work / "src/claude_geo_guard/cli.py" not in seen:
        raise ValueError("incomplete source archive")
    if branch is not None:
        commit = source.pax_headers.get("comment", "")
        if not re.fullmatch(r"[0-9a-f]{40}", commit):
            raise ValueError("missing commit ID in branch archive")
        with (work / "src/claude_geo_guard/__init__.py").open("a", encoding="utf-8") as package:
            package.write(f'\n__version__ += "-{commit[:8]}"\n')
    return subprocess.call([sys.executable, "-IB", str(work / "run.py"), command, *args])

try:
    with tempfile.TemporaryDirectory(prefix="claude-geo-guard-") as directory:
        sys.exit(install(Path(directory)))
except (OSError, ValueError, KeyError, tarfile.TarError, subprocess.SubprocessError) as error:
    sys.exit(f"Claude Geo Guard installation failed: {error}")
PY
)
    if [ ! -t 0 ] && [ -t 1 ] && ( : </dev/tty ) 2>/dev/null; then
        exec python3 -IB -c "$bootstrap" "$@" </dev/tty
    fi
    exec python3 -IB -c "$bootstrap" "$@"
}
install_guard "$@"
