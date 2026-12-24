"""Audit the observed state changes in a decimated serial trace."""
import csv
import sys
from collections import Counter
from pathlib import Path

TRACE = Path(__file__).with_name("trace.csv")


def analyze(path=TRACE):
    with open(path, encoding="ascii", newline="") as f:
        rows = list(csv.DictReader(f))
    counts, edges = Counter(), []
    prev = None
    for row in rows:
        ms, state, quality = int(row["ms"]), int(row["alarm"]), row["quality"]
        angle = float(row["tilt_deg"]) if row["tilt_deg"] else None
        if state not in (0, 1) or (prev and ms <= prev[0]):
            raise ValueError("invalid state or time order")
        if (quality == "ok") != (angle is not None) or (angle is not None and not 0 <= angle <= 180):
            raise ValueError("inconsistent angle at %d ms" % ms)
        counts[quality] += 1
        if prev and state != prev[1]:
            edges.append((prev[0], ms, state, angle))
            if angle is None:
                counts["edge_at_invalid"] += 1
        prev = (ms, state)
    if not rows:
        raise ValueError("empty input")
    return counts, edges


if __name__ == "__main__":
    counts, edges = analyze(sys.argv[1] if len(sys.argv) > 1 else TRACE)
    total = sum(counts.values()) - counts["edge_at_invalid"]
    print(f"{total} frames | {total-counts['ok']} invalid | "
          f"{counts['edge_at_invalid']} transitions observed on invalid frames")
    for start, end, state, angle in edges:
        print(f"{start/1000:5.2f}..{end/1000:5.2f}s  {'ON ' if state else 'OFF'}  {angle} deg")
