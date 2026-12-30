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
        # mypy rejects a module and its stub in one run, so check those stubs separately.
        stubs = [name for name in files if name.endswith(".pyi") and name[:-1] in files]
        batches = [[name for name in files if name not in stubs], stubs]
        if files:
            results = [
                subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "mypy",
                        "--config-file",
                        "pyproject.toml",
                        "--strict",
                        "--",
                        *batch,
                    ],
                    check=False,
                ).returncode
                for batch in batches
                if batch
            ]
            return int(any(results))
    except OSError, ValueError, subprocess.SubprocessError:
        pass
    print("TYPECHECK_INCOMPLETE")
    return 1


if __name__ == "__main__":
    sys.exit(main())
