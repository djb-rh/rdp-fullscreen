#!/usr/bin/env python3
"""Measure Thunderhill's paved width from the USGS NAIP aerial photo.

    python3 width.py        (after aerial.py has cached the full-lap photo)

Every 10 m along the OSM centreline, walk out to each side across the photo
and find where the grey pavement ends. Grey = little colour tint; the dry
grass is strongly tinted (measured: asphalt tint ~0.05, grass ~0.2).
Near-black rubber and red/white curbs count as pavement, and red ones are tallied separately.

Writes:
  width.csv   dist_m, left_m, right_m, width_ft, width_smooth_ft, shift_m (paved centre vs OSM,
              + = right), curb_left, curb_right, capped (pavement ran on: pit lane,
              paddock or runoff)
  width.png   width along the lap, and a map coloured by width
"""
import csv, math, os, sys
import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import aerial as A                      # noqa: E402

TH = next((p for p in (os.path.join(HERE, "data"), os.path.join(HERE, "..", "AiM", "thunderhill"))
           if os.path.exists(os.path.join(p, "centreline.csv"))), os.path.join(HERE, "..", "AiM", "thunderhill"))
FT = 3.28084
EVERY = 5                               # centreline rows are 2 m -> 10 m
STEP = 0.25                             # m per sample across the road
MAX_SIDE = 16.0                         # stop looking this far from the centreline
GAP = 1.5                               # this much non-pavement ends the road
TINT_MAX = 0.13
DARK = 90                               # grass is ~140 bright; rubber well below this


