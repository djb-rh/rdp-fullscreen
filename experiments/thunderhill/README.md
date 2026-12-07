# Thunderhill Raceway, East Course with the bypass

A second real track built on the VIR method, by Jaime Florence: Thunderhill
Raceway Park, Willows CA, East Course with the Hill Bypass, 4,596 m (2.856 mi).
It drives in MAME on the Compact (`racedrivc` rev 5) and the cockpit (`racedriv`).
Unlike VIR, it has its own drivable road table, so the car spawns on the start line
and drives on what it sees.

The full project lives at <https://github.com/JaimeFlorence/RaceDrivin>. That repo
holds the AiM GPS logs the racing line came from, the pipeline that turns them into
`data/`, and the corner-by-corner notes from tuning it. This folder holds what's
needed to build and drive the track.

## Build

    python3 -m venv venv && venv/bin/pip install -r requirements.txt
    venv/bin/python make_thunderhill.py /path/to/racedrivc -o thc_build    # loose rev 5 Compact set
    venv/bin/python make_thunderhill.py /path/to/racedriv  -o th_build     # or the cockpit set
    ./play_thunderhill_compact.sh       # MAME_DIR = folder holding the MAME binary (`hd`)

The build spots which set it was given. It writes a complete loose MAME set, a
`BURN.md` (socket, file, CRC, byte sum per changed chip) and `info.json` for
`where.py`.

On the Compact, six 27C512s change: 3D board 10H/10K/10J/10L, and DSK 30E/10E. All
program chips stay stock, and every byte sum ends in the part number's last two digits.

**How it reuses this repo.** Nothing outside this folder is changed. The build
imports from the repo root and from `experiments/`:
- `virrom`'s model packer, for the object ROM;
- `rdtrack`'s one-world compiler, for the DSK;
- `worldgen.segment_records`, for the road table, made every 12.5 m from the same
  centreline as the visible road;
- `vir_build` and `vir_structures` helpers.

For the Compact, the chips are aliased to cockpit names for the builder, with
`world.OBJTAB` pointed at the Compact's object-name table (0x4362A), then renamed back.

## Data

| File | What | Source |
|---|---|---|
| `data/centreline.csv` | centreline every 2 m from the timing line, with ground height | OSM ways 28825115 + "Hill Bypass" 1538451376 spliced; USGS 3DEP 10 m |
| `data/line.csv`, `corners.csv` | averaged racing line and corner stats, 160 laps | Jaime's AiM logger, 2010–11 |
| `width.csv` | paved width each side every 10 m | measured from a USGS NAIP aerial photo (`width.py`) |
| `landmarks/` | marshal posts, walls, footbridge; ground heights | OSM (ODbL), USGS |
| `thunderhill_scenery.json` | footbridge, 11 corner stations, pit wall | `build_scenery.py` |

The road follows OSM rather than the GPS line. Aerial photos show OSM sits on the
asphalt to within about 0.1 m (median).

## What's in it

- Road cut into pieces of about 175 m. Each has a near version (asphalt, edge lines,
  grass verges, kerbs) and a far version (asphalt and verges), switching at lod
  26000 (about 200 m).
- Banking per turn (`BANKS`), applied to both the models and the segment matrices.
  Also a bump (`BUMPS`), and a dip and a crest (`build_road.ELEV_TWEAKS`).
- Red and white kerbs at most apexes (`KERBS`), brake boards at 300/200/100 ft,
  footbridge, corner stations, pit wall, plants.
- One CHECKPOINT gantry. Time top-ups at 5 points, since the clock caps at 90 s
  (22,500 units). The lap record is set to Jaime's best clean lap, 2:06.27.

## Things learned that may help other tracks

**Points and polygons**
- About 490 polygons a frame, drawn far to near. Past that, the nearest faces are
  dropped, so the road under the car goes first. The near/far road versions and
  strips sized by length and bend (40 m / 6° near, 90 m / 20° far) keep it
  under the limit.
- Points per model matter too. Kerb blocks with their own corners took road pieces
  from 78 to about 200 points, and those pieces vanished. With shared corners the
  most is 140, and the road stays. We haven't pinned down the exact limit.
- 511 placements reboots the game. Stock peaks at 193.

**Faces and normals**
- A face shows from one side only: the side where its corners turn the same way as
  the road's. Inside-out boxes from `vir_extras.bridge` and the stations showed as
  outlines or missing walls. `outward()` and `footbridge()` here fix the winding.
- **Normals:** a face record's id picks its normal (id − nverts = normal index;
  checked on stock, where RAMP1/BANKED1 have one per face). `mesh.encode` numbers
  faces 1, 2, 3… against one normal, so most faces read junk normals and get
  culled or shaded wrongly. VIR's models have this too. `with_normals()` in
  `make_thunderhill.py` gives every face its own true normal. **It might be worth
  moving that into `mesh.py`.**

**Freed slots and spawning**
- **Freed slots:** `virrom.py` reuses every catalogue slot that no track places. That
  includes objects the program draws itself: GRHORIZ (the ground), GRASS, EXPLO,
  FIRE*, CHKPT, LITERED/LITEGRN, SWHL. Putting these chips into the stock oval made
  its grass vanish too. This build reuses only freed track-scenery slots.
- **Spawn:** `virdsk.py` never repoints track record +0x04 (the road segment table),
  which is why VIR spawns about 570 m away. The one-world compiler handles it, so
  this build uses that.

**Colours and RAM**
- Colours, measured with a swatch strip: 40 road grey, 58 edge orange, 44 the ground
  fill green, 47 white, 35 red, 33 black, 41 yellow, 5 light grey, 38 dark slate.
- Compact RAM, rev 5: off-road flag 0x9016D2 (3 on, 6 off), clock 0x9016F2, wheel
  count 0x900F98, heading cos/sin 0x900054/58. These are the cockpit's addresses
  +0x18 where both have them.

## Driving and tuning

`play_thunderhill_compact.sh` uses `../../rd.lua` (AUTOSEL, DRIVE), plus `where.lua`.
Press Esc anywhere and `where.py` names the spot: lap distance, how far left or
right of centre, the corner, and the next brake board. That's how the track was
tuned, corner by corner, with a driver who knows it.

Set `FREETIME=0` to let the clock run out.

Each tuning table (`BANKS`, `BUMPS`, `KERBS`, `GATES`, `ELEV_TWEAKS`) has a comment
on every entry saying why it's there.

No ROM data is included. Built images and `drives/` are ignored.
