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
    launch.add_argument("executable", type=Path, help="absolute path to claude.exe")
    launch.add_argument("args", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    if args.command == "launch":
        binary = args.executable
        if not binary.is_absolute() or binary.suffix.lower() != ".exe" or not binary.is_file():
            parser.error("specify the absolute path to an existing .exe file")
    verdict = check(allowed_country=args.country)
    if args.command == "check":
        print(json.dumps(verdict.as_dict(), indent=2) if args.json else verdict.reason)
        return 0 if verdict.allowed else 2
    if not verdict.allowed:
        print(verdict.reason, file=sys.stderr)
        return 2
    try:
        return subprocess.run([binary, *args.args]).returncode
    except OSError as error:
        print(error, file=sys.stderr)
        return 2
