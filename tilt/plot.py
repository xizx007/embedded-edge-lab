"""Render observed display samples without interpolating missing angles."""
import csv
from pathlib import Path

base = Path(__file__).parent
with (base / "trace.csv").open(encoding="ascii") as f:
    rows = list(csv.DictReader(f))
svg = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 960 304">',
       '<title>EG800Z tilt samples and recorded alarm state</title>',
       '<rect width="960" height="304" fill="#102334"/>',
       '<g font-family="Arial, sans-serif" font-size="14" fill="#bbd2df">']
add = svg.append


def label(x, y, text, color="#bbd2df", size=14, anchor="start"):
    add(f'<text x="{x}" y="{y}" fill="{color}" font-size="{size}" text-anchor="{anchor}">{text}</text>')


label(26, 34, "EG800Z    /    MPU6050", "#eff9fb", 19)
label(930, 33, "SERIAL TRACE     ·     142 FRAMES     /     76.97 s", anchor="end")
for deg in (0, 30, 60, 90, 120):
    y = 196 - deg
    label(76, y + 5, str(deg) + "°", anchor="end")
    add(f'<path d="M90 {y}H930" stroke="#31495d"/>')
label(76, 222, "Invalid", anchor="end")
label(76, 248, "Alarm", anchor="end")
for t in range(0, 76, 15):
    label(90 + t * 10.9, 279, f"{t} s", anchor="middle")
for r in rows:
    x = round(90 + int(r["ms"]) * 0.0109, 1)
    if r["tilt_deg"]:
        y = round(196 - float(r["tilt_deg"]), 1)
        add(f'<circle cx="{x}" cy="{y}" r="2.7" fill="#55e3ce"/>')
    else:
        add(f'<path d="M{x} 212v11" stroke="#97adc3" stroke-width="3"/>')
    color = "#ffaf63" if r["alarm"] == "1" else "#375066"
    add(f'<path d="M{x} 236v13" stroke="{color}" stroke-width="5"/>')
add("</g></svg>")
(base / "trace.svg").write_bytes(("\n".join(svg) + "\n").encode())
