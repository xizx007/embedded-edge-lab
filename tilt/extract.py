"""Export only numeric readings and quality codes, never raw device logs."""
import csv
import re
import sys
from decimal import Decimal
from pathlib import Path

CODES = {"QUASI_STATIC_ESTIMATE": "ok", "GYRO_CLIPPED": "clip",
         "ROTATING_TOO_FAST_FOR_ACCEL_ANGLE": "motion",
         "DYNAMIC_OR_CALIBRATION_ERROR": "dynamic", "ACC_CLIPPED": "clip",
         "QUASI_STATIC_NO_REFERENCE": "no_ref", "FILTER_VECTOR_TOO_SMALL": "filter"}


def extract(source):
    frames = re.split(r"\[?\d{5} TIME=(\d+\.\d+)s SAMPLE_DT=", source)
    for seconds, body in zip(frames[1::2], frames[2::2]):
        angle = re.search(r"TILT_FROM_START=(NA|\d+\.\d+)\s", body)
        status = re.search(r"STATUS: ANGLE_QUALITY=(\w+).*? ALARM=(True|False)", body)
        if not angle or not status:
            raise ValueError("incomplete display frame at " + seconds)
        tilt = None if angle[1] == "NA" else Decimal(angle[1])
        yield int(Decimal(seconds) * 1000), tilt, CODES[status[1]], int(status[2] == "True")


if __name__ == "__main__":
    rows = list(extract(Path(sys.argv[1]).read_text(encoding="utf-8-sig")))
    if not rows:
        raise SystemExit("no display frames")
    with open(sys.argv[2], "x", newline="", encoding="ascii") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(("ms", "tilt_deg", "quality", "alarm"))
        writer.writerows(rows)
