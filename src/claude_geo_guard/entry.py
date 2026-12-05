"""Load only commands supported by the host operating system."""

import sys


def main(argv=None):
    if sys.platform == "win32":
        from .platforms.windows.commands import main as dispatch
    else:
        from .cli import main as dispatch
    return dispatch(argv)
