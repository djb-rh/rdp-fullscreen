#!/usr/bin/env python3
"""Aerial photo of a stretch of track, with the OSM road and our racing line drawn on it.

    python3 aerial.py [from_m to_m]     (default 3150 3550: the S-bend after 2.05 mi)

Imagery: USGS NAIP aerial photos via the National Map (public domain), cached in aerial/cache/.
Writes aerial/sbend_<from>_<to>.png.
"""
import csv, math, os, sys, time, urllib.error, urllib.request
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
TH = next((p for p in (os.path.join(HERE, "data"), os.path.join(HERE, "..", "AiM", "thunderhill"))
           if os.path.exists(os.path.join(p, "centreline.csv"))), os.path.join(HERE, "..", "AiM", "thunderhill"))
CACHE = os.path.join(HERE, "aerial", "cache")
URL = ("https://imagery.nationalmap.gov/arcgis/rest/services/USGSNAIPImagery/ImageServer/"
       "exportImage?bbox=%.2f,%.2f,%.2f,%.2f&bboxSR=3857&imageSR=3857&size=%d,%d&format=jpg&f=image")
M_PX = 0.5                       # metres per pixel on the ground (NAIP is ~0.6 m)
HALF = 6.1                       # 40 ft road, half width in m
MARGIN = 40.0                    # metres around the stretch


def merc(lat, lon):
    R = 6378137.0
    return R * math.radians(lon), R * math.asinh(math.tan(math.radians(lat)))


def photo(lat_min, lat_max, lon_min, lon_max):
    """NAIP photo of the box, cached. Returns image and the Web Mercator box."""
    x0, y0 = merc(lat_min, lon_min)
    x1, y1 = merc(lat_max, lon_max)
    k = 1 / math.cos(math.radians((lat_min + lat_max) / 2))    # mercator stretch
    w, h = int((x1 - x0) / k / M_PX), int((y1 - y0) / k / M_PX)
    p = os.path.join(CACHE, "naip_%.5f_%.5f_%.5f_%.5f.jpg" % (lat_min, lat_max, lon_min, lon_max))
    if not os.path.exists(p):
        os.makedirs(CACHE, exist_ok=True)
        req = urllib.request.Request(URL % (x0, y0, x1, y1, w, h),
                                     headers={"User-Agent": "rdp-hobby/1.0"})
        data = urllib.request.urlopen(req, timeout=120).read()
        if not data.startswith(b"\xff\xd8"):
            raise SystemExit("NAIP service did not return a JPEG")
        open(p, "wb").write(data)
    return Image.open(p).convert("RGB"), (x0, y0, x1, y1)


def main():
    a = float(sys.argv[1]) if len(sys.argv) > 1 else 3150
    b = float(sys.argv[2]) if len(sys.argv) > 2 else 3550
    C = [r for r in csv.DictReader(open(os.path.join(TH, "centreline.csv")))]
    seg = [r for r in C if a <= float(r["dist_m"]) <= b]
    lat = np.array([float(r["lat"]) for r in seg]); lon = np.array([float(r["lon"]) for r in seg])
    dlat = MARGIN / 111320; dlon = MARGIN / (111320 * math.cos(math.radians(lat.mean())))
    img, (X0, Y0, X1, Y1) = photo(lat.min() - dlat, lat.max() + dlat,
                                  lon.min() - dlon, lon.max() + dlon)

    def P(la, lo):
        xy = np.array([merc(p, q) for p, q in zip(la, lo)])
        return ((xy[:, 0] - X0) / (X1 - X0) * img.width,
                (Y1 - xy[:, 1]) / (Y1 - Y0) * img.height)

    # road edges: offset the centreline in local metres, then back to lat/lon
    E = np.array([(float(r["east_m"]), float(r["north_m"])) for r in seg])
    t = np.gradient(E, axis=0); t /= np.linalg.norm(t, axis=1)[:, None]
    nrm = np.c_[-t[:, 1], t[:, 0]]
    lat0, lon0 = float(seg[0]["lat"]), float(seg[0]["lon"])
    def ll(Q):
        return (lat0 + (Q[:, 1] - E[0, 1]) / 111320,
                lon0 + (Q[:, 0] - E[0, 0]) / (111320 * math.cos(math.radians(lat0))))

    L = [r for r in csv.DictReader(open(os.path.join(TH, "line.csv")))]
    rl_lat = np.array([float(r["lat"]) for r in L]); rl_lon = np.array([float(r["lon"]) for r in L])
    keep = ((rl_lat > lat.min() - dlat) & (rl_lat < lat.max() + dlat) &
            (rl_lon > lon.min() - dlon) & (rl_lon < lon.max() + dlon))

    fig, ax = plt.subplots(figsize=(img.width / 110, img.height / 110 + 0.4))   # photo at full resolution
    ax.imshow(img)
    for side in (1, -1):
        ax.plot(*P(*ll(E + side * HALF * nrm)), color="#38d0ff", lw=1.2, ls="--",
                label="OSM road edges (40 ft)" if side == 1 else None)
    ax.plot(*P(lat, lon), color="#38d0ff", lw=0.8, alpha=.6, label="OSM centreline")
    ax.plot(*P(rl_lat[keep], rl_lon[keep]), ".", color="white", ms=2.5,
            label="your racing line (AiM, 2 m dots)")
    every = 50 if b - a <= 1000 else 125       # label every 100 m, or 250 m for a full lap
    for r in seg[::every]:
        x, y = P([float(r["lat"])], [float(r["lon"])])
        ax.annotate("%.0f m" % float(r["dist_m"]), (x[0], y[0]), color="yellow", fontsize=9,
                    xytext=(8, 0), textcoords="offset points")
    ax.set_xlim(0, img.width); ax.set_ylim(img.height, 0)
    ax.axis("off"); ax.legend(loc="lower left", fontsize=9)
    ax.set_title("Thunderhill, %.0f-%.0f m along the lap. Photo: USGS NAIP" % (a, b))
    out = os.path.join(HERE, "aerial", "aerial_%d_%d.png" % (a, b))
    fig.tight_layout(); fig.savefig(out, dpi=110)
    print("wrote", out)


if __name__ == "__main__":
    main()
