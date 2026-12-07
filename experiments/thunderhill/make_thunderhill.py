#!/usr/bin/env python3
"""Build a playable cockpit (racedriv) set with Thunderhill as the one world.

    python3 make_thunderhill.py ROMSET_DIR [-o OUTDIR]

ROMSET_DIR holds the stock racedriv files (loose). Output: OUTDIR/racedriv, a
complete loose MAME set. Every track in the menu runs Thunderhill.

How (all of it Donnie's tested code, fed our data):
  * object ROM: our road + scenery models go into the space only Super Stunt
    scenery used (experiments/virrom.py, with its model list swapped for ours)
  * DSK: rdtrack's "one world" build (rdtrack/make.py): our placements, a 4x4
    cell grid, and a road segment table generated from OUR centreline every
    ~25 m (worldgen.segment_records), so the car drives on what it sees.
    The start line is the timing line (lap distance 0).
  * drones: none (an empty drone list; stock paths would run through empty space).

Conventions found in the stock data (2026-12-05): models and placements are
Y up; the segment table's elev is the opposite sign (stock OVERP deck = -800);
segment records swap x and z relative to placements.
"""
import argparse, json, math, os, shutil, struct, sys

HERE = os.path.dirname(os.path.abspath(__file__))
DJB = os.environ.get("RDP_DIR") or next((p for p in (os.path.join(HERE, "..", ".."),
                                                    os.path.join(HERE, "..", "djb-rh", "rdp-fullscreen"))
                                         if os.path.exists(os.path.join(p, "mesh.py"))), "")
# rdp-fullscreen: either two levels up (this folder is experiments/thunderhill) or djb-rh/ beside it
sys.path[:0] = [HERE, DJB, os.path.join(DJB, "experiments")]
import build_road as BR                                    # noqa: E402
from rdtrack import dsk, document, worldgen, build, drones  # noqa: E402
from rdtrack import compile as comp                        # noqa: E402

U = BR.U
if os.environ.get("FLAT"):                         # test: every height = 0
    _cl = BR.centreline
    BR.centreline = lambda: (lambda r: (r[0], [0.0] * len(r[1])))(_cl())
# Segment spacing. The physics has one plane per segment, so every change of slope or bank is a
# step the car feels. 12.5 m halves each step (user 2026-12-06: Turns 3-5 "bouncing so much").
SEG_M = float(os.environ.get("SEG_M", "12.5"))    # stock STEP 3300 units = 25.1 m
# The game's clock tops out at 90 s (22500 units, measured), so no single stretch may need more
# than that. Time is topped up at GATES; only GATES_SHOWN get a CHECKPOINT gantry (user,
# 2026-12-06: start line plus one, between corners 6 and 7 - the gantries were distracting).
GATES = (800.0, 1825.0, 2550.0, 3250.0, 3950.0)
GATES_SHOWN = (1825.0,)
BEST_LAP_S = 126.271              # the user's best clean bypass lap (AiM, 2011-05-14 session _003 lap 4)
GATE_AWARD_S = 60                  # each top-up (stock 32 s); the 90 s ceiling still applies
# face colours, as stock uses them: road surface 58, kerb/edge 38/40, barn walls 5
COLOUR = {"kerb_red": 35, "kerb_white": 47, "asphalt": 40, "line": 58, "concrete": 5, "building": 5, "steel": 38, "deck": 40,
          "grass": 44, "white": 47, "black": 33}
# colour codes measured from a swatch strip in the game: 47 white, 33 black, 41 yellow,
# 5 light grey (160) = concrete (was 38, a dark slate close to the road: user 2026-12-06), 11 mid grey,
# 44 = exactly the ground fill green, 40 road grey, 58 edge orange
VERGE_M = 20.0                   # grass strip each side, at road height, so the ground climbs with the road
# Wider grass where the road climbs above its surroundings: a 20 m strip leaves sky showing beside it
# (user 2026-12-06, left side of the climb to the Turn 5 crest). Only here: 60 m everywhere got the
# autopilot stuck at the end of Turn 6.
# Emptied 2026-12-06: the real cause of the sky gaps was the left strip never being drawn (winding).
VERGE_WIDE = []
VERGE_HI_M = float(os.environ.get("VERGE_HI_M", "20"))   # grass on the near road version (0 = none)
VERGE_CLEAR_M = 9.0                # keep this far from any other part of the track (its half width + buffer)
BOARD_FT = (300, 200, 100)         # brake boards before each corner: 3, 2, 1 stripes
BOARD_OUT_M = 2.5                  # outside the paint, driver's right
BOARD_CULL = 40000                 # ~300 m
EDGE_LINE_M = 0.35
WIDTH_MARGIN_M = 5.0               # off-road starts this far beyond the paint (run-off grass)


def _newell(P):
    nx = ny = nz = 0.0
    for a, b in zip(P, P[1:] + P[:1]):
        nx += (a[1] - b[1]) * (a[2] + b[2]); ny += (a[2] - b[2]) * (a[0] + b[0]); nz += (a[0] - b[0]) * (a[1] + b[1])
    return nx, ny, nz


def outward(V, faces, centre=None):
    """The game draws a face only from the side its corners turn the same way as the road's
    (Newell normal toward the viewer). Turn each face to point away from `centre` (default: the
    middle of V), so solids show their outsides. Found 2026-12-06: the scenery's boxes were inside out."""
    c = centre or [sum(v[i] for v in V) / len(V) for i in range(3)]
    out = []
    for f in faces:
        P = [V[i] for i in f]
        n = _newell(P)
        fc = [sum(p[i] for p in P) / len(P) for i in range(3)]
        out.append(list(f) if sum(n[i] * (fc[i] - c[i]) for i in range(3)) >= 0 else list(f)[::-1])
    return out


def footbridge(span_m):
    """Pedestrian bridge (user 2026-12-06: "make the footbridge look more real"). Origin at road
    height under the middle; X along the span, Z across the deck. Concrete deck on a dark steel
    girder, solid lower parapets with dark rails on posts, two columns and a stair flight at each
    end. Every box's faces point out from that box (keep_winding)."""
    M = U
    L, W = span_m / 2, 1.5
    V, F, C = [], [], []
    def solid(P, mat, skip_bottom=False):
        b = len(V); V.extend(P)
        cen = [sum(p[i] for p in P) / 8 for i in range(3)]
        fs = [(4, 5, 6, 7), (0, 3, 2, 1), (0, 1, 5, 4), (2, 3, 7, 6), (1, 2, 6, 5), (3, 0, 4, 7)]
        if skip_bottom:
            fs = fs[:1] + fs[2:]
        for f in outward(V, [tuple(b + i for i in f) for f in fs], cen):
            F.append(f); C.append(mat)
    def box(x0, x1, y0, y1, z0, z1, mat, skip_bottom=False):
        x0, x1, y0, y1, z0, z1 = (v * M for v in (x0, x1, y0, y1, z0, z1))
        solid([(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1),
               (x0, y1, z0), (x1, y1, z0), (x1, y1, z1), (x0, y1, z1)], mat, skip_bottom)
    box(-L, L, 5.6, 6.0, -W, W, "concrete")                          # deck
    box(-L + 1, L - 1, 4.9, 5.6, -1.0, 1.0, "steel")                 # box girder under it
    for z in (-1, 1):
        zo, zi = z * W, z * (W - 0.15)
        box(-L, L, 6.0, 6.6, min(zo, zi), max(zo, zi), "concrete", True)   # lower parapet
        box(-L, L, 7.05, 7.15, min(zo, zi), max(zo, zi), "steel", True)    # top rail
        for x in (-L + 0.1, -L / 3, L / 3, L - 0.1):                       # rail posts
            box(x - 0.06, x + 0.06, 6.6, 7.05, min(zo, zi), max(zo, zi), "steel", True)
    for sx in (-1, 1):
        xc = sx * (L - 1.5)
        for z in (-0.8, 0.8):                                        # columns
            box(xc - 0.3, xc + 0.3, -1.0, 4.9, z - 0.3, z + 0.3, "concrete", True)
        # stair flight going down outward from the deck end, 1.6 m wide on the right-hand side
        x0, x1 = sx * L, sx * (L + 10.0)
        z0, z1 = W - 1.6, W
        P = [(x0, 5.3, z0), (x1, -1.0, z0), (x1, -1.0, z1), (x0, 5.3, z1),
             (x0, 6.0, z0), (x1, 0.3, z0), (x1, 0.3, z1), (x0, 6.0, z1)]
        solid([tuple(c * M for c in p) for p in P], "concrete", True)
        for z in (z0, z1):                                           # stair handrails
            P = [(x0, 6.9, z - 0.05), (x1, 1.2, z - 0.05), (x1, 1.2, z + 0.05), (x0, 6.9, z + 0.05),
                 (x0, 7.0, z - 0.05), (x1, 1.3, z - 0.05), (x1, 1.3, z + 0.05), (x0, 7.0, z + 0.05)]
            solid([tuple(c * M for c in p) for p in P], "steel", True)
    return {"verts": V, "faces": F, "mats": C}


