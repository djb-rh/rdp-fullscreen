#!/usr/bin/env python3
"""Thunderhill East-with-bypass road surface in Race Drivin' model format.

    python3 build_road.py   (after AiM/tools/osm.py)

Same method as djb-rh's VIR build (experiments/vir_build.py): a flat ribbon
along the OSM centreline at USGS height, cut into ~175 m models so every
vertex fits in signed 16 bits. Width per side comes from width.csv (measured
on the NAIP photo; bad readings filled from neighbours), and the pit side is
trimmed so the road stops short of the pit wall. Without width.csv it falls
back to a plain 40 ft road.

Writes here:
  thunderhill_road.obj/.mtl   open with obj_viewer.py, or any 3D viewer
  thunderhill_road.html       self-contained WebGL viewer
  thunderhill_placements.json one entry per model: origin in game units
Also packs every model with mesh.encode, reads it back, and reports the
object-ROM bytes it needs (VIR needed 31.5 KB).
"""
import csv, json, math, os, subprocess, sys
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
# rdp-fullscreen: two levels up when this folder is its experiments/thunderhill, else djb-rh/ beside us
RDP = os.environ.get("RDP_DIR") or next((p for p in (os.path.join(HERE, "..", ".."),
                                                    os.path.join(ROOT, "djb-rh", "rdp-fullscreen"))
                                         if os.path.exists(os.path.join(p, "mesh.py"))), "")
# track data (centreline.csv, line.csv): data/ here, else the AiM pipeline's output folder
TH = next((p for p in (os.path.join(HERE, "data"), os.path.join(ROOT, "AiM", "thunderhill"))
           if os.path.exists(os.path.join(p, "centreline.csv"))), os.path.join(ROOT, "AiM", "thunderhill"))
sys.path.insert(0, RDP)
sys.path.insert(0, os.path.join(RDP, "experiments"))
import mesh                       # noqa: E402
import vir_build as B             # noqa: E402  (helpers only; nothing VIR-specific used)

STEP_M = 10.0                     # same as VIR
SEG_M = B.SEG_M                   # 175 m per model
U = B.U_PER_M
HALF = B.HALF                     # 20 ft = 800 units: the fallback half-width
HALF_M = HALF / U
MIN_HALF_M, MAX_HALF_M = 4.5, 13.0  # clamp each side, metres
WALL_GAP_M = 0.4                  # road edge stops this far short of the pit wall's centre line


def centreline():
    rows = list(csv.DictReader(open(os.path.join(TH, "centreline.csv"))))
    k = int(round(STEP_M / 2.0))  # centreline.csv is every 2 m
    rows = rows[::k]
    xy = [(float(r["east_m"]), float(r["north_m"])) for r in rows]
    ele = [float(r["usgs_m"]) for r in rows]
    return xy, ele


def _circ_median(v, ok, k):
    """Median of the trusted values within +/-k of each point (wrapping)."""
    n = len(v)
    out = np.full(n, np.nan)
    for i in range(n):
        win = [v[(i + j) % n] for j in range(-k, k + 1) if ok[(i + j) % n]]
        if win:
            out[i] = np.median(win)
    return out


def pit_wall_m():
    """The pit wall polyline (local metres), or None. Same pick as build_scenery."""
    p = os.path.join(HERE, "landmarks", "osm_all.json")
    if not os.path.exists(p):
        return None
    lat0, lon0, R = 39.5395, -122.3313, 6371000.0
    xy = lambda la, lo: (math.radians(lo - lon0) * R * math.cos(math.radians(lat0)),
                         math.radians(la - lat0) * R)
    cl = centreline()[0]
    fences = [e for e in json.load(open(p))["elements"]
              if e.get("tags", {}).get("barrier") == "fence" and e["type"] == "way"]
    def closest(f):
        return min(min(math.dist(xy(q["lat"], q["lon"]), c) for c in cl) for q in f["geometry"])
    f = min(fences, key=closest)
    return [xy(q["lat"], q["lon"]) for q in f["geometry"]]


