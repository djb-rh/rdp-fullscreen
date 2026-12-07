#!/usr/bin/env python3
"""Thunderhill scenery: the footbridge, the corner (marshal) stations and the pit wall.

    python3 build_scenery.py      (after build_road.py; uses landmarks/osm_all.json)

Positions are from OpenStreetMap (ODbL), checked against the USGS NAIP photo.
Ground height is USGS 3DEP 10 m (cached in landmarks/ground.json); things right
beside the track sit at the road's own height so they don't float or sink.

Sizes NOT in any data, so assumed (change them here):
  footbridge  3 m deck, 5.5 m clear over the road
  station     2.5 x 2.5 m hut, 2.6 m tall; its protective wall 1.2 m tall, 0.3 m thick
  pit wall    1.05 m tall, 0.25 m thick (same as VIR)

Writes thunderhill_scenery.json (models in game units, same form as the road's)
and prints the object-ROM bytes for each piece.
"""
import csv, json, math, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import build_road as BR                                   # noqa: E402  (sets up djb-rh paths)
import mesh                                               # noqa: E402
import vir_structures as S                                # noqa: E402
import vir_extras as X                                    # noqa: E402
import vir_build as B                                     # noqa: E402
sys.path.insert(0, os.path.join(BR.ROOT, "AiM", "tools"))
try:
    from elevation import fetch                           # noqa: E402  (AiM/tools: only to refresh ground.json)
except ImportError:
    def fetch(*a, **k):
        raise SystemExit("landmarks/ground.json is missing and AiM/tools/elevation.py is not here to rebuild it")

U = BR.U
LAT0, LON0 = 39.5395, -122.3313                           # same origin as centreline.csv
R = 6371000.0
OSM = os.path.join(HERE, "landmarks", "osm_all.json")
GROUND = os.path.join(HERE, "landmarks", "ground.json")

BRIDGE_DECK_M, BRIDGE_CLEAR_M = 3.0, 5.5
HUT_M, HUT_H = 2.5, 2.6
STATION_WALL_H, STATION_WALL_T = 1.2, 0.3
PIT_WALL_H, PIT_WALL_T = 1.05, 0.25
WALL_STEP_M = 30.0            # wall sections (game polygon budget: 10 m was too many)
STATION_MAX_M = 60.0          # skip posts further than this from the centreline (#10C)


def xy(la, lo):
    return (math.radians(lo - LON0) * R * math.cos(math.radians(LAT0)),
            math.radians(la - LAT0) * R)


def ll(x, y):
    return (LAT0 + math.degrees(y / R),
            LON0 + math.degrees(x / (R * math.cos(math.radians(LAT0)))))


def resample(P, step):
    out, carry = [P[0]], 0.0
    for a, b in zip(P, P[1:]):
        seg = math.dist(a, b)
        t = step - carry
        while t < seg:
            f = t / seg
            out.append((a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f))
            t += step
        carry = seg - (t - step)
    if math.dist(out[-1], P[-1]) > 0.5:
        out.append(P[-1])
    return out


def cost(models):
    total = 0
    for m in models:
        mm = {"verts": [tuple(int(round(c)) for c in v) for v in m["verts"]],
              "normals": [(0, 16384, 0)], "faces": [(list(f), 8) for f in m["faces"]]}
        total += len(mesh.encode(mm, 0))
    return total


