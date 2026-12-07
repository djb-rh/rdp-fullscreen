#!/bin/zsh
# Thunderhill on the cockpit version, in a window with sound.
# play.lua coins up and picks ONE PLAYER / ORIGINAL TRACK / automatic car by itself (~35 s, hands off).
# Then: A = gas, S = brake, arrows = steer, K = key after an OFF ROAD reset, Esc = quit.
# Steering at speed: STEER_V0 (default 60) and STEER_MIN (default 0.3) - higher = more lock.
HERE=${0:A:h}
NV=$HERE/th_build/mame_state; mkdir -p $NV/{nvram,cfg}
# every drive saves a screenshot a second + drive_log.csv in drives/<date-time>/ (SHOTS=0 turns it off)
RUN=$HERE/drives/$(date +%Y%m%d-%H%M%S); mkdir -p $RUN
export SHOTLOG=$RUN/drive_log.csv
cd ${MAME_DIR:-~/MyCode/src/mame}   # folder holding the MAME binary "hd"
exec ./hd racedriv -rompath "$HERE/th_build" -window -nomaximize -resolution 1024x768 \
  -nvram_directory $NV/nvram -cfg_directory $NV/cfg -snapshot_directory $RUN \
  -autoboot_script "$HERE/play.lua" -skip_gameinfo
