#!/usr/bin/env python3
"""Viewer-only version of the Thunderhill road: height stretched, road coloured
by height, and our AiM racing line drawn on top. Game files are not touched.

    python3 view_road.py [stretch]      (default stretch 5)

Writes thunderhill_view.obj/.mtl/.html here.
"""
import csv, math, os, subprocess, sys
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import build_road as BR          # noqa: E402

FT = 3.28084
BANDS = 10
LINE_W = 1.5                     # racing line ribbon width, m
LIFT = 0.4                       # racing line height above the road, m (before stretch)


def ramp(t):
    """Blue (low) -> green -> yellow -> red (high)."""
    stops = [(0.0, (0.16, 0.36, 0.85)), (0.35, (0.20, 0.70, 0.45)),
             (0.65, (0.95, 0.85, 0.25)), (1.0, (0.90, 0.25, 0.20))]
    for (a, ca), (b, cb) in zip(stops, stops[1:]):
        if t <= b:
            f = (t - a) / (b - a)
            return tuple(ca[i] + (cb[i] - ca[i]) * f for i in range(3))
    return stops[-1][1]


def main():
    k = float(sys.argv[1]) if len(sys.argv) > 1 else 5.0
    U = BR.U
    xy, ele, models = BR.build()
    base = min(ele)
    top = max(ele) - base

    V, F = [], []                # F: (indices, material)
    for mo in models:
        o = mo["origin"]
        off = len(V)
        for v in mo["verts"]:
            V.append(((v[0] + o[0]) / U, (v[1] + o[1]) / U, (v[2] + o[2]) / U))
        for f in mo["faces"]:
            h = sum(V[off + i][1] for i in f) / len(f)
            band = min(BANDS - 1, int(h / top * BANDS))
            F.append(([off + i for i in f], "h%d" % band, mo["name"]))

    # scenery (bridge, stations, pit wall): placed at stretched height, but each
    # object keeps its true size so a 1 m wall doesn't become a 5 m one
    scen = os.path.join(HERE, "thunderhill_scenery.json")
    nscen = 0
    if os.path.exists(scen):
        import json
        import vir_build as B
        for mo in json.load(open(scen)):
            o = mo["origin"]
            off = len(V)
            for v in mo["verts"]:
                r = B.rotate(v, mo["matrix"])
                # store y pre-divided by k: the writer multiplies every y by k
                V.append(((r[0] + o[0]) / U, (o[1] * k + r[1]) / U / k, (r[2] + o[2]) / U))
            for f, mt in zip(mo["faces"], mo["mats"]):
                F.append((list(off + i for i in f), "s_" + mt, mo["name"]))
            nscen += 1

    # racing line: thin ribbon at the road's height under it
    rows = list(csv.DictReader(open(os.path.join(BR.TH, "line.csv"))))
    P = np.array([(float(r["east_m"]), float(r["north_m"])) for r in rows])[::2]
    C = np.array(xy)
    E = np.array(ele) - base
    n = len(P)
    line_v0 = len(V)
    m = len(C)
    for i in range(n):
        # road height under this point: project onto the nearest centreline
        # segment and interpolate, so the line doesn't step every 10 m
        j = int(np.argmin(np.linalg.norm(C - P[i], axis=1)))
        best = None
        for a in ((j - 1) % m, j):
            b = (a + 1) % m
            d = C[b] - C[a]
            f = float(np.clip(np.dot(P[i] - C[a], d) / np.dot(d, d), 0, 1))
            gap = np.linalg.norm(C[a] + f * d - P[i])
            if best is None or gap < best[0]:
                best = (gap, E[a] + f * (E[b] - E[a]))
        h = best[1]
        t = P[(i + 1) % n] - P[i - 1]
        t /= np.linalg.norm(t)
        px, pz = -t[1] * LINE_W / 2, t[0] * LINE_W / 2
        y = h + LIFT / k * 4             # small fixed gap once stretched
        V.append((P[i, 0] + px, y, P[i, 1] + pz))
        V.append((P[i, 0] - px, y, P[i, 1] - pz))
    for i in range(n):
        a, b = line_v0 + 2 * i, line_v0 + 2 * ((i + 1) % n)
        F.append(([a, b, b + 1, a + 1], "line", "RACINGLINE"))

    obj = os.path.join(HERE, "thunderhill_view.obj")
    with open(obj, "w") as f:
        f.write("# Thunderhill East with bypass, viewer only: height x%g\n" % k)
        f.write("mtllib thunderhill_view.mtl\n")
        for x, y, z in V:
            f.write("v %.3f %.3f %.3f\n" % (x, y * k, -z))
        cur_o = cur_m = None
        for idx, mt, name in F:
            if name != cur_o:
                f.write("o %s\n" % name); cur_o = name; cur_m = None
            if mt != cur_m:
                f.write("usemtl %s\n" % mt); cur_m = mt
            f.write("f " + " ".join(str(i + 1) for i in idx) + "\n")
    with open(obj.replace(".obj", ".mtl"), "w") as f:
        for b in range(BANDS):
            f.write("newmtl h%d\nKd %.3f %.3f %.3f\n\n" % ((b,) + ramp((b + .5) / BANDS)))
        f.write("newmtl line\nKd 1.000 1.000 1.000\n\n")
        f.write("newmtl s_concrete\nKd 0.85 0.85 0.82\n\n")
        f.write("newmtl s_building\nKd 0.95 0.55 0.15\n\n")

    html = obj.replace(".obj", ".html")
    subprocess.run([sys.executable, os.path.join(BR.RDP, "obj_viewer.py"), obj, html], check=True)
    # legend
    sw = "".join(
        '<div style="display:flex;gap:6px;align-items:center"><span style="width:14px;height:10px;'
        'background:rgb(%d,%d,%d)"></span>%d&ndash;%d ft</div>'
        % (tuple(int(c * 255) for c in ramp((b + .5) / BANDS)) +
           (round(b * top / BANDS * FT), round((b + 1) * top / BANDS * FT)))
        for b in reversed(range(BANDS)))
    legend = ('<div style="position:fixed;left:16px;top:70px;font:11px ui-monospace,monospace;'
              'color:#e8e6e1;background:#161920;padding:10px;border-radius:6px;line-height:1.6">'
              '<b>Height above lowest point</b><br>Height stretched &times;%g (viewer only)<br>%s'
              '<div style="display:flex;gap:6px;align-items:center;margin-top:4px">'
              '<span style="width:14px;height:3px;background:#fff"></span>Your racing line (AiM)</div>'
              '<div style="display:flex;gap:6px;align-items:center"><span style="width:14px;height:10px;'
              'background:rgb(217,217,209)"></span>Bridge, walls (true size)</div>'
              '<div style="display:flex;gap:6px;align-items:center"><span style="width:14px;height:10px;'
              'background:rgb(242,140,38)"></span>Corner station huts</div>'
              '</div>' % (k, sw))
    s = open(html).read().replace("</body>", legend + "</body>", 1)
    open(html, "w").write(s)
    print("height x%g, %.0f ft range; wrote %s" % (k, top * FT, os.path.basename(html)))


if __name__ == "__main__":
    main()
