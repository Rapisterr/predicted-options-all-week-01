"""Sandbox entrypoint: copy PREDICTED.json to the output directory.

The grader runs this twice in a network-isolated container and checks the
output is byte-identical. The bind receipt lives next to this file in the
repository (mounted at /bot in the sandbox); the copy lands in
MAKEFUN_OUTPUT_DIR when set, else /output.
"""

import os
import shutil
from pathlib import Path


def main():
    here = Path(__file__).resolve().parent
    candidates = [here / "PREDICTED.json", Path("/bot/PREDICTED.json")]
    src = next((p for p in candidates if p.is_file()), None)
    if src is None:
        raise SystemExit("PREDICTED.json not found next to main.py or at /bot")
    out_dir = Path(os.environ.get("MAKEFUN_OUTPUT_DIR", "/output"))
    out_dir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, out_dir / "PREDICTED.json")


if __name__ == "__main__":
    main()
