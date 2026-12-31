#!/usr/bin/env python3
"""Sucht Beizli, WC und Rettungsstationen neben den Pisten des Alpenraums und schreibt sie nach Boreas/orte.tsv.

Quelle: OpenStreetMap (ODbL) über die Overpass-API. Höchstens ab und zu laufen lassen, der Dienst ist gratis:
  python3 -I scripts/orte.py <Ordner für die Antworten>
Schon geladene Teile im Ordner werden nicht noch einmal geholt. Die Pisten kommen aus Boreas/pisten.bin (scripts/pisten.py).
Gelesen wird die Datei von BoreasCore/Sources/BoreasCore/SlopePlaces.swift.
"""
import collections, math, os, sys, time, urllib.error, urllib.parse, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
BOX = (5.5, 43.9, 14.2, 48.2)
# Meter bis zur nächsten Piste oder Bahn. Weiter weg liegt das Dorf.
REACH = {"food": 120, "toilets": 120, "rescue": 300}
FOOD = {"restaurant", "cafe", "bar", "pub", "fast_food", "biergarten"}
QUERY = """[out:csv(::type,::id,::lat,::lon,amenity,tourism,emergency,access,name;false;"\\t")][timeout:120];
(nwr[amenity~"^(restaurant|cafe|bar|pub|fast_food|biergarten|toilets|first_aid)$"]({box});
nwr[tourism=alpine_hut]({box});
nwr[emergency~"^(ski_patrol|mountain_rescue|first_aid)$"]({box}););
out center tags;"""


def fetch(folder):
    south = BOX[1]
    while south < BOX[3]:
        west = BOX[0]
        while west < BOX[2]:
            box = f"{south:.2f},{west:.2f},{min(south + 1.1, BOX[3]):.2f},{min(west + 1.5, BOX[2]):.2f}"
            path = os.path.join(folder, f"orte_{box}.tsv")
            if not os.path.exists(path):
                data = urllib.parse.urlencode({"data": QUERY.format(box=box)}).encode()
                for attempt in range(6):
                    try:
                        request = urllib.request.Request("https://overpass-api.de/api/interpreter", data, {"User-Agent": "ski-map-build"})
                        answer = urllib.request.urlopen(request, timeout=180).read()
                        break
                    except (urllib.error.URLError, TimeoutError) as error:
                        print(box, error, file=sys.stderr)
                        time.sleep(60 * (attempt + 1))
                else:
                    sys.exit(f"{box} nicht geladen")
                with open(path, "wb") as file:
                    file.write(answer)
                # Schneller sperrt der Dienst für eine Weile aus.
                time.sleep(20)
            print(box, os.path.getsize(path), flush=True)
            yield path
            west += 1.5
        south += 1.1


def number(data, at):
    value = shift = 0
    while True:
        byte = data[at]
        value |= (byte & 127) << shift
        at, shift = at + 1, shift + 7
        if byte < 128:
            return value, at


def signed(data, at):
    value, at = number(data, at)
    return (value >> 1 if value & 1 == 0 else -((value + 1) >> 1)), at


def lines():
    """Alle Linien aus pisten.bin, siehe pisten.py."""
    with open(os.path.join(HERE, "../Boreas/pisten.bin"), "rb") as file:
        data = file.read()
    count, at = number(data, 5)
    for _ in range(count):
        size, at = number(data, at)
        at += size
    count, at = number(data, at)
    for _ in range(count):
        length, at = number(data, at)
        end = at + length
        for _ in range(4):
            _, at = signed(data, at)
        at += 1
        for _ in range(3):
            _, at = number(data, at)
        areas, at = number(data, at)
        for _ in range(areas):
            _, at = number(data, at)
        size, at = number(data, at)
        lat = lon = 0
        points = []
        for _ in range(size):
            a, at = signed(data, at)
            b, at = signed(data, at)
            lat, lon = lat + a, lon + b
            points.append((lat / 1e5 * 111195, lon / 1e5 * 111195))
        assert at == end
        yield points


def main(folder):
    found = {}
    for path in list(fetch(folder)):
        with open(path, encoding="utf-8") as file:
            rows = []
            for line in file.read().split("\n"):
                if line.count("\t") == 8:
                    rows.append(line)
                elif line:
                    # Ein Name darf einen Zeilenumbruch enthalten.
                    rows[-1] += " " + line
            for line in rows:
                kind, number_, lat, lon, amenity, tourism, emergency, access, name = line.split("\t")
                if access in ("private", "no"):
                    continue
                sort = ("rescue" if emergency or amenity == "first_aid" else "toilets" if amenity == "toilets"
                        else "food" if amenity in FOOD or tourism == "alpine_hut" else None)
                if sort and lat:
                    found[kind + number_] = (sort, float(lat), float(lon), " ".join(name.split()))
    cell = 400
    grid = collections.defaultdict(list)
    for points in lines():
        for a, b in zip(points, points[1:]):
            # Grad in Meter, Osten noch ohne die Verkürzung nach Norden: Die kommt beim Abstand dazu.
            steps = max(1, int(math.dist(a, b) / 200))
            for i in range(steps):
                part = [(a[0] + (b[0] - a[0]) * j / steps, a[1] + (b[1] - a[1]) * j / steps) for j in (i, i + 1)]
                grid[int(part[0][0] // cell), int(part[0][1] // cell)].append(part)

    def distance(lat, lon):
        x, y, shrink = lat * 111195, lon * 111195, math.cos(math.radians(lat))
        best = math.inf
        for i in range(-2, 3):
            for j in range(-2, 3):
                for a, b in grid.get((int(x // cell) + i, int(y // cell) + j), ()):
                    ax, ay, bx, by = a[0] - x, (a[1] - y) * shrink, b[0] - x, (b[1] - y) * shrink
                    dx, dy = bx - ax, by - ay
                    square = dx * dx + dy * dy
                    t = max(0, min(1, -(ax * dx + ay * dy) / square)) if square else 0
                    best = min(best, math.hypot(ax + t * dx, ay + t * dy))
        return best

    kept = sorted((sort, lat, lon, name) for sort, lat, lon, name in found.values() if distance(lat, lon) <= REACH[sort])
    # Dasselbe Haus steht oft zweimal da, als Punkt und als Gebäude.
    result = []
    for place in kept:
        near = [p for p in result[-200:] if p[0] == place[0] and p[3] == place[3] and abs(p[1] - place[1]) < 0.0007 and abs(p[2] - place[2]) < 0.001]
        if not near:
            result.append(place)
    with open(os.path.join(HERE, "../Boreas/orte.tsv"), "w", encoding="utf-8") as file:
        file.write("# © OpenStreetMap-Mitwirkende, ODbL. Erzeugt mit scripts/orte.py\n")
        for sort, lat, lon, name in result:
            file.write(f"{sort}\t{lat:.5f}\t{lon:.5f}\t{name}\n")
    print(len(found), "gefunden,", len(result), "neben Pisten:", dict(collections.Counter(p[0] for p in result)))


if __name__ == "__main__":
    main(sys.argv[1])
