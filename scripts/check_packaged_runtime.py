"""Fail a release/CI build when the frozen application or its workers fail."""
import argparse
import json
from pathlib import Path
import subprocess


def check(exe, output):
    output = Path(output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.unlink(missing_ok=True)
    process = subprocess.run([str(Path(exe).resolve()), "--self-test", str(output)],
                             timeout=90, check=False)
    if not output.exists():
        raise RuntimeError(f"BMO exited without a runtime report (exit {process.returncode}).")
    report = json.loads(output.read_text(encoding="utf-8"))
    print(json.dumps(report, indent=2))
    if process.returncode or not report.get("passed"):
        raise RuntimeError("Packaged BMO runtime check failed; see the report above.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    check(args.exe, args.output)
