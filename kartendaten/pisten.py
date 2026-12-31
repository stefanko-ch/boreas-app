#!/usr/bin/env python3
"""Packt Lifte und Pisten des Alpenraums in Boreas/pisten.bin, damit Boreas die Namen ohne Netz kennt.

Quelle: OpenSkiData / OpenSkiMap.org, Daten von OpenStreetMap (ODbL). Höchstens einmal pro Tag laden:
  curl -O --compressed https://tiles.openskimap.org/geojson/lifts.geojson
  curl -O --compressed https://tiles.openskimap.org/geojson/runs.geojson      (rund 900 MB entpackt)

Aufruf: python3 -I scripts/pisten.py <Ordner mit den beiden Dateien>
Gelesen wird die Datei von BoreasCore/Sources/BoreasCore/PisteMap.swift. Flächenpisten fehlen, nur Linien.
"""
import json, math, os, re, sys
from multiprocessing import Pool

BOX = (5.5, 43.9, 14.2, 48.2)
TOLERANCE = 4  # Meter
START = re.compile(rb'"coordinates":\[+(-?[\d.]+),(-?[\d.]+)')


def read(job):
    path, kind, part, parts = job
    size = os.path.getsize(path)
    begin, end = size * part // parts, size * (part + 1) // parts
    found = []
    with open(path, "rb") as file:
        file.seek(begin)
        if begin:
            file.readline()
        while file.tell() <= end:
            line = file.readline()
            if not line:
                break
            match = START.search(line)
            if not match or not line.startswith(b'{"geometry"'):
                continue
            lon, lat = float(match[1]), float(match[2])
            if not (BOX[0] < lon < BOX[2] and BOX[1] < lat < BOX[3]):
                continue
            feature = json.loads(line)
            values, geometry = feature["properties"], feature["geometry"]
            if geometry["type"] != "LineString" or values.get("status") not in (None, "operating"):
                continue
            if kind == "runs" and "downhill" not in values["uses"]:
                continue
            areas = [a["properties"] for a in values.get("skiAreas") or []]
            areas = [a["name"] for a in areas if a.get("name") and "downhill" in a.get("activities", [])]
            name = (values.get("name") or "").strip()
            if "stillgelegt" in name.lower():
                continue
            what = values["liftType"] if kind == "lifts" else values.get("difficulty") or "run"
            points = simplify([(round(p[1] * 1e5), round(p[0] * 1e5)) for p in geometry["coordinates"]])
            if len(points) > 1:
                found.append((kind == "lifts", what, name, (values.get("ref") or "").strip(), areas, points))
    return found


def simplify(points):
    """Douglas-Peucker."""
    keep, stack = {0, len(points) - 1}, [(0, len(points) - 1)]
    east = 1.11 * math.cos(math.radians(points[0][0] / 1e5))
    flat = [(lon * east, lat * 1.11) for lat, lon in points]
    while stack:
        a, b = stack.pop()
        (ax, ay), (bx, by) = flat[a], flat[b]
        dx, dy = bx - ax, by - ay
        length, worst, index = dx * dx + dy * dy, TOLERANCE, None
        for i in range(a + 1, b):
            x, y = flat[i]
            t = max(0, min(1, ((x - ax) * dx + (y - ay) * dy) / length)) if length else 0
            distance = math.hypot(x - ax - t * dx, y - ay - t * dy)
            if distance > worst:
                worst, index = distance, i
        if index:
            keep.add(index)
            stack += [(a, index), (index, b)]
    return [points[i] for i in sorted(keep)]


def number(value):
    out = bytearray()
    while value > 127:
        out.append(value & 127 | 128)
        value >>= 7
    out.append(value)
    return out


def signed(value):
    return number(value << 1 if value >= 0 else (-value << 1) - 1)


def area_name(name):
    """«Brigels, Breil» → «Brigels», «Grindelwald - Wengen (…)» → «Grindelwald - Wengen»."""
    return re.sub(r"\s*\(.*?\)", "", name.split(",")[0]).strip() or name


def main(folder):
    jobs = [(f"{folder}/runs.geojson", "runs", i, 6) for i in range(6)] + [(f"{folder}/lifts.geojson", "lifts", 0, 1)]
    with Pool(7) as pool:
        lines = [line for part in pool.map(read, jobs) for line in part]
    texts, index = [], {}

    def text(value):
        if value not in index:
            index[value] = len(texts)
            texts.append(value)
        return index[value]

    text("")
    body = bytearray()
    for is_lift, what, name, ref, areas, points in sorted(lines, key=lambda line: line[5]):
        lats, lons = [p[0] for p in points], [p[1] for p in points]
        record = bytearray()
        for value in (min(lats), min(lons), max(lats), max(lons)):
            record += signed(value)
        record.append(is_lift)
        record += number(text(what)) + number(text(name)) + number(text(ref))
        names = list(dict.fromkeys(area_name(a) for a in areas))
        record += number(len(names))
        for area in names:
            record += number(text(area))
        record += number(len(points))
        last = (0, 0)
        for point in points:
            record += signed(point[0] - last[0]) + signed(point[1] - last[1])
            last = point
        body += number(len(record)) + record
    head = bytearray(b"BPST1") + number(len(texts))
    for value in texts:
        data = value.encode()
        head += number(len(data)) + data
    target = os.path.join(os.path.dirname(os.path.abspath(__file__)), "../Boreas/pisten.bin")
    with open(target, "wb") as file:
        file.write(head + number(len(lines)) + body)
    print(f"{len(lines)} Linien, {sum(len(l[5]) for l in lines)} Punkte, {os.path.getsize(target) / 1e6:.1f} MB")


if __name__ == "__main__":
    main(sys.argv[1])
