#!/bin/zsh
# Thunderhill on the Compact (racedrivc) in a MAME window, with sound.
# Build first: venv python make_thunderhill.py compact_roms/racedrivc -o thc_build
# Hands off for ~15 s while it picks the track and the automatic car. Then:
#   K = turn key, A = gas, S = brake, arrows = steer, N = neutral/drive, 5 = coin, Esc = quit.
# The clock never runs out (FREETIME=0 to turn that off).
# Each drive is saved in drives/<date-time>/: a screenshot a second, drive_log.csv, and
# stop.txt = exactly where the car was when you pressed Esc. `python3 where.py` reports it.
HERE=${0:A:h}
ROOT=$HERE/..
# Donnie's rd.lua: two levels up inside rdp-fullscreen/experiments/thunderhill, else djb-rh/ beside us
RD=$HERE/../../rd.lua; [[ -f $RD ]] || RD=$ROOT/djb-rh/rdp-fullscreen/rd.lua
NV=$HERE/thc_build/mame_state
OUT=$HERE/drives/$(date +%Y%m%d-%H%M%S)
mkdir -p $NV/{nvram,cfg} $OUT
cd ${MAME_DIR:-~/MyCode/src/mame}   # folder holding the MAME binary "hd"
RD_LUA="$RD" OUT=$OUT AUTOSEL=1 AUTOSEL_DELTA=1200 DRIVE=1 \
exec ./hd racedrivc -rompath "$HERE/thc_build" -window -nomaximize -resolution 1024x576 \
  -nvram_directory $NV/nvram -cfg_directory $NV/cfg -snapshot_directory $OUT \
  -autoboot_script "$HERE/where.lua" -skip_gameinfo ${=EXTRA}