def models():
    xy, ele, road = BR.build()
    CLU[:] = [(x * U, y * U) for x, y in xy]
    raw_scen = json.load(open(os.path.join(HERE, "thunderhill_scenery.json")))
    WALLPTS[:] = [(v[0] + m["origin"][0], v[2] + m["origin"][2]) for m in raw_scen
                  if "WALL" in m["name"] for v in m["verts"]]
    road = [x for m in road for x in striped(m)]
    for m in raw_scen:
        if m["name"] == "FOOTBRIDGE":
            m.update(footbridge(max(v[0] for v in m["verts"]) * 2 / U), keep_winding=True)
        elif m["name"].endswith("HUT"):            # plain boxes: turn every face outward
            m["faces"] = outward(m["verts"], m["faces"])
    scen = merge_stations(raw_scen)
    out = []
    for m in road + scen:
        verts = [tuple(int(round(c)) for c in v) for v in m["verts"]]
        if max(abs(c) for v in verts for c in v) > 32767:
            raise SystemExit("%s outside s16" % m["name"])
        out.append({"name": m["name"], "verts": verts, "normals": [(0, 16384, 0)],
                    "faces": [(list(f), COLOUR.get(c, 40)) for f, c in
                              zip(m["faces"], m.get("mats") or ["asphalt"] * len(m["faces"]))],
                    "origin": tuple(m["origin"]), "matrix": list(m["matrix"]), "lo": m.get("lo", False),
                    "keep_winding": m.get("keep_winding", False)})
    for nst in (3, 2, 1):
        out.append(board_model(nst))
    if os.environ.get("SWATCH"):                 # test: colour swatches 32..63 (or SWATCH=1 -> 0..31)
        base = 0 if os.environ["SWATCH"] == "1" else 32
        w = int(0.6 * U); h = int(1.5 * U)
        sv, sf = [], []
        for i in range(32):
            x0 = (i - 16) * w
            k = len(sv)
            sv += [(x0, 0, 0), (x0 + w, 0, 0), (x0 + w, h, 0), (x0, h, 0)]
            sf += [([k, k + 1, k + 2, k + 3], base + i), ([k + 3, k + 2, k + 1, k], base + i)]
        out.append({"name": "THSWATCH", "verts": sv, "normals": [(0, 16384, 0)], "faces": sf,
                    "origin": (0, 0, 0), "matrix": [16384, 0, 0, 0, 16384, 0, 0, 0, 16384], "lo": False, "marker": True})
    out = [with_normals(m) for m in out]
    print("  normals: %d over %d faces" % (sum(len(m["normals"]) for m in out), sum(len(m["faces"]) for m in out)))
    hi = sum(len(m["faces"]) for m in out if m["name"].startswith("THROAD") and not m["lo"])
    lo = sum(len(m["faces"]) for m in out if m["lo"])
    sc = sum(len(m["faces"]) for m in out if not m["name"].startswith("THROAD"))
    print("  kerb blocks: %d" % KERB_FACES[0])
    print("  polygons: road near %d, road far %d, scenery %d (game draws at most ~490 a frame)" % (hi, lo, sc))
    return xy, ele, out


def board_model(stripes):
    """White brake board on a post, `stripes` black bars, readable from both sides.
    Faces keep their winding (one face per side), so with_normals must not flip them."""
    W, H, B, P = 0.6 * U, 0.9 * U, 0.8 * U, 0.06 * U      # half width, board height, bottom, post half
    off = 0.03 * U
    V, Fc = [], []
    def quad(pts, col):
        k = len(V); V.extend(pts); Fc.append(([k, k + 1, k + 2, k + 3], col))
    def both(x0, x1, y0, y1, col, z=0.0):
        quad([(x0, y0, -z), (x1, y0, -z), (x1, y1, -z), (x0, y1, -z)], col)     # normal +z
        quad([(x0, y1, z), (x1, y1, z), (x1, y0, z), (x0, y0, z)], col)         # normal -z
    both(-P, P, 0, B, 38)                                                       # post
    both(-W, W, B, B + H, 47)                                                   # board
    gap = H / (2 * stripes + 1)
    for i in range(stripes):
        y0 = B + gap * (2 * i + 1)
        both(-W * 0.8, W * 0.8, y0, y0 + gap, 33, off)                          # bars, in front of both faces
    V = [tuple(int(round(c)) for c in v) for v in V]
    return {"name": "THBRK%d" % stripes, "verts": V, "normals": [(0, 16384, 0)], "faces": Fc,
            "origin": (0, 0, 0), "matrix": [16384, 0, 0, 0, 16384, 0, 0, 0, 16384],
            "lo": False, "marker": True, "keep_winding": True}


def with_normals(m):
    """Give every face its own true normal, as stock's sloped pieces do (RAMP1, BANKED1).
    The face record's id selects the normal: id = nverts + 1 + normal index. One normal with
    ids running 1, 2, 3... (mesh.encode's default) points most faces at junk, which the game
    uses to cull and shade them - the cause of the missing road tiles."""
    V = m["verts"]
    cx, cy, cz = (sum(v[c] for v in V) / len(V) for c in range(3))
    road = m["name"].startswith("THROAD")
    normals, index, recs = [], {}, []
    for idx, col in m["faces"]:
        P = [V[i] for i in idx]
        nx = ny = nz = 0.0
        for a, b in zip(P, P[1:] + P[:1]):                        # Newell's method
            nx += (a[1] - b[1]) * (a[2] + b[2])
            ny += (a[2] - b[2]) * (a[0] + b[0])
            nz += (a[0] - b[0]) * (a[1] + b[1])
        L = math.sqrt(nx * nx + ny * ny + nz * nz) or 1.0
        nx, ny, nz = nx / L, ny / L, nz / L
        fc = [sum(p[c] for p in P) / len(P) for c in range(3)]
        out = ny if road else (nx * (fc[0] - cx) + ny * (fc[1] - cy) + nz * (fc[2] - cz))
        if not m.get("keep_winding") and (out < 0 or (road and ny == 0)):
            nx, ny, nz = -nx, -ny, -nz
        q = (int(round(nx * 16384)), int(round(ny * 16384)), int(round(nz * 16384)))
        if q not in index:
            index[q] = len(normals); normals.append(q)
        recs.append({"id": len(V) + 1 + index[q], "idx": list(idx), "colour": col, "attr": 0xF000 | (col & 0xFF)})
    return dict(m, normals=normals, records=recs)


