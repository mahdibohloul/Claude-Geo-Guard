"""Native Windows commands for manual checks and explicit guarded CLI launches."""

import argparse
import json
import subprocess
import sys
from pathlib import Path

from ... import __version__
from ...checker import check


def main(argv=None):
    parser = argparse.ArgumentParser(prog="claude-geo-guard")
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True)
    inspect = commands.add_parser("check", help="verify the current connection")
    inspect.add_argument("--json", action="store_true")
    launch = commands.add_parser("launch", help="check before starting a Claude CLI executable")
    for command in (inspect, launch):
        command.add_argument("--country", help="override the configured country for this check")
    launch.add_argument("--wait-on-error", action="store_true", help=argparse.SUPPRESS)
    launch.add_argument("executable", type=Path, help="absolute path to claude.exe")
    launch.add_argument("args", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    if args.command == "launch":
        binary = args.executable
        if not binary.is_absolute() or binary.suffix.lower() != ".exe" or not binary.is_file():
            return launch_error("Select an existing .exe file with an absolute path.", args)
    verdict = check(allowed_country=args.country)
    if args.command == "check":
        print(json.dumps(verdict.as_dict(), indent=2) if args.json else verdict.reason)
        return 0 if verdict.allowed else 2
    if not verdict.allowed:
        return launch_error(verdict.reason, args)
    try:
        return subprocess.run([binary, *args.args]).returncode
    except OSError as error:
        return launch_error(str(error), args)


def launch_error(message, args):
    print(message, file=sys.stderr)
    if args.wait_on_error and sys.stdin.isatty():
        input("Press Enter to close.")
    return 2
