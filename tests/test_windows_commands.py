"""Offline tests shared between the development host and the native Windows runner."""

import io
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from claude_geo_guard.checker import Verdict
from claude_geo_guard.platforms.windows import commands


class WindowsCommands(unittest.TestCase):
    def test_denial_prevents_execution(self):
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / "fake claude.exe"
            binary.touch()
            with (
                patch.object(commands, "check", return_value=Verdict(False, "denied", {})),
                patch.object(commands.subprocess, "run") as run,
                redirect_stderr(io.StringIO()),
            ):
                self.assertEqual(commands.main(["launch", str(binary)]), 2)
                run.assert_not_called()

    def test_json_reports_denial(self):
        with (
            patch.object(commands, "check", return_value=Verdict(False, "denied", {})),
            redirect_stdout(io.StringIO()) as output,
        ):
            self.assertEqual(commands.main(["check", "--json"]), 2)
            self.assertIn('"allowed": false', output.getvalue())

    @unittest.skipUnless(sys.platform == "win32", "requires a Windows executable")
    def test_allowed_launch_preserves_arguments_and_exit_code(self):
        with patch.object(commands, "check", return_value=Verdict(True, "passed", {})):
            args = [
                "launch",
                sys.executable,
                "-c",
                "import sys; sys.exit(7 if sys.argv[1:] == ['a b'] else 9)",
                "a b",
            ]
            self.assertEqual(commands.main(args), 7)

    @unittest.skipUnless(sys.platform == "win32", "requires Windows network APIs")
    def test_native_network_dependencies(self):
        from claude_geo_guard import dns_guard
        from claude_geo_guard.platforms import backend

        directory = dns_guard.system_directory()
        self.assertTrue((directory / "curl.exe").is_file())
        networking = backend("networking")
        try:
            networking.check_proxy()
        except ValueError as error:
            self.assertEqual(str(error), "automatic or explicit system proxy")
        with patch.object(networking, "check_proxy"):
            state = networking.snapshot()
        self.assertTrue(set(state.families) <= {4, 6})