COCKPIT_NAMES = (  # the cockpit (racedriv rev 5) file names, as in MAME's harddriv.cpp
    "136052-1123.65a",
    "136052-1124.55a",
    "136052-1126.30a",
    "136052-3125.45a",
    "136077-1011.210w",
    "136077-1012.200w",
    "136077-1013.210x",
    "136077-1014.200x",
    "136077-1016.200y",
    "136077-1017.45c",
    "136077-1022.10j",
    "136077-1024.10l",
    "136077-1032.70n",
    "136077-1033.45n",
    "136077-2021.10h",
    "136077-2023.10k",
    "136077-4007.210u",
    "136077-4008.200u",
    "136077-4009.210v",
    "136077-4010.200v",
    "136077-4015.210y",
    "136077-4030.30e",
    "136077-4031.10e",
    "136077-5001.210r",
    "136077-5002.200r",
    "136077-5003.210s",
    "136077-5004.200s",
    "136077-5005.210t",
    "136077-5006.200t",
    "racedriv.200e",
    "racedriv.210e",
)
COMPACT_OBJTAB = 0x4362A          # object-name table in the Compact program (cockpit 0x435BE; Donnie's notes)


ADSP2 = {"10h": "9/10H", "10k": "9/10K", "10j": "10H", "10l": "10K"}   # Donnie, NOTES 2026-10-05


def burn_sheet(cout, changed):
    """BURN.md beside the images: socket, file, chip type, CRC32, byte sum."""
    import zlib
    rows = []
    for n in changed:
        d = open(os.path.join(cout, n), "rb").read()
        sock = n.rsplit(".", 1)[1]
        board = "3D (ADSP II)" if sock in ADSP2 else "DSK"
        where = ADSP2.get(sock, sock.upper())
        rows.append("| %s | **%s** | `%s` | 27C512 | `%08X` | `%02X` |" % (board, where, n, zlib.crc32(d) & 0xFFFFFFFF, sum(d) & 0xFF))
    open(os.path.join(cout, "BURN.md"), "w").write("""# Thunderhill for the Race Drivin' Compact (rev 5): chips to burn

Built from the Compact rev 5 chips by `make_thunderhill.py`. Six chips change; every other chip stays stock.
Made from the ROM set given to the build. Never share these images; rebuild them from each machine's own dumps.

| Board | Socket (as printed on the board) | File | Chip | CRC32 | Byte sum (low byte) |
|---|---|---|---|---|---|
%s

- The 3D board sockets follow Donnie's report for the ADSP II (A047046): MAME's `.10h` file goes in **9/10H**, `.10j` in **10H**, `.10k` in **9/10K**, `.10l` in **10K**. If your board is the older ADSP board, check the printed names first: on that board the MAME names may match the sockets directly.
- Byte sums end in the part number's last two digits, which is what the self-test's ROM check looks for.
- Label each chip with the socket and "TH" plus the build date. Keep the stock chips in labelled anti-static foam.
- After fitting: run the self-test ROM check before playing.
- Pick any track on CHOOSE YOUR TRACK: all three are Thunderhill in this build.
""" % "\n".join(rows))
    print("wrote %s" % os.path.join(cout, "BURN.md"))


def as_cockpit_names(compact_dir, work):
    """Donnie's builder names cockpit chips. Give it the Compact's chips under the cockpit names
    (same sockets, one-to-one) and point its object-name lookup at the Compact's table.
    Returns (alias dir, {cockpit name: compact name})."""
    import world, worldpatch
    world.OBJTAB = worldpatch.OBJTAB = COMPACT_OBJTAB
    by_sock = {n.rsplit(".", 1)[1]: n for n in os.listdir(compact_dir)}
    alias = os.path.join(work, "compact_as_cockpit")
    shutil.rmtree(alias, ignore_errors=True); os.makedirs(alias)
    back = {}
    for cock in COCKPIT_NAMES:
        comp_name = by_sock[cock.rsplit(".", 1)[1]]
        shutil.copy(os.path.join(compact_dir, comp_name), os.path.join(alias, cock))
        back[cock] = comp_name
    print("Compact set: %d chips renamed to cockpit sockets for the builder" % len(back))
    return alias, back


def rewrite_obj_halves(obj, work):
    """Linear object image -> work/patched halves with Atari's byte-sum restored (as virrom does)."""
    import virrom
    for name, suffix, phase, base in virrom.OBJ:
        half = bytearray(obj[base + phase: base + 0x20000: 2])
        pad = len(half) - 1
        while pad > 0 and half[pad] == 0:
            pad -= 1
        old = open(os.path.join(work, "patched", name), "rb").read()
        pad = next(i for i in range(len(old) - 1, 0, -1) if old[i] != 0) if any(old) else pad
        half[pad] = 0
        half[pad] = (suffix - (sum(half) & 0xFF)) & 0xFF
        open(os.path.join(work, "patched", name), "wb").write(bytes(half))
        print("  %-18s low 0x%02X (want 0x%02X)" % (name, sum(half) & 0xFF, suffix))


BOARDS_AT = []
# Turns with no brake boards (official numbers = ours). T4, T5 and T7 have none in real life (user 2026-12-06).
NO_BOARDS = {4, 5, 7}
CORNERS = []                       # (start m, end m, "L"/"R"), my numbering 1.., saved to info.json


def boards(xy, ele, idx):
    """Brake boards at BOARD_FT before each corner's turn-in, driver's right."""
    n = len(xy); base = min(ele); hl, hr, _ = BR.half_widths(xy)
    arc = [0.0]
    for i in range(1, n + 1):
        arc.append(arc[-1] + math.dist(xy[i - 1], xy[i % n]))
    total = arc[-1]
    recs = []
    for c, turn_in in enumerate(BOARDS_AT, 1):
        if c in NO_BOARDS:
            continue
        for ft, nst in zip(BOARD_FT, (3, 2, 1)):
            a = (turn_in - ft * 0.3048) % total
            k = max(i for i in range(n) if arc[i] <= a)
            t = (a - arc[k]) / (arc[k + 1] - arc[k])
            p, q = xy[k], xy[(k + 1) % n]
            x, z = p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t
            tx, tz = q[0] - p[0], q[1] - p[1]; ln = math.hypot(tx, tz) or 1.0
            rx, rz = tz / ln, -tx / ln                                   # right of travel
            d = hr[k] + BOARD_OUT_M
            y = (ele[k] - base) * U - Y0
            hd = math.degrees(math.atan2(tx, tz))
            recs.append(worldgen.placement_record(idx["THBRK%d" % nst], worldgen.heading_matrix(hd),
                                                  round((x + rx * d) * U), round(y), round((z + rz * d) * U), 0, 0x1000))
    print("  brake boards: %d (%s ft before %d corners)" % (len(recs), "/".join(map(str, BOARD_FT)), len(BOARDS_AT) - len(NO_BOARDS)))
    return recs


COW_AT = (1090, "left", 22.0)       # outside of Turn 3 (a right), a ways off the track (user 2026-12-06)
COW_IDX = 68                         # the game's own COW


def cow(xy, ele):
    """The game's cow, standing in the field outside Turn 3, facing the track."""
    m, side_s, off = COW_AT
    n = len(xy); k = int(m / 10) % n; base = min(ele); hl, hr, _ = BR.half_widths(xy)
    side = -1 if side_s == "left" else 1
    p, q = xy[k], xy[(k + 1) % n]
    tx, tz = q[0] - p[0], q[1] - p[1]; ln = math.hypot(tx, tz) or 1.0
    rx, rz = tz / ln, -tx / ln
    half = (hr[k] if side > 0 else hl[k]) - WIDTH_MARGIN_M
    room = verge_width(((p[0] + rx * side * half) * U, (p[1] + rz * side * half) * U), k) / U
    d = min(off, max(4.0, room - 3.0)) if room < off + 3.0 else off
    x, z = (p[0] + rx * side * (half + d)) * U, (p[1] + rz * side * (half + d)) * U
    face = math.degrees(math.atan2(-rx * side, -rz * side))          # looking back at the road
    print("  cow: %.0f m, %s side, %.0f m beyond the paint" % (m, side_s, d))
    return [worldgen.placement_record(COW_IDX, worldgen.heading_matrix(face), round(x),
                                      round((ele[k] - base) * U - Y0), round(z), 0, 0x1000)]