def half_widths(xy):
    """Left and right half-widths (m) per 10 m point, plus a report dict."""
    n = len(xy)
    p = os.path.join(HERE, "width.csv")
    if not os.path.exists(p):
        return np.full(n, HALF_M), np.full(n, HALF_M), {"source": "fallback 40 ft"}
    rows = list(csv.DictReader(open(p)))
    assert len(rows) == n, "width.csv has %d rows, centreline %d" % (len(rows), n)
    Lm = np.array([float(r["left_m"]) for r in rows])
    Rm = np.array([float(r["right_m"]) for r in rows])
    bad_all = np.array([float(r["width_ft"]) < 30 for r in rows])     # stopped at curb paint / rubber
    okL = (Lm < 15.5) & (Lm > 2.5) & ~bad_all                         # 15.5+ = ran into other pavement
    okR = (Rm < 15.5) & (Rm > 2.5) & ~bad_all
    sides = []
    for v, ok in ((Lm, okL), (Rm, okR)):
        filled = np.where(ok, v, np.nan)
        for k in (3, 6, 12, 25):                                      # widen until every gap is filled
            filled = np.where(np.isnan(filled), _circ_median(v, ok, k), filled)
        filled = np.where(np.isnan(filled), HALF_M, filled)
        sm = _circ_median(filled, np.ones(n, bool), 3)                # 70 m median
        sm = (np.roll(sm, 1) + sm + np.roll(sm, -1)) / 3              # soften the steps
        sides.append(np.clip(sm, MIN_HALF_M, MAX_HALF_M))
    left, right = sides
    rep = {"source": "width.csv", "filled_left": int((~okL).sum()), "filled_right": int((~okR).sum())}

    # trim at the pit wall
    W = pit_wall_m()
    trimmed = 0
    if W:
        Wd = []
        for a, b in zip(W, W[1:]):                                    # densify to 1 m
            k = max(1, int(math.dist(a, b)))
            Wd += [(a[0] + (b[0] - a[0]) * t / k, a[1] + (b[1] - a[1]) * t / k) for t in range(k)]
        Wd = np.array(Wd)
        X = np.array(xy)
        for i in range(n):
            t = X[(i + 1) % n] - X[i - 1]
            t /= np.linalg.norm(t)
            lft = np.array([-t[1], t[0]])
            rel = Wd - X[i]
            along = rel @ t
            near = np.abs(along) < 6.0                                # wall points abreast of this station
            if not near.any():
                continue
            across = rel[near] @ lft                                  # + = left of travel
            for side, arr, sgn in (("L", left, 1), ("R", right, -1)):
                d = across * sgn
                d = d[d > 0]
                if len(d) and d.min() - WALL_GAP_M < arr[i]:
                    arr[i] = max(MIN_HALF_M, d.min() - WALL_GAP_M)
                    trimmed += 1
        rep["pit_trimmed_points"] = trimmed
    return left, right, rep


# Local height changes from the user's track walk, on top of the smoothed survey heights:
# (name, lap m at the centre, half length m, metres up (+) or down (-)), cosine-shaped.
ELEV_TWEAKS = [("T9 apex dip", 2625, 35, -2.0),    # "quite a dip here at the apex" (user 2026-12-06)
               ("T11 apex crest", 3295, 45, 1.8)]   # uphill to a blind crest at the apex, seen from a right-side turn-in


def apply_tweaks(ele):
    n = len(ele)
    for _name, c, half, dz in ELEV_TWEAKS:
        for i in range(n):
            d = min(abs(i * 10 - c), n * 10 - abs(i * 10 - c))
            if d < half:
                ele[i] += dz * 0.5 * (1 + math.cos(math.pi * d / half))
    return ele


