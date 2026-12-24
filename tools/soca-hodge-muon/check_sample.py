"""Verify the shipped decisions, then check that inconsistent evidence fails."""
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def run(folder):
    return subprocess.run(
        [sys.executable, "-I", "-B", ROOT / "score.py", folder, folder / "controls"],
        capture_output=True,
    )


def check():
    baseline = run(ROOT / "sample")
    baseline.check_returncode()
    if baseline.stdout != (ROOT / "STAGE1_VERDICT.json").read_bytes():
        raise ValueError("Verdict differs from the sample")
    faults = [
        ("measurements.json", ["allocated_exit_bytes"], 1, "torch memory"),
        ("measurements.json", ["qwen", 0, "muon_bare", "forget"], 0, "forgetting"),
        ("measurements.json", ["decoder", 0, "5M", "spread"], 0, "spread"),
        ("nvml.json", ["samples", 1, 1], 0, "energy_j"),
        ("controls/controls.json", ["square", 1, "muon_bare", "mse48"], 0, "bare replay"),
    ]
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp) / "sample"
        shutil.copytree(ROOT / "sample", folder)
        for name, keys, value, message in faults:
            path = folder / name
            original = path.read_bytes()
            data = node = json.loads(original)
            for key in keys[:-1]:
                node = node[key]
            node[keys[-1]] = value
            path.write_text(json.dumps(data))
            result = run(folder)
            if result.returncode == 0 or ("ValueError: " + message).encode() not in result.stderr:
                raise ValueError(f"Unexpected result for {keys}")
            path.write_bytes(original)
    print(f"Sample matches. Rejected {len(faults)} inconsistent inputs.")


if __name__ == "__main__":
    check()
