"""Check the Python inputs in the checkout, including tools and tests."""

import subprocess
import sys
from pathlib import Path

from scripts.inventory import inventory


def main() -> int:
    try:
        files = sorted(
            f"./{name}"
            for name in inventory(Path.cwd())
            if name.endswith((".py", ".pyi"))
        )
        if files:
            return subprocess.run(
                [sys.executable, "-m", "mypy", "--", *files], check=False
            ).returncode
    except OSError, ValueError, subprocess.SubprocessError:
        pass
    print("TYPECHECK_INCOMPLETE")
    return 1


if __name__ == "__main__":
    sys.exit(main())