def main():
    C = list(csv.DictReader(open(os.path.join(TH, "centreline.csv"))))
    lat = np.array([float(r["lat"]) for r in C])
    lon = np.array([float(r["lon"]) for r in C])
    E = np.array([(float(r["east_m"]), float(r["north_m"])) for r in C])
    dlat = A.MARGIN / 111320
    dlon = A.MARGIN / (111320 * math.cos(math.radians(lat.mean())))
    img, (X0, Y0, X1, Y1) = A.photo(lat.min() - dlat, lat.max() + dlat,
                                   lon.min() - dlon, lon.max() + dlon)
    px = np.asarray(img).astype(float)
    # 3x3 average to calm JPEG noise
    k = np.zeros_like(px)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            k += np.roll(np.roll(px, dy, 0), dx, 1)
    px = k / 9
    mx = px.max(2)
    tint = (mx - px.min(2)) / np.maximum(mx, 1)
    red = (px[:, :, 0] - px[:, :, 1] > 35) & (px[:, :, 0] > 120)
    # rubbered racing line is near-black, and its tint reads high only because it is so dark
    paved = (tint < TINT_MAX) | (mx < DARK) | red

    t = np.gradient(E, axis=0)
    t /= np.linalg.norm(t, axis=1)[:, None]
    right = np.c_[t[:, 1], -t[:, 0]]
    coslat = math.cos(math.radians(lat.mean()))

    def P(q, i):
        la = lat[i] + (q[1] - E[i, 1]) / 111320
        lo = lon[i] + (q[0] - E[i, 0]) / (111320 * coslat)
        x, y = A.merc(la, lo)
        return (int((x - X0) / (X1 - X0) * img.width),
                int((Y1 - y) / (Y1 - Y0) * img.height))

    def side(i, sgn):
        last, miss, curb = 0.0, 0.0, False
        s = 0.0
        while s <= MAX_SIDE:
            x, y = P(E[i] + sgn * s * right[i], i)
            if paved[y, x]:
                last, miss = s, 0.0
                curb |= bool(red[y, x])
            else:
                miss += STEP
                if miss >= GAP and s > 2:
                    return last, curb, False
            s += STEP
        return last, curb, True

    rows = []
    for i in range(0, len(C), EVERY):
        L, cl, capL = side(i, -1)
        R, cr, capR = side(i, +1)
        rows.append((float(C[i]["dist_m"]), L, R, (L + R) * FT, (R - L) / 2,
                     int(cl), int(cr), int(capL or capR)))
    # running median over 7 sections (70 m), skipping capped ones. Removes the
    # odd short reading where a measurement stops at white curb paint.
    n = len(rows)
    smooth = []
    for i in range(n):
        win = [rows[(i + j) % n][3] for j in range(-3, 4) if not rows[(i + j) % n][7]]
        smooth.append(float(np.median(win)) if win else float("nan"))
    with open(os.path.join(HERE, "width.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["dist_m", "left_m", "right_m", "width_ft", "width_smooth_ft", "shift_m",
                    "curb_left", "curb_right", "capped"])
        for r, sm in zip(rows, smooth):
            w.writerow(["%.0f" % r[0], "%.2f" % r[1], "%.2f" % r[2], "%.1f" % r[3],
                        "%.1f" % sm, "%.2f" % r[4]] + list(r[5:]))

    R = np.array(rows)
    ok = R[:, 7] == 0
    wft = R[ok, 3]
    print("cross-sections: %d, clean %d, ran into other pavement %d"
          % (len(R), ok.sum(), (~ok).sum()))
    print("paved width (clean sections): median %.0f ft, 10-90%% %.0f-%.0f ft"
          % (np.median(wft), *np.percentile(wft, [10, 90])))
    sm = np.array(smooth)
    print("smoothed over 70 m: median %.0f ft, 10-90%% %.0f-%.0f ft, min %.0f, max %.0f"
          % (np.nanmedian(sm), *np.nanpercentile(sm, [10, 90]), np.nanmin(sm), np.nanmax(sm)))
    wide, start = [], None
    for i, v in enumerate(sm):
        if v > 46 and start is None:
            start = i
        if (not v > 46 or i == n - 1) and start is not None:
            if i - start >= 2:
                wide.append((rows[start][0], rows[i - 1][0], np.nanmax(sm[start:i])))
            start = None
    for a_, b_, m_ in wide:
        print("  wider than 46 ft: %4.0f-%4.0f m (%.2f-%.2f mi), up to %.0f ft"
              % (a_, b_, a_ / 1609.344, b_ / 1609.344, m_))
    print("paved centre vs OSM centreline: median %.1f m (+ = right), 10-90%% %.1f..%.1f"
          % (np.median(R[ok, 4]), *np.percentile(R[ok, 4], [10, 90])))
    print("sections with red curb: %d" % int(((R[:, 5] + R[:, 6]) > 0).sum()))

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(1, 2, figsize=(15, 7), gridspec_kw={"width_ratios": [1.4, 1]})
    d = R[:, 0] / 1609.344
    ax[0].plot(d[ok], R[ok, 3], ".", ms=3, label="clean section")
    ax[0].plot(d, smooth, "-", color="k", lw=1.2, label="smoothed (70 m median)")
    ax[0].plot(d[~ok], R[~ok, 3], "x", ms=3, color="0.6", label="ran into pit lane / paddock / runoff")
    ax[0].axhline(40, color="r", ls=":", label="40 ft (current game road)")
    ax[0].set_xlabel("miles from timing line"); ax[0].set_ylabel("paved width, ft")
    ax[0].set_ylim(0, 110); ax[0].legend(); ax[0].grid(alpha=.3)
    idx = np.arange(0, len(C), EVERY)
    sc = ax[1].scatter(E[idx[ok], 0], E[idx[ok], 1], c=R[ok, 3], s=10, cmap="viridis",
                       vmin=25, vmax=60)
    ax[1].plot(E[idx[~ok], 0], E[idx[~ok], 1], "x", ms=3, color="0.6")
    ax[1].set_aspect("equal"); ax[1].grid(alpha=.3)
    fig.colorbar(sc, ax=ax[1], label="paved width, ft")
    fig.suptitle("Thunderhill East with bypass: paved width from USGS NAIP photo")
    fig.tight_layout()
    fig.savefig(os.path.join(HERE, "width.png"), dpi=100)
    print("wrote width.csv, width.png")


if __name__ == "__main__":
    main()
