"""Every path in the repo must check out on Windows: the Windows installer is built from it, and users clone it."""
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESERVED = re.compile(r"^(con|prn|aux|nul|com[0-9]|lpt[0-9])(\..*)?$", re.I)


def test_no_path_is_reserved_or_invalid_on_windows():
    try:
        files = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split("\n")
    except (OSError, subprocess.CalledProcessError):
        files = [str(p.relative_to(ROOT)) for p in ROOT.rglob("*") if p.is_file() and ".git" not in p.parts]
    bad = [f for f in files if f and any(RESERVED.match(part) or re.search(r'[<>:"|?*\\]', part) or part.endswith((" ", "."))
                                       for part in f.split("/"))]
    assert bad == []
