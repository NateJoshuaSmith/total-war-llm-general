-- On Lua 5.1, busted gives this file its own environment. dofile runs the battle
-- script in the real global table, so the flag and the stand-ins the script
-- reads (battle, battle_vector) have to be set there.
_G.TWLLM_TEST = true
dofile("game/napoleon/lodi_battle.battle_script")

local function live_unit(kind, x, z, opts)
  local state = {
    x = x,
    z = z,
    men = 80,
    routing = false,
    shattered = false,
    kind = kind,
    bearing = 0,
  }
  if opts then
    for key, value in pairs(opts) do
      state[key] = value
    end
  end
  return {
    state = state,
    position = function()
      return {
        get_x = function() return state.x end,
        get_z = function() return state.z end,
      }
    end,
    number_of_men_alive = function() return state.men end,
    is_cavalry = function() return state.kind == "cav" end,
    is_infantry = function() return state.kind == "inf" end,
    is_artillery = function() return state.kind == "art" end,
    is_routing = function() return state.routing end,
    is_shattered = function() return state.shattered end,
    bearing = function() return state.bearing end,
  }
end

describe("face the enemy reflex", function()
  it("angle to the enemy is 0 toward +z and clockwise", function()
    assert.are.equal(0, twllm_angle_to(0, 10))
    assert.are.equal(90, twllm_angle_to(10, 0))
    assert.are.equal(180, twllm_angle_to(0, -10))
    assert.are.equal(270, twllm_angle_to(-10, 0))
    assert.is_nil(twllm_angle_to(0, 0))
  end)

  it("bearing off wraps around 0 and 360", function()
    assert.are.equal(0, twllm_bearing_off(0, 0))
    assert.are.equal(20, twllm_bearing_off(350, 10))
    assert.are.equal(20, twllm_bearing_off(10, 350))
    assert.are.equal(35, twllm_bearing_off(0, 35))
    assert.are.equal(90, twllm_bearing_off(0, 90))
    assert.are.equal(180, twllm_bearing_off(0, 180))
    assert.are.equal(10, twllm_bearing_off(5, 355))
  end)

  local real_open
  local orders_text
  local state_text
  local calls
  local seen
  local fault
  local saved_battle
  local saved_vector
  local infantry
  local enemy

  local function collection(items)
    return {
      count = function() return #items end,
      item = function(_, index) return items[index] end,
    }
  end

  local function lines_text()
    return table.concat(twllm_test_lines(), "\n")
  end

  local function count_text(fragment)
    local n = 0
    for line in (lines_text() .. "\n"):gmatch("(.-)\n") do
      if line:find(fragment, 1, true) then n = n + 1 end
    end
    return n
  end

  local function face_calls()
    local n = 0
    for _, name in ipairs(calls) do
      if name == "goto_location_angle_width" then n = n + 1 end
    end
    return n
  end

  local function install(ours, theirs)
    twllm_test_reset()
    orders_text = nil
    state_text = ""
    calls = {}
    seen = {}
    fault = { message = nil }
    infantry = ours or live_unit("inf", 0, 0, { bearing = 180 })
    local enemies
    if theirs ~= nil and theirs[1] ~= nil then
      enemies = theirs
      enemy = theirs[1]
    else
      enemy = theirs or live_unit("inf", 0, 100)
      enemies = { enemy }
    end
    local controller = {
      add_units = function() calls[#calls + 1] = "add_units" end,
      take_control = function() calls[#calls + 1] = "take_control" end,
      goto_location = function() calls[#calls + 1] = "goto_location" end,
      goto_location_angle_width = function(_, _, angle, width, run)
        calls[#calls + 1] = "goto_location_angle_width"
        seen.angle = angle
        seen.width = width
        seen.run = run
        if fault.message then error(fault.message, 0) end
      end,
      halt = function() calls[#calls + 1] = "halt" end,
      attack_unit = function() calls[#calls + 1] = "attack_unit" end,
      release_control = function() calls[#calls + 1] = "release_control" end,
      perform_special_ability = function() calls[#calls + 1] = "perform_special_ability" end,
    }
    local army = {
      units = function() return collection({ infantry }) end,
      create_unit_controller = function()
        seen.created = (seen.created or 0) + 1
        return controller
      end,
    }
    local our_side = { armies = function() return collection({ army }) end }
    local player_army = {
      units = function() return collection(enemies) end,
    }
    local player = { armies = function() return collection({ player_army }) end }
    saved_battle = battle
    saved_vector = _G.battle_vector
    _G.battle = {
      alliances = function() return collection({ player, our_side }) end,
    }
    _G.battle_vector = {
      new = function()
        return { set = function() end }
      end,
    }
    real_open = io.open
    io.open = function(path)
      if path == "twllm_orders.txt" then
        if orders_text == nil then return nil end
        local pos = 1
        return {
          read = function(_, n)
            if pos > #orders_text then return nil end
            local chunk = orders_text:sub(pos, pos + n - 1)
            pos = pos + n
            return chunk
          end,
          close = function() end,
        }
      end
      if path == "twllm_state.txt" then
        return {
          write = function(_, ...)
            local parts = {}
            for i = 1, select("#", ...) do
              parts[#parts + 1] = tostring(select(i, ...))
            end
            state_text = table.concat(parts)
          end,
          close = function() end,
        }
      end
      return real_open(path)
    end
  end

  local function restore()
    io.open = real_open
    _G.battle = saved_battle
    _G.battle_vector = saved_vector
  end

  local function tick()
    twllm_tick()
  end

  it("turns a standing infantry unit more than 35 deg off an enemy at 150 m", function()
    install(live_unit("inf", 0, 0, { bearing = 180 }), live_unit("inf", 0, 150))
    local ok, err = pcall(function()
      tick()
      assert.are.equal(0, face_calls())
      tick()
      assert.are.equal(1, face_calls())
      assert.are.equal(0, seen.angle)
      assert.are.equal(90, seen.width)
      assert.is_true(seen.run)
      assert.are.equal(1, count_text(
        "reflex: unit 1 face 0 (enemy a1.1.1 at 150 m, off 180 deg)"))
      assert.is_truthy(state_text:find("reflex=1,face", 1, true))
      assert.is_nil(lines_text():find("tick ERR", 1, true))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("does not turn to face cavalry at 50 m", function()
    install(live_unit("inf", 0, 0, { bearing = 180 }), live_unit("cav", 0, 50))
    local ok, err = pcall(function()
      orders_text = "seq=1\nreflex_square=0\nend\n"
      tick()
      tick()
      assert.are.equal(0, face_calls())
      assert.are.equal(0, count_text("reflex: unit 1 face"))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("still faces infantry at 100 m when cavalry is at 50 m", function()
    install(live_unit("inf", 0, 0, { bearing = 180 }), {
      live_unit("cav", 0, 50),
      live_unit("inf", 0, 100),
    })
    local ok, err = pcall(function()
      orders_text = "seq=1\nreflex_square=0\nend\n"
      tick()
      tick()
      assert.are.equal(1, face_calls())
      assert.are.equal(1, count_text(
        "reflex: unit 1 face 0 (enemy a1.1.2 at 100 m, off 180 deg)"))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("does not turn when the enemy is at 151 m", function()
    install(live_unit("inf", 0, 0, { bearing = 180 }), live_unit("inf", 0, 151))
    local ok, err = pcall(function()
      tick()
      tick()
      assert.are.equal(0, face_calls())
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("does not turn when the bearing is exactly 35 deg off", function()
    install(live_unit("inf", 0, 0, { bearing = 35 }), live_unit("inf", 0, 100))
    local ok, err = pcall(function()
      tick()
      tick()
      assert.are.equal(0, face_calls())
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("turns when the bearing is more than 35 deg off, including wrap-around", function()
    install(live_unit("inf", 0, 0, { bearing = 320 }), live_unit("inf", 0, 100))
    local ok, err = pcall(function()
      tick()
      tick()
      assert.are.equal(1, face_calls())
      assert.are.equal(1, count_text("off 40 deg"))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("does not turn when an enemy is within 20 m", function()
    install(live_unit("inf", 0, 0, { bearing = 180 }), live_unit("inf", 0, 20))
    local ok, err = pcall(function()
      tick()
      tick()
      assert.are.equal(0, face_calls())
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("does not turn while the unit is still moving", function()
    install(live_unit("inf", 0, 0, { bearing = 180 }), live_unit("inf", 0, 100))
    local ok, err = pcall(function()
      tick()
      infantry.state.z = 4
      tick()
      assert.are.equal(0, face_calls())
      tick()
      assert.are.equal(1, face_calls())
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("does not turn a unit in a square the general ordered", function()
    -- Cavalry inside the release distance keeps the general's square up.
    install(nil, live_unit("cav", 0, 100))
    local ok, err = pcall(function()
      tick()
      orders_text = "seq=1\nunit=1\naction=ability\nname=square_formation\nend\n"
      tick()
      tick()
      assert.are.equal(0, face_calls())
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("does not turn again until 15 s of game time have passed", function()
    install()
    local ok, err = pcall(function()
      tick()
      tick()
      assert.are.equal(1, face_calls())
      infantry.state.bearing = 180
      tick()
      tick()
      tick()
      tick()
      assert.are.equal(1, face_calls())
      tick()
      assert.are.equal(2, face_calls())
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("a move stops the reflex until the unit stands still again", function()
    install()
    local ok, err = pcall(function()
      tick()
      orders_text = "seq=2\nunit=1\nx=0\nz=0\nrun=0\nend\n"
      tick()
      assert.are.equal(0, face_calls())
      tick()
      assert.are.equal(1, face_calls())
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("skips a released unit until a move, attack or halt", function()
    install()
    local ok, err = pcall(function()
      tick()
      orders_text = "seq=2\nunit=1\nx=0\nz=0\nrun=0\nend\n"
      tick()
      orders_text = "seq=3\nunit=1\naction=release\nend\n"
      tick()
      assert.are.equal(1, count_text("applied: released unit 1"))
      local created_after_release = seen.created
      tick()
      tick()
      tick()
      tick()
      tick()
      assert.are.equal(0, face_calls())
      assert.are.equal(created_after_release, seen.created)
      orders_text = "seq=4\nunit=1\naction=halt\nend\n"
      tick()
      tick()
      assert.are.equal(1, face_calls())
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("skips a unit whose last movement order was attack until a move or halt", function()
    install()
    local ok, err = pcall(function()
      tick()
      orders_text = "seq=2\nunit=1\naction=attack\ntarget=1\nrun=0\nend\n"
      tick()
      assert.are.equal(1, count_text("-> target 1"))
      tick()
      tick()
      tick()
      assert.are.equal(0, face_calls())
      orders_text = "seq=3\nunit=1\naction=halt\nend\n"
      tick()
      tick()
      assert.are.equal(1, face_calls())
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("uses the width of the last move that had one", function()
    install()
    local ok, err = pcall(function()
      tick()
      orders_text = "seq=2\nunit=1\nx=0\nz=0\nrun=0\nangle=180\nwidth=40\nend\n"
      tick()
      tick()
      assert.are.equal(1, count_text("reflex: unit 1 face"))
      assert.are.equal(40, seen.width)
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("leaves artillery, cavalry and a routing enemy alone", function()
    install(live_unit("art", 0, 0, { bearing = 180 }), live_unit("inf", 0, 100))
    local ok, err = pcall(function()
      tick()
      tick()
      assert.are.equal(0, face_calls())
    end)
    restore()
    if not ok then error(err, 0) end

    install(live_unit("cav", 0, 0, { bearing = 180 }), live_unit("inf", 0, 100))
    ok, err = pcall(function()
      tick()
      tick()
      assert.are.equal(0, face_calls())
    end)
    restore()
    if not ok then error(err, 0) end

    install(live_unit("inf", 0, 0, { bearing = 180 }), live_unit("inf", 0, 100, { routing = true }))
    ok, err = pcall(function()
      tick()
      tick()
      assert.are.equal(0, face_calls())
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("reflex_face_m=0 turns the reflex off until a later file sets it", function()
    install()
    local ok, err = pcall(function()
      orders_text = "seq=1\nreflex_face_m=0\nend\n"
      tick()
      tick()
      assert.are.equal(0, face_calls())
      assert.are.equal(1, count_text("reflex face=0"))
      orders_text = "seq=2\nreflex_face_m=150\nend\n"
      tick()
      assert.are.equal(1, face_calls())
      assert.are.equal(1, count_text("reflex face=150"))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("logs a throwing turn and keeps writing state", function()
    install()
    local ok, err = pcall(function()
      tick()
      fault.message = "no turn"
      tick()
      assert.are.equal(1, face_calls())
      assert.are.equal(1, count_text("reflex: unit 1 face FAILED:"))
      assert.is_truthy(lines_text():find("no turn", 1, true))
      assert.is_nil(lines_text():find("tick ERR", 1, true))
      assert.is_nil(state_text:find("reflex=1,face", 1, true))
    end)
    restore()
    if not ok then error(err, 0) end
  end)
end)