def plants(xy, ele):
    """PLANTS_N weeds and flowers at random spots beside the road, on the grass at road height,
    clear of walls and of other parts of the track."""
    import random
    if not PLANT_IDX:
        return []
    rnd = random.Random(PLANT_SEED)
    n = len(xy); base = min(ele); hl, hr, _ = BR.half_widths(xy)
    recs, tries = [], 0
    while len(recs) < PLANTS_N and tries < PLANTS_N * 50:
        tries += 1
        k = rnd.randrange(n); side = rnd.choice((-1, 1))            # -1 left, +1 right
        p, q = xy[k], xy[(k + 1) % n]
        tx, tz = q[0] - p[0], q[1] - p[1]; ln = math.hypot(tx, tz) or 1.0
        rx, rz = tz / ln, -tx / ln                                   # right of travel
        half = (hr[k] if side > 0 else hl[k]) - WIDTH_MARGIN_M
        off = rnd.uniform(*PLANT_OFF_M)
        ex, ez = (p[0] + rx * side * half) * U, (p[1] + rz * side * half) * U
        if verge_width((ex, ez), k) < (off + 1.0) * U:              # another part of the track is close
            continue
        x, z = (p[0] + rx * side * (half + off)) * U, (p[1] + rz * side * (half + off)) * U
        if any(math.hypot(x - wx, z - wz) < 3.0 * U for wx, wz in WALLPTS):
            continue
        y = (ele[k] - base) * U - Y0
        recs.append(worldgen.placement_record(rnd.choice(PLANT_IDX), worldgen.heading_matrix(rnd.uniform(0, 360)),
                                              round(x), round(y), round(z), 0, 0x1000))
    print("  plants: %d placed beside the road" % len(recs))
    return recs