def main():
    xy_c, ele, _ = BR.build()                 # 10 m centreline and smoothed road height
    base = min(ele)
    n = len(xy_c)

    def nearest(p):
        j = min(range(n), key=lambda k: math.dist(xy_c[k], p))
        return j, math.dist(xy_c[j], p)

    def road_y(p):
        return (ele[nearest(p)[0]] - base) * U

    d = json.load(open(OSM))
    E = d["elements"]
    posts = [e for e in E if e.get("tags", {}).get("highway") == "marshal_post"]
    walls = [e for e in E if e.get("tags", {}).get("barrier") == "yes" and e["type"] == "way"]
    fences = [e for e in E if e.get("tags", {}).get("barrier") == "fence" and e["type"] == "way"]
    bridge = [e for e in E if e.get("tags", {}).get("bridge") == "yes"][0]

    # ---- ground heights for the stations (cached) ----
    want = []
    for e in posts:
        want.append(xy(e["lat"], e["lon"]))
    gcache = json.load(open(GROUND)) if os.path.exists(GROUND) else {}
    need = [p for p in want if "%.1f,%.1f" % p not in gcache]
    if need:
        print("fetching USGS ground for %d points ..." % len(need))
        for p, h in zip(need, fetch([ll(*p) for p in need])):
            gcache["%.1f,%.1f" % p] = h
        json.dump(gcache, open(GROUND, "w"))

    def ground_y(p):
        return (gcache["%.1f,%.1f" % p] - base) * U

    models, report = [], []

    # ---- footbridge ----
    P = [xy(q["lat"], q["lon"]) for q in bridge["geometry"]]
    (x0, z0), (x1, z1) = P[0], P[-1]
    span = math.dist(P[0], P[-1])
    dx, dz = x1 - x0, z1 - z0
    L2 = dx * dx + dz * dz
    def to_span(q):                    # distance from a point to the bridge segment
        t = max(0.0, min(1.0, ((q[0] - x0) * dx + (q[1] - z0) * dz) / L2))
        return math.dist(q, (x0 + t * dx, z0 + t * dz))
    j = min(range(n), key=lambda k: to_span(xy_c[k]))
    br = X.bridge(span, deck_w_m=BRIDGE_DECK_M, clear_m=BRIDGE_CLEAR_M)
    # X.bridge puts the deck centre at its origin; shift so the span centre is the
    # OSM midpoint, and set the height from the road under the crossing.
    mx, mz = (x0 + x1) / 2, (z0 + z1) / 2
    bm = {"name": "FOOTBRIDGE", "origin": (mx * U, (ele[j] - base) * U, mz * U),
          "verts": br["verts"], "faces": br["faces"], "mats": br["mats"],
          "matrix": B.yaw_matrix(dx, -dz)}
    models.append(bm)
    report.append(("Footbridge, %.0f m span, crosses at lap %.0f m" % (span, j * BR.STEP_M),
                   [bm]))

    # ---- corner stations: hut + its protective wall ----
    st_models = []
    for e in sorted(posts, key=lambda e: nearest(xy(e["lat"], e["lon"]))[0]):
        name = e["tags"].get("name", "?")
        p = xy(e["lat"], e["lon"])
        k, off = nearest(p)
        if off > STATION_MAX_M:
            print("  skipping station %s: %.0f m from the track" % (name, off))
            continue
        # square hut facing the track
        tx, tz = xy_c[k][0] - p[0], xy_c[k][1] - p[1]
        m = math.hypot(tx, tz) or 1.0
        ux, uz = tx / m, tz / m
        h = HUT_M / 2
        ring = [((p[0] + (a * ux - b * uz) * h) * U, (p[1] + (a * uz + b * ux) * h) * U)
                for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
        hut = S.extrude("ST%sHUT" % name, ring, ground_y(p), HUT_H, "building")
        st_models.append(hut)
        # the mapped wall closest to this post
        best = min(walls, key=lambda w: min(math.dist(xy(q["lat"], q["lon"]), p)
                                            for q in w["geometry"]))
        W = [xy(q["lat"], q["lon"]) for q in best["geometry"]]
        if min(math.dist(w, p) for w in W) < 30:
            path = [(q[0] * U, ground_y(p), q[1] * U) for q in resample(W, WALL_STEP_M)]
            st_models += S.wall("ST%sWALL" % name, path, STATION_WALL_H, STATION_WALL_T,
                                "concrete")
        print("  station %-3s lap %4.0f m, %2.0f m from centreline" % (name, k * BR.STEP_M, off))
    models += st_models
    report.append(("Corner stations (%d, hut + wall each)"
                   % sum(1 for m in st_models if m["name"].endswith("HUT")), st_models))

    # ---- pit wall: the OSM fence beside the front straight ----
    pit = min(fences, key=lambda f: min(nearest(xy(q["lat"], q["lon"]))[1]
                                        for q in f["geometry"]))
    W = resample([xy(q["lat"], q["lon"]) for q in pit["geometry"]], WALL_STEP_M)
    offs = [nearest(w)[1] for w in W]
    path = [(w[0] * U, road_y(w), w[1] * U) for w in W]
    pw = S.wall("PITWALL", path, PIT_WALL_H, PIT_WALL_T, "concrete")
    models += pw
    length = sum(math.dist(a, b) for a, b in zip(W, W[1:]))
    report.append(("Pit wall, %.0f m, %.1f-%.1f m from the centreline"
                   % (length, min(offs), max(offs)), pw))

    worst = max(max(abs(c) for c in v) for m in models for v in m["verts"])
    print("\nlargest vertex coordinate %d of %d %s" % (worst, B.S16,
                                                       "OK" if worst <= B.S16 else "OVERFLOW"))
    tot = 0
    for label, ms in report:
        c = cost(ms)
        tot += c
        print("  %-62s %5d bytes" % (label, c))
    print("  %-62s %5d bytes (%.1f KB)" % ("scenery total", tot, tot / 1024))
    road = 13660
    print("  %-62s %5d bytes (%.1f KB)" % ("road + scenery", road + tot, (road + tot) / 1024))
    json.dump([{k: v for k, v in m.items()} for m in models],
              open(os.path.join(HERE, "thunderhill_scenery.json"), "w"))
    print("wrote thunderhill_scenery.json (%d models)" % len(models))
    # gap between the pit wall's track face and the (trimmed) road edge beside it
    hl, hr, _ = BR.half_widths(xy_c)
    gaps = []
    for w in W:
        k, _ = nearest(w)
        a, b = xy_c[k - 1], xy_c[(k + 1) % n]
        tx, tz = b[0] - a[0], b[1] - a[1]
        m = math.hypot(tx, tz)
        across = ((w[0] - xy_c[k][0]) * -tz + (w[1] - xy_c[k][1]) * tx) / m   # + = left
        edge = hl[k] if across > 0 else hr[k]
        gaps.append(abs(across) - PIT_WALL_T / 2 - edge)
    print("pit wall face to road edge: min %.2f m, median %.2f m %s"
          % (min(gaps), sorted(gaps)[len(gaps) // 2],
             "OK" if min(gaps) > 0 else "WARNING: wall overlaps the road"))


if __name__ == "__main__":
    main()
