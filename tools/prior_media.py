"""Port only the media dependency calls in extracted historical fixtures.

Never edit the source checkout. Use the same reviewed patch for rollback
certification and the two historical controls. Keep the SQL and lock ordering
from each original version, including the expected deadlock.
"""

from pathlib import Path
import hashlib
import json
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
MODULES = ("app/raster.py", "app/pdf_canvas.py", "app/pdf_layout.py")


def port(directory, patch, read):
    directory = Path(directory).resolve()
    if directory == ROOT or not (directory / "app").is_dir():
        raise ValueError("An extracted historical application is required")
    paths = [
        line[6:] for line in patch.decode().splitlines() if line.startswith("+++ b/")
    ]
    if not paths or any(
        Path(p).parent != Path("app") or not p.endswith(".py") for p in paths
    ):
        raise ValueError("Unexpected historical media patch")
    subprocess.run(
        ["git", "apply", "--no-index", "--whitespace=error", "-"],
        input=patch,
        cwd=directory,
        check=True,
    )
    for name in MODULES:
        with (directory / name).open("xb") as f:
            f.write(read(name))
    # Only historical accounting imports the legacy image API. The release
    # application uses app.raster directly and never receives this bridge.
    bridge = read("tools/prior_accounting_media.py")
    for name in ("app/prior_accounting_media.py", "PIL.py"):
        with (directory / name).open("xb") as f:
            f.write(bridge)
        paths.append(name)
    return {
        p: hashlib.sha256((directory / p).read_bytes()).hexdigest()
        for p in [*paths, *MODULES]
    }


def prepare(directory):
    return port(
        directory,
        (ROOT / "tools/prior_media.patch").read_bytes(),
        lambda name: (ROOT / name).read_bytes(),
    )


if __name__ == "__main__":
    print(json.dumps(prepare(sys.argv[1]), sort_keys=True))
