-- Thunderhill play script for the cockpit set (racedriv).
--   Picks ONE PLAYER / ORIGINAL TRACK / SPORTSTER-AUTO TRANS and turns the key by itself,
--   then: A = gas, S = brake, left/right arrows = steer, K = key (press after an OFF ROAD
--   reset), 5 = coin, Esc = quit.
-- Steering travel shrinks with speed (as Donnie's rd.lua): STEER_V0 / STEER_MIN tune it.
local m = manager.machine
local sp = m.devices[":mainpcb:maincpu"].spaces["program"]
local F = {}
for _, p in pairs(m.ioport.ports) do for n, fl in pairs(p.fields) do F[n] = fl end end
local coin, key, whl = F["Coin 1"], F["Key"], F["Steering Wheel"]

-- gas and brake on keys, the way rd.lua binds them (the analog pipeline, not set_value)
for nm, tok in pairs({ ["Gas Pedal"] = "KEYCODE_A", ["Brake Pedal"] = "KEYCODE_S" }) do
  local pf = F[nm]
  if pf then
    local seq = m.input:seq_from_tokens(tok)
    pf:set_input_seq("increment", seq)
    pf:set_centerdelta(pf.default_centerdelta > 0 and pf.default_centerdelta or 100)
    if nm == "Gas Pedal" then pf:set_analog_reverse(false) end
  end
end
for nm, tok in pairs({ ["Key"] = "KEYCODE_K", ["Coin 1"] = "KEYCODE_5" }) do
  if F[nm] then F[nm]:set_input_seq("standard", m.input:seq_from_tokens(tok)) end
end

local KL, KR = m.input:code_from_token("KEYCODE_LEFT"), m.input:code_from_token("KEYCODE_RIGHT")
local V0 = tonumber(os.getenv("STEER_V0") or "60")
local MIN = tonumber(os.getenv("STEER_MIN") or "0.3")
local FULL = tonumber(os.getenv("STEER_FULL") or "1.1")
local RET = tonumber(os.getenv("STEER_RETURN") or "0.10")
local CENTRE = 2048
local SPAN = (whl.maxvalue - whl.minvalue) / 2
local f, steer, mph, last = 0, CENTRE, 0, nil
local TRACK_W, CAR_W = 1000, 1700          -- wheel positions: ORIGINAL TRACK, SPORTSTER-AUTO

local SHOTS = os.getenv("SHOTS") ~= "0"
local shotlog = SHOTS and io.open(os.getenv("SHOTLOG") or "drive_log.csv", "w")
if shotlog then shotlog:write("frame,x,y,z,mph,offroad\n") end
local function hold(fl, a, b) if f == a then fl:set_value(1) elseif f == b then fl:clear_value() end end
print("[th] Thunderhill: picking the track and the automatic car - hands off for ~35 s")

emu.register_frame_done(function()
  f = f + 1
  if f <= 2100 then
    hold(coin, 240, 285); hold(coin, 330, 375); hold(key, 480, 525)
    hold(key, 950, 995); hold(key, 1380, 1425); hold(key, 2000, 2045)
    if f < 1000 then whl:set_value(TRACK_W) elseif f < 1400 then whl:set_value(CAR_W) else whl:set_value(CENTRE) end
    if f == 2100 then print("[th] GO: A = gas, S = brake, arrows = steer, K after an OFF ROAD reset") end
    return
  end
  local x, z = sp:read_i32(0x900044), sp:read_i32(0x90004C)
  -- what the driver sees, for review: one screenshot a second plus where the car was
  if SHOTS and f % 60 == 0 then
    m.video:snapshot()
    shotlog:write(string.format("%d,%d,%d,%d,%.0f,%d\n", f, x, sp:read_i32(0x900048), z, mph, sp:read_u16(0x9016BA)))
    shotlog:flush()
  end
  if last then
    local d = math.sqrt((x - last[1])^2 + (z - last[2])^2) * 1.023
    if d < 400 then mph = mph + (d - mph) * 0.15 end
  end
  last = { x, z }
  local limit = SPAN * math.max(MIN, V0 / (mph + V0))
  local rate = limit / (60 * FULL)
  local want
  if m.input:code_pressed(KL) then want = math.max(CENTRE - limit, steer - rate)
  elseif m.input:code_pressed(KR) then want = math.min(CENTRE + limit, steer + rate)
  else want = steer + (CENTRE - steer) * RET end
  steer = math.max(whl.minvalue, math.min(whl.maxvalue, want))
  whl:set_value(math.floor(steer))
end)
