"""Share the same Git worktree inventory between verification checks."""

import os
import stat
import subprocess
from pathlib import Path


def inventory(root: Path) -> set[str]:
    raw = subprocess.check_output(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
        cwd=root,
        stderr=subprocess.DEVNULL,
        timeout=30,
    )
    if not raw.endswith(b"\0"):
        raise ValueError("Incomplete inventory")
    names = {os.fsdecode(item) for item in raw[:-1].split(b"\0")}
    for name in names:
        path = root / name
        if (
            not name
            or Path(name).is_absolute()
            or ".." in Path(name).parts
            or path.resolve(strict=True) != path.absolute()
            or not stat.S_ISREG(path.lstat().st_mode)
        ):
            raise ValueError("Unsupported file")
    return names
