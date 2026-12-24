"""Relearn every dictionary and replay every document without touching fit inputs."""

import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import prepare
from codec import require


def main():
    require(os.environ.get("HF_HUB_OFFLINE") == "1", "offline replay only")
    if sys.argv[1:] == ["--prepared"]:
        expected = json.loads((prepare.CACHE / "manifest.json").read_text())
    else:
        expected = json.loads((ROOT / "STAGE1_VERDICT.json").read_text())["corpora"]
    with tempfile.TemporaryDirectory() as work:
        prepare.CACHE = Path(work)
        observed = {name: prepare.prepare(name) for name in prepare.REFERENCE}
    require(observed == expected, "stream or corpus mismatch")
    count = sum(s["documents"] for c in observed.values() for s in c["splits"].values())
    require(count == 894, "incomplete coverage")
    print(
        "Exact replay",
        count,
        prepare.digest(json.dumps(observed, sort_keys=True).encode()),
    )


if __name__ == "__main__":
    main()
