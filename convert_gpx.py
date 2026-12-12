import sys, csv, xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

# usage: python3 convert_gpx.py file.gpx "HH:MM:SS" out.csv
#   "HH:MM:SS" = the Indian clock time when you pressed record on the VIDEO
#   use "first" to count from the first GPS point (for tests)
gpx_path, start, out = sys.argv[1], sys.argv[2], sys.argv[3]

ns = {"g": "http://www.topografix.com/GPX/1/1"}
pts = []
for p in ET.parse(gpx_path).getroot().iter("{http://www.topografix.com/GPX/1/1}trkpt"):
    t = datetime.fromisoformat(p.find("g:time", ns).text.replace("Z", "+00:00"))
    pts.append((t, float(p.get("lat")), float(p.get("lon"))))
pts.sort(key=lambda x: x[0])

# drop points with the same timestamp
clean = []
for p in pts:
    if not clean or p[0] != clean[-1][0]:
        clean.append(p)

if start == "first":
    t0 = clean[0][0]
else:
    ist = timezone(timedelta(hours=5, minutes=30))
    h, m, s = map(int, start.split(":"))
    d = clean[0][0].astimezone(ist)
    t0 = d.replace(hour=h, minute=m, second=s, microsecond=0).astimezone(timezone.utc)

with open(out, "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["time_s", "lat", "lon"])
    for t, lat, lon in clean:
        w.writerow([round((t - t0).total_seconds(), 1), f"{lat:.7f}", f"{lon:.7f}"])

gaps = [(b[0] - a[0]).total_seconds() for a, b in zip(clean, clean[1:])]
print(len(clean), "points saved to", out)
print("longest gap between points:", round(max(gaps), 1), "s | average:", round(sum(gaps) / len(gaps), 1), "s")