def build(report=None):
    xy, ele = centreline()
    n = len(xy)
    # smoothing passes on the survey heights (5-point, ~50 m). 4 since 2026-12-06 (was 2): the car
    # bounced too much over T3-T5; crests drop ~0.3-0.6 m
    for _ in range(int(os.environ.get("ELEV_SMOOTH", "4"))):
        ele = B.smooth(ele)
    ele = apply_tweaks(ele)
    base = min(ele)                       # lowest point of the track = game Y 0
    hl, hr, rep = half_widths(xy)
    if report is not None:
        report.update(rep, left=hl, right=hr)
    C = [(x * U, (e - base) * U, y * U) for (x, y), e in zip(xy, ele)]
    L, Rt = [], []
    for i in range(n):
        a, b = C[(i - 1) % n], C[(i + 1) % n]
        tx, tz = b[0] - a[0], b[2] - a[2]
        m = math.hypot(tx, tz) or 1.0
        px, pz = -tz / m, tx / m
        L.append((C[i][0] + px * hl[i] * U, C[i][1], C[i][2] + pz * hl[i] * U))
        Rt.append((C[i][0] - px * hr[i] * U, C[i][1], C[i][2] - pz * hr[i] * U))
    per = max(2, int(round(SEG_M / STEP_M)))
    models, i = [], 0
    while i < n:
        j = min(i + per, n)
        idx = list(range(i, j)) + [j % n]          # share the seam; last closes the loop
        pts = [L[k] for k in idx] + [Rt[k] for k in idx]
        o = tuple(sum(p[c] for p in pts) / len(pts) for c in range(3))
        verts = [tuple(int(round(p[c] - o[c])) for c in range(3)) for p in pts]
        m = len(idx)
        models.append({"name": "THROAD%02d" % len(models), "origin": o, "verts": verts,
                       "faces": [(a, a + 1, m + a + 1, m + a) for a in range(m - 1)],
                       "mats": ["asphalt"] * (m - 1),
                       "matrix": [16384, 0, 0, 0, 16384, 0, 0, 0, 16384]})
        i = j
    return xy, ele, models


def pack(models):
    """Encode each model, read it back, compare. Returns total bytes.
    (Size doesn't depend on the address; mesh.encode itself guards 128 KB straddles.)"""
    total = 0
    for mo in models:
        m = {"verts": mo["verts"], "normals": [(0, 16384, 0)],
             "faces": [(list(f), 8) for f in mo["faces"]]}
        blob = mesh.encode(m, 0)
        back = mesh.read(blob, 0)
        if (back["verts"] != m["verts"] or
                [list(f) for f, _ in back["faces"]] != [f for f, _ in m["faces"]]):
            raise SystemExit("%s did not round-trip" % mo["name"])
        total += len(blob)
    return total


def main():
    rep = {}
    xy, ele, models = build(rep)
    n = len(xy)
    w = (rep["left"] + rep["right"]) * 3.28084
    print("road width from %s: median %.0f ft, range %.0f-%.0f ft; "
          "filled %d left / %d right bad readings; pit wall trimmed %d points"
          % (rep["source"], np.median(w), w.min(), w.max(), rep.get("filled_left", 0),
             rep.get("filled_right", 0), rep.get("pit_trimmed_points", 0)))
    length = sum(math.dist(xy[i], xy[(i + 1) % n]) for i in range(n))
    worst = max(max(abs(c) for c in v) for mo in models for v in mo["verts"])
    print("Thunderhill East with bypass: %.0f m (%.3f mi), %d road models"
          % (length, length / 1609.344, len(models)))
    print("  %d vertices, %d faces" % (sum(len(m["verts"]) for m in models),
                                       sum(len(m["faces"]) for m in models)))
    print("  largest vertex coordinate: %d units (%.0f m); s16 limit %d %s"
          % (worst, worst / U, B.S16, "OK" if worst <= B.S16 else "OVERFLOW"))
    xs = [m["origin"][0] for m in models]
    zs = [m["origin"][2] for m in models]
    print("  world extent %.2f x %.2f km; height span after smoothing %.0f ft"
          % ((max(xs) - min(xs)) / U / 1000, (max(zs) - min(zs)) / U / 1000,
             (max(ele) - min(ele)) * 3.28084))
    size = pack(models)
    print("  mesh.encode round trip OK; object ROM needed %d bytes (%.1f KB)"
          % (size, size / 1024))

    obj = os.path.join(HERE, "thunderhill_road.obj")
    B.write_obj(obj, models)
    # write_obj's header names VIR; fix the first line
    txt = open(obj).read().replace("Virginia International Raceway, Full Course",
                                   "Thunderhill Raceway Park, East Course with bypass", 1)
    open(obj, "w").write(txt)
    B.write_placements(os.path.join(HERE, "thunderhill_placements.json"), models)
    subprocess.run([sys.executable, os.path.join(RDP, "obj_viewer.py"), obj,
                    os.path.join(HERE, "thunderhill_road.html")], check=True)
    print("wrote thunderhill_road.obj/.mtl/.html, thunderhill_placements.json")


if __name__ == "__main__":
    main()
