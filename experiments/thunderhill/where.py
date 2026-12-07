"""Where was the car when the driver pressed Esc?

    python3 where.py                 # the latest drive in drives/
    python3 where.py drives/<name>   # a given one

Reads stop.txt (written by where.lua on quit) and thc_build/info.json (the build's centreline,
corners and brake-board spots). Corner numbers are this project's own (1 = first corner after the
start line), not Thunderhill's official turn numbers.
"""
import glob, json, math, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
U = 131.234                                    # game units per metre


def main():
    d = sys.argv[1] if len(sys.argv) > 1 else sorted(glob.glob(os.path.join(HERE, "drives", "*/")))[-1]
    stop = os.path.join(d, "stop.txt")
    if not os.path.exists(stop):
        sys.exit("no stop.txt in %s (was it quit with Esc?)" % d)
    s = {k: int(float(v)) for k, v in (l.split() for l in open(stop) if l.strip())}
    info = json.load(open(os.path.join(HERE, "thc_build", "info.json")))
    C = info["centre_10m"]; n = len(C); lap = n * 10.0
    x, z = s["x"], s["z"]

    # nearest point on the centreline, interpolated between 10 m points
    best = None
    for i in range(n):
        a, b = C[i], C[(i + 1) % n]
        tx, tz = b[0] - a[0], b[1] - a[1]; tl2 = tx * tx + tz * tz or 1
        t = max(0.0, min(1.0, ((x - a[0]) * tx + (z - a[1]) * tz) / tl2))
        px, pz = a[0] + tx * t, a[1] + tz * t
        dd = (x - px) ** 2 + (z - pz) ** 2
        if best is None or dd < best[0]:
            best = (dd, i, t, tx, tz)
    dd, i, t, tx, tz = best
    m = (i + t) * 10.0
    if m > lap - 10:                           # just short of the line reads as the line
        m = max(0.0, m - lap)
    tl = math.sqrt(tx * tx + tz * tz) or 1
    lat = ((x - C[i][0]) * -tz + (z - C[i][1]) * tx) / tl / U        # + = left of the direction of travel
    def rel_to_track(dx, dz):
        return math.degrees(math.atan2(tx * dz - tz * dx, tx * dx + tz * dz))
    rel = None                                  # where the car faces (its own heading)
    if "face_sin" in s:
        rel = rel_to_track(s["face_sin"], s["face_cos"])
    moving = None                               # which way it last rolled
    if s.get("heading_dx") or s.get("heading_dz"):
        moving = rel_to_track(s["heading_dx"], s["heading_dz"])

    corners = info["corners"]; turn_in = info["turn_in_m"]; ft = info["boards_ft"]
    ahead = lambda target: (target - m) % lap
    nxt = min(range(len(corners)), key=lambda k: ahead(turn_in[k]))
    inside = [k for k, (a, b, _) in enumerate(corners) if a <= m <= b]

    print("Drive: %s" % os.path.basename(os.path.normpath(d)))
    print("Lap distance: %.0f m past the start line (lap is %.0f m)" % (m, lap))
    side = "left" if lat > 0 else "right"
    print("Across the track: %.1f m %s of the centre line%s" % (abs(lat), side,
          " (off the paved road)" if s.get("offroad") == 6 else ""))
    if rel is not None:
        print("Pointing: %s" % ("along the track" if abs(rel) < 10 else
                                "%.0f degrees %s of the track direction" % (abs(rel), "left" if rel > 0 else "right")
                                if abs(rel) < 150 else "backwards"))
    if moving is not None and s.get("mph", 0) >= 0 and rel is not None:
        roll = "forwards" if abs(((moving - rel) + 180) % 360 - 180) < 90 else "backwards"
        print("Speed: about %d mph, last rolling %s" % (s.get("mph", 0), roll))
    else:
        print("Speed: about %d mph" % s.get("mph", 0))
    if inside:
        k = inside[0]; a, b, lr = corners[k]
        print("In corner %d (%s, %.0f-%.0f m), %.0f m in" % (k + 1, "left" if lr == "L" else "right", a, b, m - a))
    a, b, lr = corners[nxt]
    print("Next corner: %d (%s), turn-in at %.0f m, %.0f m ahead" % (nxt + 1, "left" if lr == "L" else "right",
                                                                   turn_in[nxt], ahead(turn_in[nxt])))
    boards = [] if nxt + 1 in info.get("no_boards", []) else [(f, ahead(turn_in[nxt] - f * 0.3048)) for f in ft]
    passed = [f for f, dist in boards if dist > ahead(turn_in[nxt])]
    upcoming = [(f, dist) for f, dist in boards if f not in passed]
    if not boards:
        print("No brake boards before that corner")
    elif upcoming:
        f, dist = upcoming[0]
        print("Next brake board: the %d ft board, %.0f m ahead" % (f, dist))
    else:
        print("Past all three brake boards for that corner")
    shots = sorted(glob.glob(os.path.join(d, "**", "*.png"), recursive=True), key=os.path.getmtime)
    if shots:
        print("Screenshot at quit: %s" % shots[-1])


if __name__ == "__main__":
    main()