def markers(S, idx, tail):
    """Edge posts every sample on both sides; curve signs and chevrons at corners."""
    n = len(S)
    hdg = []
    for i in range(n):
        a, b = S[i], S[(i + 1) % n]
        hdg.append(math.atan2(b["x"] - a["x"], b["z"] - a["z"]))
    def wrap(d):
        return (d + math.pi) % (2 * math.pi) - math.pi
    def place(name, i, side, out_m, face_deg=0.0):
        s_, t = S[i], S[(i + 1) % n]
        tx, tz = t["x"] - s_["x"], t["z"] - s_["z"]; m = math.hypot(tx, tz) or 1.0
        lx, lz = -tz / m, tx / m                                    # left of travel
        half = (s_["hl"] if side > 0 else s_["hr"]) - WIDTH_MARGIN_M
        d = (half + out_m) * U * side
        b, f = tail.get(name, (0, 0x1000))
        M = worldgen.heading_matrix(math.degrees(hdg[i]) + face_deg)
        return worldgen.placement_record(idx[name], M, round(s_["x"] + lx * d), round(-s_["elev"]),
                                         round(s_["z"] + lz * d), b, f)
    recs = []
    w = max(1, round(50.0 / SEG_M))                 # heading change over a fixed 100 m, whatever SEG_M is
    turn = [wrap(hdg[(i + w) % n] - hdg[(i - w) % n]) for i in range(n)]
    corners, i = [], 0
    while i < n:
        if abs(math.degrees(turn[i])) > CORNER_DEG:
            j = i
            while j + 1 < n and abs(math.degrees(turn[j + 1])) > CORNER_DEG and (turn[j + 1] > 0) == (turn[i] > 0):
                j += 1
            corners.append((i, j, turn[i] > 0)); i = j + 1
        else:
            i += 1
    CORNERS[:] = [(S[a]["m"], S[b_]["m"], "R" if l else "L") for a, b_, l in corners]
    for a, b_, left in corners:
        # placement frame: x east, z north; heading = atan2(dx, dz) grows clockwise seen from above,
        # so a positive heading change is a RIGHT turn
        right = left
        sign = "RCURV" if right else "LCURV"
        if BOARDS_AT is not None:
            BOARDS_AT.append(S[a]["m"] + 25.0)       # turn-in: about one sample into the bend
        outside = 1 if right else -1
        for k in sorted({a, (a + b_) // 2, b_}):
            recs.append(place("GRDARROW", k, outside, ARROW_OUT_M, 180.0))
    print("  markers: %d signs+chevrons at %d corners (%s)" % (len(recs), len(corners),
          ", ".join("%s %d m" % ("R" if l else "L", S[a]["m"]) for a, _b, l in corners)))
    return recs


def pick(L, R, max_m, max_deg):
    """Station indices to keep: every station where the road has turned max_deg since the last
    kept one, or max_m has passed. Straights get long strips, bends short ones."""
    k = len(L)
    C = [tuple((L[a][c] + R[a][c]) / 2 for c in range(3)) for a in range(k)]
    def hd(a):
        return math.atan2(C[a + 1][0] - C[a][0], C[a + 1][2] - C[a][2])
    keep = [0]
    for a in range(1, k - 1):
        dturn = abs((hd(a) - hd(keep[-1]) + math.pi) % (2 * math.pi) - math.pi)
        if math.degrees(dturn) > max_deg or math.dist(C[keep[-1]], C[a + 1]) > max_m * U:
            keep.append(a)
    keep.append(k - 1)
    return keep


# Banked corners, from the user's track walk (official turn, lap m start-end, degrees, direction).
# The inside of the turn is lower. Eased in and out over BANK_EASE_M.
# Negative degrees = off-camber (the outside of the turn lower).
BANKS = [("T1", 250, 350, 3.0, "L"),          # "slightly banked" (user 2026-12-06): 3 deg is a first guess
         ("T3", 1000, 1175, -2.0, "R"),       # "slightly off-camber", over the crest and downhill (user 2026-12-06)
         ("T4", 1225, 1325, 3.0, "L"),        # "slightly banked", in the dip before the climb (user 2026-12-06)
         # off-camber on the LEFT half only (driver's left of the centre line), on the drop (user 2026-12-06).
         # The physics tilts the whole width by the average of the two halves (it has one plane per stretch).
         ("T5", 1470, 1560, -3.0, "R", "left"),
         ("T6", 1675, 1825, 6.0, "L"),        # "pretty banked" (user 2026-12-06): twice the "slightly" corners
         ("T9", 2575, 2675, 6.0, "L"),        # "banked quite a bit", with a dip at the apex (build_road ELEV_TWEAKS)
         ("T10", 3100, 3175, 5.0, "L"),       # "slightly banked with quite a bit of camber", carries a lot of speed
         ("T11", 3250, 3338, 4.0, "L", "both", 25.0),   # short easing: T12 (a right) starts at 3362. "banked and uphill", blind crest at the apex (build_road ELEV_TWEAKS)
         # "slightly banked at the apex": a bit of understeer on turn-in, "a ton of grip at the apex".
         # Flat entry, bank only around the apex, its own short easing (75 m would reach into T12).
         ("T13", 3465, 3485, 4.0, "L", "both", 37.5)]
BANK_EASE_M = float(os.environ.get("BANK_EASE_M", "75.0"))   # was 25: a whole bank in one step
# One-sided bumps: the physics has one plane per 25 m stretch, so a bump on one side is a short,
# un-eased tilt of the stretch it falls in (that side kicked up). (name, lap m, side, degrees)
PLANT_SLOTS = (36, 45, 102, 103, 104, 105, 106)   # WEED FLOWER WEED1 WEED2 FLOWER1 FLOWER2 FLOWER3
# Our own plants instead, at road height (user 2026-12-06: "plants here and there randomly", not in the
# air). They reuse the WEED and FLOWER models through copies of their catalogue entries in spare slots.
PLANT_COPY = (36, 45)              # WEED, FLOWER
PLANTS_N = int(os.environ.get("PLANTS_N", "50"))
PLANT_OFF_M = (1.5, 12.0)          # beyond the paint
PLANT_SEED = 7
REUSE = []                         # catalogue slots we may use (set by free_spans_all)
PLANT_IDX = []                     # the spare slots given to the plant copies
BUMPS = [("T5 bump", 1494, "right", 1.0)]   # was 2.5: too violent with the rest of T3-T5     # ~2 car lengths before stop 5; upsets the car a bit at 50 mph (user 2026-12-06)
BANK_SCALE = float(os.environ.get("BANK_SCALE", "1"))   # test builds only: exaggerate every bank


def bank_parts(m):
    """(left half, right half) tilt in degrees at lap distance m. + = slopes down to the right."""
    bl = br = 0.0                       # where easings overlap, the stronger tilt wins (no steps)
    for e in BANKS:
        _n, a, b, deg, lr = e[:5]; half = e[5] if len(e) > 5 else "both"
        ease = e[6] if len(e) > 6 else BANK_EASE_M
        if a - ease <= m <= b + ease:
            k = min(1.0, (m - (a - ease)) / ease, ((b + ease) - m) / ease)
            v = deg * BANK_SCALE * max(0.0, k) * (-1 if lr == "L" else 1)
            if half in ("both", "left") and abs(v) > abs(bl):
                bl = v
            if half in ("both", "right") and abs(v) > abs(br):
                br = v
    return bl, br


def bank_at(m):
    """The physics tilt (one plane per stretch): the average of the two halves."""
    bl, br = bank_parts(m)
    return (bl + br) / 2


CLU = []                           # centreline in game units (x, z), set by models()
WALLPTS = []                       # pit and corner-station wall points (x, z), game units: the grass stops at the wall


def verge_width(p, own, cap=None):
    """Grass width allowed at edge point p (world x, z) of lap station `own`: stop short of any
    other part of the track (more than 150 m away along the lap)."""
    n = len(CLU)
    best = 1e18
    for i in range(0, n):
        if min((i - own) % n, (own - i) % n) * 10 < 150:
            continue
        d = (CLU[i][0] - p[0]) ** 2 + (CLU[i][1] - p[1]) ** 2
        if d < best:
            best = d
    room = math.sqrt(best) / U - VERGE_CLEAR_M
    return max(0.0, min(VERGE_M if cap is None else cap, room)) * U


def add_verges(m, L, R, verts, faces, mats, li, ri, width_m=None):
    """Grass strips outside edge rows L / R (vertex indices li / ri into verts)."""
    o = m["origin"]
    k = len(L)
    for side, E, O, idx in ((1, L, R, li), (-1, R, L, ri)):
        outer = []
        for a in range(k):
            dx, dz = E[a][0] - O[a][0], E[a][2] - O[a][2]
            ln = math.hypot(dx, dz) or 1.0
            wx, wz = E[a][0] + o[0], E[a][2] + o[2]
            own = min(range(len(CLU)), key=lambda i: (CLU[i][0] - wx) ** 2 + (CLU[i][1] - wz) ** 2)
            cap = VERGE_M if width_m is None else width_m
            for a0, a1, wside, wm in VERGE_WIDE:
                if a0 <= own * 10 <= a1 and wside == ("left" if side == 1 else "right"):
                    cap = max(cap, wm)
            w = min(verge_width((wx, wz), own, cap), cap * U)
            for px, pz in WALLPTS:                       # stop short of the pit wall on this side
                ax, az = px - wx, pz - wz
                if ax * dx + az * dz > 0:
                    w = min(w, max(0.0, math.hypot(ax, az) - 0.3 * U))
            outer.append(len(verts))
            verts.append((E[a][0] + dx / ln * w, E[a][1], E[a][2] + dz / ln * w))
        for a in range(k - 1):
            # same turning order as the road (the game skips faces wound the other way): the
            # left strip, mirrored, needs its corners in reverse. Before 2026-12-06 it was never drawn.
            if side == 1 and not os.environ.get("OLD_LEFT"):
                faces.append((idx[a], outer[a], outer[a + 1], idx[a + 1]))
            else:
                faces.append((idx[a], idx[a + 1], outer[a + 1], outer[a]))
            mats.append(os.environ.get("VERGE_TEST_HI" if width_m is not None else "VERGE_TEST_LO", "grass"))  # test-only colours


# Apex kerbs, red and white blocks just outside the paint (user 2026-12-06: "start with some curbing
# along the apex"). (name, from m, to m, side). Apexes from the sharpest heading change: T3 is one long
# steady arc (1020-1160 m), middle 1100; T4 sharpest at 1270. Near road version only (polygon budget).
KERBS = [("T1 apex", 270, 320, "left"),       # user: "if we can afford it"; sharpest 270-290
         ("T3 apex", 1070, 1130, "right"), ("T4 apex", 1245, 1295, "left"),
         # user 2026-12-06: "Turn 6, Turn 7, Turn 8 (on both apex and the exit), Turn 9, Turn 10"
         ("T6 apex", 1730, 1790, "left"),      # steady arc 1700-1820
         ("T7 apex", 1995, 2045, "left"),      # long gentle left
         ("T8 apex", 2250, 2290, "left"),      # sharpest 2260-2280
         ("T8 exit", 2300, 2400, "right"),     # outside track-out; user: longer, further up the hill (was 2295-2345)
         ("T9 apex", 2610, 2660, "left"),      # sharpest 2620-2640, the dip
         ("T10 apex", 3120, 3170, "left"),     # sharpest 3140
         # user 2026-12-06: "the last set of turns (11-14)"
         ("T11 apex", 3280, 3320, "left"),     # sharp, 3300, the blind crest
         ("T12 apex", 3375, 3410, "right"),    # sharpest 3390
         ("T13 apex", 3455, 3500, "left"),     # the banked apex 3465-3485
         # T14 exit, outside: hanging a wheel over the real one hooks the car into the pit wall,
         # "the most dangerous part of the entire track" (user 2026-12-06). A kerb all along the left
         # from T13 (506 blocks) made the road vanish in T3-T4: those pieces are near the front straight,
         # and the game's polygon limit was exceeded. User: give that up, keep the exit kerb.
         ("T14 exit", 4160, 4220, "left"),
         ("T14 apex 1", 3980, 4030, "right"),  # double apex: sharpest 4000
         ("T14 apex 2", 4125, 4160, "right")]  # and 4140
KERB_W_M, KERB_BLOCK_M, KERB_UP_M = 1.0, 2.0, 0.04
KERB_COL = os.environ.get("KERB_RED", "kerb_red")
KERB_FACES = [0]
if os.environ.get("NO_KERBS"):
    KERBS = []


def add_kerbs(m, L, R, verts, faces, mats):
    """Red/white kerb blocks on the edge rows L / R of a road piece, where the piece's stations fall
    inside a KERBS range. Blocks are resampled every KERB_BLOCK_M along the edge."""
    o = m["origin"]
    own = [min(range(len(CLU)), key=lambda i: (CLU[i][0] - (p[0] + q[0]) / 2 - o[0]) ** 2
                                       + (CLU[i][1] - (p[2] + q[2]) / 2 - o[2]) ** 2) * 10.0
           for p, q in zip(L, R)]
    n = 0
    for e in KERBS:
        _nm, a0, a1, side = e[:4]
        blk = e[4] if len(e) > 4 else KERB_BLOCK_M
        E, O = (L, R) if side == "left" else (R, L)
        idx = [a for a in range(len(E)) if a0 - 12 <= own[a] <= a1 + 12]
        if len(idx) < 2:
            continue
        # edge polyline over the stations in range, then points every block length
        pts = []
        for a in range(idx[0], idx[-1]):
            p, q = E[a], E[a + 1]
            seg = math.dist((p[0], p[2]), (q[0], q[2])); steps = max(1, int(round(seg / (blk * U))))
            for t in range(steps):
                f = t / steps
                mpos = own[a] + (own[a + 1] - own[a]) * f
                if a0 <= mpos <= a1:
                    dx, dz = (E[a][0] - O[a][0]) * (1 - f) + (E[a + 1][0] - O[a + 1][0]) * f, \
                             (E[a][2] - O[a][2]) * (1 - f) + (E[a + 1][2] - O[a + 1][2]) * f
                    ln = math.hypot(dx, dz) or 1.0
                    pts.append(((p[0] + (q[0] - p[0]) * f, p[1] + (q[1] - p[1]) * f + KERB_UP_M * U,
                                 p[2] + (q[2] - p[2]) * f), (dx / ln, dz / ln)))
        # Neighbouring blocks share their corner points: 2 points per block, not 4. Unshared, the
        # kerbs pushed some road pieces from <=78 to ~200 points and those pieces vanished (user
        # 2026-12-06: road lost in T3-T4 and T12-T13 only after the kerbs went in).
        b0 = len(verts)
        for (px, py, pz), (ux, uz) in pts:
            verts.append((px, py, pz))
            verts.append((px + ux * KERB_W_M * U, py, pz + uz * KERB_W_M * U))
        for j in range(len(pts) - 1):
            b = b0 + 2 * j
            # same corner order as the grass strips: right side (b, b+2, b+3, b+1), left reversed
            f = (b, b + 2, b + 3, b + 1) if side == "right" else (b, b + 1, b + 3, b + 2)
            faces.append(f); mats.append(KERB_COL if j % 2 == 0 else "kerb_white"); n += 1
    return n


def striped(m):
    """Road piece -> (hi, lo). hi: grey surface (40) between two orange edge lines (58), as stock
    ROAD1/2, on adaptive stations. lo: surface only, coarse - what the game draws beyond LOD_M.
    build_road gives the left edge stations then the right edge stations."""
    V = m["verts"]; k = len(V) // 2
    L0, R0 = V[:k], V[k:]
    if any(e[3] for e in BANKS):          # tilt across: inside of a banked turn lower
        o = m["origin"]; L1, R1 = [], []
        for p, q in zip(L0, R0):
            cx, cz = (p[0] + q[0]) / 2 + o[0], (p[2] + q[2]) / 2 + o[2]
            own = min(range(len(CLU)), key=lambda i: (CLU[i][0] - cx) ** 2 + (CLU[i][1] - cz) ** 2)
            bl, br = bank_parts(own * 10.0)
            half = math.dist((p[0], p[2]), (q[0], q[2])) / 2
            # + tilt slopes down to the right: the left edge rises, the right edge drops
            L1.append((p[0], p[1] + half * math.tan(math.radians(bl)), p[2]))
            R1.append((q[0], q[1] - half * math.tan(math.radians(br)), q[2]))
        L0, R0 = L1, R1
    def inset(p, q):
        w = math.dist(p, q) / U
        t = min(0.45, EDGE_LINE_M / w) if w else 0
        return tuple(p[c] + (q[c] - p[c]) * t for c in range(3))
    keep = pick(L0, R0, HI_MAX_M, HI_MAX_DEG)
    L, R = [L0[a] for a in keep], [R0[a] for a in keep]; k = len(keep)
    Li = [inset(L[a], R[a]) for a in range(k)]
    Ri = [inset(R[a], L[a]) for a in range(k)]
    verts = L + Li + Ri + R
    faces, mats = [], []
    for col, (b0, b1) in (("asphalt", (k, 2 * k)), ("line", (0, k)), ("line", (2 * k, 3 * k))):
        for a in range(k - 1):
            faces.append((b0 + a, b0 + a + 1, b1 + a + 1, b1 + a)); mats.append(col)
    if VERGE_HI_M > 0:
        add_verges(m, L, R, verts, faces, mats, list(range(k)), list(range(3 * k, 4 * k)), VERGE_HI_M)
    KERB_FACES[0] += add_kerbs(m, L, R, verts, faces, mats)
    hi = dict(m, verts=verts, faces=faces, mats=mats)
    keep = pick(L0, R0, LO_MAX_M, LO_MAX_DEG)
    L, R = [L0[a] for a in keep], [R0[a] for a in keep]; k = len(keep)
    verts = L + R
    faces = [(a, a + 1, k + a + 1, k + a) for a in range(k - 1)]; mats = ["asphalt"] * (k - 1)
    add_verges(m, L, R, verts, faces, mats, list(range(k)), list(range(k, 2 * k)))
    lo = dict(m, name=m["name"] + "LO", verts=verts, lo=True, faces=faces, mats=mats)
    return hi, lo


def merge_stations(scen):
    """ST<n>HUT + ST<n>WALLxx -> one model ST<n> (fewer catalogue slots, fewer placements)."""
    out, groups = [], {}
    for m in scen:
        nm = m["name"]
        if nm.startswith("ST") and (nm.endswith("HUT") or "WALL" in nm):
            key = nm[:nm.index("HUT")] if nm.endswith("HUT") else nm[:nm.index("WALL")]
            groups.setdefault(key, []).append(m)
        else:
            out.append(m)
    pit = [m for m in out if m["name"].startswith("PITWALL")]
    if len(pit) > 1:                   # one model, origin at its middle (386 m fits in s16 from there)
        out = [m for m in out if not m["name"].startswith("PITWALL")]
        wv = [tuple(v[c] + m["origin"][c] for c in range(3)) for m in pit for v in m["verts"]]
        mid = [round((min(v[c] for v in wv) + max(v[c] for v in wv)) / 2) for c in range(3)]
        groups["PITWALL"] = [dict(pit[0], origin=mid, verts=[], faces=[], mats=[])] + pit
    for key, ms in groups.items():
        o = ms[0]["origin"]
        verts, faces, mats = [], [], []
        for m in ms:
            assert m["matrix"] == [16384, 0, 0, 0, 16384, 0, 0, 0, 16384]
            d = [m["origin"][c] - o[c] for c in range(3)]
            base = len(verts)
            verts += [tuple(v[c] + d[c] for c in range(3)) for v in m["verts"]]
            faces += [[i + base for i in f] for f in m["faces"]]
            mats += m.get("mats") or ["concrete"] * len(m["faces"])
        out.append({"name": key, "origin": o, "verts": verts, "faces": faces, "mats": mats,
                    "matrix": [16384, 0, 0, 0, 16384, 0, 0, 0, 16384]})
    return out


def samples_along(xy, ele):
    """Points every SEG_M along the closed 10 m centreline (placement frame, segment elev sign)."""
    n = len(xy)
    base = min(ele)
    y0 = (ele[0] - base) * U                       # start line height -> 0
    arc = [0.0]
    for i in range(1, n + 1):
        arc.append(arc[-1] + math.dist(xy[i - 1], xy[i % n]))
    total = arc[-1]
    hl, hr, _ = BR.half_widths(xy)
    out, k = [], 0
    for j in range(int(total // SEG_M)):
        a = j * SEG_M
        while arc[k + 1] < a:
            k += 1
        t = (a - arc[k]) / (arc[k + 1] - arc[k])
        p, q = xy[k], xy[(k + 1) % n]
        e = ele[k] + (ele[(k + 1) % n] - ele[k]) * t
        out.append({"x": (p[0] + (q[0] - p[0]) * t) * U, "z": (p[1] + (q[1] - p[1]) * t) * U,
                    "elev": -((e - base) * U - y0), "slope": None, "lo": -worldgen.WINDOW, "hi": worldgen.WINDOW,
                    "piece": 0, "arc": a * U, "m": a,
                    "hl": hl[k] + WIDTH_MARGIN_M, "hr": hr[k] + WIDTH_MARGIN_M})
    return out, total


KEEP_OBJ = ("COW", "STRTPOST", "CHKPT", "FINISH", "DGREEN", "LGREEN", "LBROWN", "BROWN", "BPAVE",
            "LCURV", "RCURV", "GRDARROW")          # stock curve signs and chevrons, placed by us
HI_MAX_M, HI_MAX_DEG = float(os.environ.get("HI_MAX_M", "40")), float(os.environ.get("HI_MAX_DEG", "6"))     # near road: a strip at most 40 m long or 6 degrees of bend
LO_MAX_M, LO_MAX_DEG = 90.0, 20.0    # far road
SCEN_CULL = 50000                    # walls, huts, bridge: not drawn beyond ~380 m
ROAD_CULL = int(os.environ.get("ROAD_CULL", "130000"))   # road pieces not drawn beyond ~1 km
LOD_UNITS = int(os.environ.get("LOD_UNITS", "26000"))                    # beyond ~200 m the game draws the far version
CORNER_DEG = 25.0             # heading change over 100 m that counts as a corner
SIGN_OUT_M, ARROW_OUT_M = 4.0, 3.0


def free_spans_all(w):
    """Like virrom.free_spans, but frees every stock WORLD's scenery (this build runs one world
    of ours in every slot). Kept: vehicles, objects named in KEEP_OBJ, anything not placed in
    any stock world (cars, attract-mode and HUD objects), and any model a kept object shares."""
    import virrom, mesh
    spans_b, used, mo, veh = _STOCK_FREE(w)
    placed = used[0] | used[1] | used[2]
    keep_i = {i for i in placed if veh(w.name(i)) or w.name(i) in KEEP_OBJ}
    keep_i |= {i for i in range(390) if i not in placed}
    freeable = sorted(mo(placed - keep_i) - mo(keep_i))
    sz = lambda a: len(mesh.encode(mesh.read(w.obj, a), a))
    spans = []
    for a in freeable:
        n = sz(a)
        if spans and spans[-1][0] + spans[-1][1] == a:
            spans[-1][1] += n
        else:
            spans.append([a, n])
    print("  freed %d stock world models, %.1f KB" % (len(freeable), sum(n for _a, n in spans) / 1024))
    # Catalogue slots: virrom takes every index NOT placed in a stock world, but those
    # include objects the program draws itself (GRHORIZ ground, GRASS, EXPLO, FIRE*,
    # CHKPT, LITERED/LITEGRN, SWHL ...). Reuse only freed world-scenery indices: hand
    # virrom a "used" set that is everything else.
    reuse = placed - keep_i
    REUSE[:] = sorted(reuse)
    print("  %d catalogue slots of stock world scenery available" % len(reuse))
    return spans, {0: set(range(390)) - reuse, 1: set(), 2: set()}, mo, veh


def object_rom(work, ms):
    """virrom.main() with our models; writes work/patched/* and work/vir_layout.json."""
    import virrom
    global _STOCK_FREE
    if virrom.free_spans is not free_spans_all:
        _STOCK_FREE = virrom.free_spans
    virrom.free_spans = free_spans_all
    cwd = os.getcwd(); os.chdir(work)
    try:
        virrom.vir_models = lambda: ms
        virrom.main()
        return json.load(open("vir_layout.json"))
    finally:
        os.chdir(cwd)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("romset"); ap.add_argument("-o", "--out", default=os.path.join(HERE, "th_build"))
    a = ap.parse_args()
    romset = os.path.abspath(a.romset)
    compact = os.path.exists(os.path.join(romset, "136078-5002.200r"))
    stock_dir = romset
    if compact:                                    # step 3: the Compact (racedrivc) set
        romset, back = as_cockpit_names(romset, os.path.abspath(a.out))
    work = os.path.abspath(a.out); os.makedirs(work, exist_ok=True)

    # the helper images Donnie's tools read from the working directory
    import apply_patch as AP
    rs = AP.RomSet(romset)
    for fn, pairs in (("rd_dskrom.bin", AP.DSK), ("rd_maincpu.bin", AP.MAIN), ("rd_objrom.bin", AP.OBJ)):
        open(os.path.join(work, fn), "wb").write(rs.interleave(pairs))

    xy, ele, ms = models()
    global Y0
    Y0 = (ele[0] - min(ele)) * U
    print("models: %d road + scenery" % len(ms))
    layout = object_rom(work, ms)
    missing = [m["name"] for m in ms if m["name"] not in layout]
    if missing:
        print("  NOT PLACED (no room): %s" % ", ".join(missing))

    os.chdir(work)                                 # world.py reads rd_*.bin from the cwd
    import world as W
    w = W.World(); w.obj = open(os.path.join(work, "rd_objrom.bin"), "rb").read()
    obj = bytearray(w.obj)
    for name, _suf, phase, b in __import__("virrom").OBJ:      # patched halves -> linear image
        half = open(os.path.join(work, "patched", name), "rb").read()
        obj[b + phase:b + 0x20000:2] = half
    w.obj = bytes(obj)
    if hasattr(w, "_st"):
        del w._st
    # each road piece: switch to its far version beyond LOD_UNITS (catalogue: radius, lod, cull, hi, lo)
    nlod = 0
    for nm, ent in layout.items():
        if nm.startswith("THROAD") and not nm.endswith("LO") and nm + "LO" in layout:
            struct.pack_into(">II", obj, ent["index"] * 18 + 2, LOD_UNITS, ROAD_CULL)
            struct.pack_into(">I", obj, ent["index"] * 18 + 14, layout[nm + "LO"]["addr"])
            nlod += 1
    print("  %d road pieces given a far version" % nlod)
    for nm, ent in layout.items():                 # scenery stops drawing beyond SCEN_CULL
        if not nm.startswith("THROAD"):
            cull = BOARD_CULL if nm.startswith("THBRK") else SCEN_CULL
            struct.pack_into(">II", obj, ent["index"] * 18 + 2, cull, cull)
    # The game scatters roadside plants itself (program 0x0226BA, menu WEED WEED1 WEED2 FLOWER FLOWER1-3)
    # at height 0, the start line's height: on our hills they float overhead (user, Turn 2, 2026-12-06).
    # The program chips stay stock, so hide them: cull distance 1 = never drawn.
    spare = [i for i in REUSE if i not in {v["index"] for v in layout.values()}]
    PLANT_IDX[:] = spare[:len(PLANT_COPY)]
    for src, dst in zip(PLANT_COPY, PLANT_IDX):
        obj[dst * 18:dst * 18 + 18] = obj[src * 18:src * 18 + 18]
    print("  plant copies: %s -> slots %s" % (PLANT_COPY, PLANT_IDX))
    for wi in PLANT_SLOTS:
        struct.pack_into(">I", obj, wi * 18 + 6, 1)
    print("  roadside plants hidden (slots %s)" % ", ".join(map(str, PLANT_SLOTS)))
    rewrite_obj_halves(obj, work)
    w.obj = bytes(obj)
    if hasattr(w, "_st"):
        del w._st
    cat = {i: w.catalogue(i) for i in range(390)}

    buf = dsk.load(romset)
    D = dsk.Dsk(buf)
    import collections
    cnt = collections.defaultdict(collections.Counter)
    for ti in (0, 2, 1):
        for p in D.worlds[D.tracks[ti]["descriptor"]]["placements"]:
            cnt[w.name(p["obj"])][(p["bias"], p["flags"])] += 1
    tail = {nm: c.most_common(1)[0][0] for nm, c in cnt.items()}
    road_tail, scen_tail = tail.get("ROAD2", (0, 0x1000)), tail.get("BARN", (0, 0x1000))
    print("  placement tails: road %s, scenery %s" % (road_tail, scen_tail))

    recs = []
    for m in ms:
        if m["name"] not in layout or m.get("lo") or m.get("marker"):
            continue
        b, f = road_tail if m["name"].startswith("THROAD") else scen_tail
        o = m["origin"]
        recs.append(worldgen.placement_record(layout[m["name"]]["index"], m["matrix"],
                                              round(o[0]), round(o[1] - Y0), round(o[2]), b, f))
    S, total = samples_along(xy, ele)
    idx = {}
    idx.update({nm: [k for k in range(390) if w.name(k) == nm][0] for nm in ("LCURV", "RCURV", "GRDARROW")})
    recs += markers(S, idx, tail)
    idx.update({nm: layout[nm]["index"] for nm in ("THBRK3", "THBRK2", "THBRK1")})
    recs += boards(xy, ele, idx)
    recs += plants(xy, ele)
    recs += cow(xy, ele)
    if "THSWATCH" in layout:                       # 25 m ahead of the start line, facing the car
        s3 = S[1]
        hd = math.degrees(math.atan2(S[2]["x"] - S[1]["x"], S[2]["z"] - S[1]["z"]))
        recs.append(worldgen.placement_record(layout["THSWATCH"]["index"], worldgen.heading_matrix(hd),
                                              round(s3["x"]), round(-s3["elev"]), round(s3["z"]), 0, 0x1000))
    cells = worldgen.cells_for(recs, cat)

    segs = worldgen.segment_records(S, closed=True)
    nb = 0
    for sg, smp in zip(segs, S):                   # roll each banked stretch about its forward axis
        b = bank_at(smp["m"])
        for _n, bm, side, deg in BUMPS:            # + tilt = right side lower, so a right bump is -
            if abs(smp["m"] - bm) <= SEG_M / 2:
                deg *= float(os.environ.get("BUMP_SCALE", "1"))
                b += -deg if side == "right" else deg
        if b:
            M = sg["m"]; c, sn = math.cos(math.radians(b)), math.sin(math.radians(b))
            col1, col2 = (M[1], M[4], M[7]), (M[2], M[5], M[8])
            n1 = [round(u * c + v * sn) for u, v in zip(col1, col2)]   # right-side axis tips down for b > 0
            n2 = [round(v * c - u * sn) for u, v in zip(col1, col2)]
            M[1], M[4], M[7] = n1; M[2], M[5], M[8] = n2
            nb += 1
    print("  banked segments: %d (%s)" % (nb, ", ".join("%s %g deg%s" % (e[0], e[3], " (%s half)" % e[5] if len(e) > 5 and e[5] != "both" else "") for e in BANKS)))
    for r, s in zip(segs, S):
        r["edgeL"], r["edgeR"] = int(round(s["hl"] * U)), -int(round(s["hr"] * U))
    n = len(S)
    print("segments: %d every %.0f m over %.0f m" % (n, SEG_M, total))

    # route: start at the timing line (sample 0), paying gates, finish at the line
    BIAS = worldgen.BIAS
    post = 0
    nodes = []

    def node(seg, mk, name):
        nodes.append({"value": seg + BIAS - 1, "value2": seg + BIAS - 1, "w4": 0,
                      "flags": (mk << 12) | name, "wE": 0, "w16": 0,
                      "prev": "self" if not nodes else len(nodes) - 1})
    node((post + 1) % n + 1, 1, 0); node((post + 2) % n + 1, 8, 0)
    gate_idx = [min(range(n), key=lambda i: abs(S[i]["m"] - g)) for g in GATES]
    for gi in gate_idx:
        node(gi + 1, 4, 1); node(gi + 2, 8, 1)
    node(post + 1, 2, 1)

    def heading(i):
        s, t = S[i], S[(i + 1) % n]
        return int(round(math.degrees(math.atan2(t["x"] - s["x"], t["z"] - s["z"])) % 360 / 360 * 65536)) & 0xFFFF
    ents = [{"name_at": 0x0113C, "type": 1, "x": int(S[post]["x"]), "y": int(-S[post]["elev"]),
             "z": int(S[post]["z"]), "w18": 0, "heading": heading(post)}]
    shown = [min(range(n), key=lambda i: abs(S[i]["m"] - g)) for g in GATES_SHOWN]
    for gi in shown:
        ents.append({"name_at": 0x01146, "type": 2, "x": int(S[gi]["x"]), "y": int(-S[gi]["elev"]),
                     "z": int(S[gi]["z"]), "w18": 0, "heading": heading(gi)})
    ents.append({"name_at": 0x01152, "type": 0, "x": 0, "y": 0, "z": 0, "w18": 0, "heading": 0})

    doc = document.decompile(buf)
    doc["worlds"]["A"] = {"desc_words": [28, 112, 112], "cells": cells,
                          "placements": [{k: (v.hex() if isinstance(v, bytes) else v) for k, v in p.items()} for p in recs]}
    doc["segments"]["A"] = {"bias": BIAS, "start": post + 1, "header_raw": bytes(52).hex(), "segs": segs}
    doc["routes"]["R0"] = {"nodes": nodes}
    for t in doc["tracks"]:
        t["world"] = "A"; t["segments"] = "A"; t["routes"] = ["R0", "R0"]; t["names"] = doc["tracks"][0]["names"]
        aw = [list(r) for r in doc["tracks"][0]["awards"]]
        aw[0] = [GATE_AWARD_S * 10] * 4          # row 0 = marker-4 gates; x25 clock units, 250 = 1 s
        t["awards"] = aw
        t["entities"] = [ents, ents]; t["entities_at"] = [None, None]
    for kind, keep in (("worlds", "A"), ("segments", "A"), ("routes", "R0")):
        for k in [k for k in doc[kind] if k != keep]:
            del doc[kind][k]
    for k in [k for k in doc["names"] if k != doc["tracks"][0]["names"]]:
        del doc["names"][k]
    img, L = comp.compile_doc(doc, fixed=False)
    drones.install(bytearray(0x200000), img, [], [])          # no traffic; main ROM untouched
    # Lap record: track 0's champion block (+0x90 -> 80 bytes). +0x1A and +0x32 = lap times
    # (250 units/s), +0x48 = the margin added for "BEAT x TO CHALLENGE" (stock 93.0 + 5.0 = 1:38:00).
    ch = dsk.track_record(img, 0)["ptrs"][0x90]
    t = int(round(BEST_LAP_S * 250))
    for o in (0x1A, 0x32):
        struct.pack_into(">H", img, ch + o, t)
    struct.pack_into(">H", img, ch + 0x48, 0)
    print("lap record: %d:%05.2f (track 0 champion block at 0x%05X)" % (BEST_LAP_S // 60, BEST_LAP_S % 60, ch))
    top = max(b for _a, b in L.used)
    print("%d placements, %d segments, %d route nodes; DSK top 0x%05X, %d bytes free"
          % (len(recs), n, len(nodes), top, comp.LIMIT - top))

    out = build.stage(romset, img, work)
    for name in os.listdir(os.path.join(work, "patched")):
        if not name.startswith("136077-40"):                   # object ROM halves from virrom
            shutil.copy(os.path.join(work, "patched", name), out)
    # read back
    chk = dsk.load(out)
    S2 = dsk.segments(chk, dsk.track_record(chk, 0)["segments"])
    st = S2["segs"][S2["header"]["start"] - 1]
    print("read back: %d segments, start segment at x=%d z=%d elev=%d (placement frame x=%d z=%d)"
          % (S2["header"]["count"], st["x"], st["z"], st["elev"], st["z"], st["x"]))
    json.dump({"start": [int(S[post]["x"]), int(-S[post]["elev"]), int(S[post]["z"])],
               "gates_m": [S[g]["m"] for g in gate_idx], "shown_gates_m": list(GATES_SHOWN),
               "corners": CORNERS, "turn_in_m": BOARDS_AT, "boards_ft": BOARD_FT, "no_boards": sorted(NO_BOARDS),
               "centre_10m": [[round(x), round(z)] for x, z in CLU]}, open(os.path.join(work, "info.json"), "w"))
    if compact:                                    # back to the Compact's own part numbers
        cout = os.path.join(work, "racedrivc")
        shutil.rmtree(cout, ignore_errors=True); os.makedirs(cout)
        for cock, comp_name in back.items():
            shutil.copy(os.path.join(out, cock), os.path.join(cout, comp_name))
        shutil.rmtree(out)
        changed = [c for k, c in sorted(back.items(), key=lambda kv: kv[1])
                   if open(os.path.join(cout, c), "rb").read() != open(os.path.join(stock_dir, c), "rb").read()]
        print("Compact chips changed from stock: %s" % ", ".join(changed))
        burn_sheet(cout, changed)
        out = cout
    print("staged %s" % out)


if __name__ == "__main__":
    main()
