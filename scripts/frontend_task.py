"""Run a package script inside ``frontend/``; used by the pre-commit hooks.

``npm`` is a shell script on POSIX and ``npm.cmd`` on Windows. Python's subprocess does
not apply ``PATHEXT`` on Windows, so the executable is resolved explicitly instead of
relying on a bare ``npm`` being found.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"


def main(argv: list[str]) -> int:
    if not argv:
        print("usage: frontend_task.py <npm-script> [args...]", file=sys.stderr)
        return 2

    npm = shutil.which("npm") or shutil.which("npm.cmd")
    if npm is None:
        print("npm was not found on PATH; install Node.js to run frontend hooks.", file=sys.stderr)
        return 2

    completed = subprocess.run([npm, "run", *argv], cwd=FRONTEND_DIR, check=False)
    return completed.returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
