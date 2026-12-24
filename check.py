"""Run offline checks from any working directory. No board, network service or SDK required."""
import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path


def run(*args):
    print("+", *args, flush=True)
    subprocess.run(args, cwd=Path(__file__).resolve().parent, check=True, timeout=60)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--qt", action="store_true", help="also test PyQt5 TCP receiver")
    args = parser.parse_args()
    run(sys.executable, "tilt/replay.py")
    for folder in ("tilt", "gateway"):
        run(sys.executable, "-m", "unittest", "discover", "-s", folder, "-v")
    if args.qt:
        run(sys.executable, "gateway/monitor.py", "--check")
    with tempfile.TemporaryDirectory() as temp:
        binary = str(Path(temp) / ("vision.exe" if os.name == "nt" else "vision"))
        run(os.environ.get("CXX", "g++"), "-std=c++17", "-O2", "-Wall", "-Wextra",
            "-Werror", "-pthread", "vision/demo.cpp", "-o", binary)
        run(binary)
