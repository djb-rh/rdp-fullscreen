-- Thunderhill Compact play: Donnie's rd.lua for menus and driving, plus a recorder.
--   Every second: a screenshot and a row in drive_log.csv.
--   On quit (Esc): stop.txt with exactly where the car is, and a final screenshot.
-- OUT (env) = folder for drive_log.csv / stop.txt. Snapshots go to MAME's snapshot folder.
dofile(os.getenv("RD_LUA"))
local m = manager.machine
local sp = m.devices[":mainpcb:maincpu"].spaces["program"]
local OUT = os.getenv("OUT") or "."
local log = io.open(OUT .. "/drive_log.csv", "w")
log:write("frame,x,y,z,mph,offroad\n")
local f, last, mph, hx, hz = 0, nil, 0, 0, 0
local FREETIME = os.getenv("FREETIME") ~= "0"   -- keep the clock topped up (MAME only, not on the chips)
local function pos() return sp:read_i32(0x900044), sp:read_i32(0x900048), sp:read_i32(0x90004C) end
emu.register_frame_done(function()
  f = f + 1
  if FREETIME and f > 900 then
    local c = sp:read_u32(0x9016F2)                 -- Compact clock, 250 units a second
    if c > 0 and c < 20000 then sp:write_u32(0x9016F2, 22500) end
  end
  local x, y, z = pos()
  if last then
    local dx, dz = x - last[1], z - last[3]
    local d = math.sqrt(dx * dx + dz * dz)
    if d < 400 then mph = mph + (d * 60 / 131.234 * 2.237 - mph) * 0.15 end
    if d > 2 and d < 400 then hx, hz = dx, dz end
  end
  last = { x, y, z }
  if f % 60 == 0 and f > 900 then
    m.video:snapshot()
    log:write(string.format("%d,%d,%d,%d,%.0f,%d\n", f, x, y, z, mph, sp:read_u16(0x9016D2))); log:flush()
  end
end)
_G.where_stop = emu.add_machine_stop_notifier(function()
  local x, y, z = pos()
  pcall(function() m.video:snapshot() end)
  local o = io.open(OUT .. "/stop.txt", "w")
  o:write(string.format("frame %d\nx %d\ny %d\nz %d\nmph %.0f\nheading_dx %d\nheading_dz %d\noffroad %d\nclock %d\nface_sin %d\nface_cos %d\n",
    f, x, y, z, mph, hx, hz, sp:read_u16(0x9016D2), sp:read_u32(0x9016F2),
    sp:read_i16(0x900058), sp:read_i16(0x900054)))     -- the car's own heading (matrix, found 2026-12-06)
  o:close(); log:close()
end)
