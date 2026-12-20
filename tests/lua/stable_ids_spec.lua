-- On Lua 5.1, busted gives this file its own environment. dofile runs the battle
-- script in the real global table, so the flag and the stand-ins the script
-- reads (battle, battle_vector) have to be set there.
_G.TWLLM_TEST = true
dofile("game/napoleon/lodi_battle.battle_script")

describe("stable unit ids", function()
  local real_open
  local orders_text
  local state_text
  local saved_battle
  local saved_vector
  local ours
  local theirs
  local by_unit

  local function collection(items)
    return {
      count = function() return #items end,
      item = function(_, index) return items[index] end,
    }
  end

  local function live(kind, x, z, men)
    local state = {
      x = x,
      z = z,
      men = men,
      initial = men,
      kind = kind,
      routing = false,
      shattered = false,
      bearing = 0,
    }
    return {
      state = state,
      position = function()
        return {
          get_x = function() return state.x end,
          get_z = function() return state.z end,
        }
      end,
      number_of_men_alive = function() return state.men end,
      initial_number_of_men = function() return state.initial end,
      bearing = function() return state.bearing end,
      is_cavalry = function() return state.kind == "cav" end,
      is_infantry = function() return state.kind == "inf" end,
      is_artillery = function() return state.kind == "art" end,
      is_routing = function() return state.routing end,
      is_shattered = function() return state.shattered end,
      ammo_left = function() return 10 end,
    }
  end

  local function lines_text()
    return table.concat(twllm_test_lines(), "\n")
  end

  local function army(units)
    return {
      units = function() return collection(units) end,
      create_unit_controller = function()
        local held = { unit = nil, moves = 0, faces = 0, ability = nil }
        local controller = {
          add_units = function(_, unit)
            held.unit = unit
            by_unit[unit] = held
          end,
          take_control = function() end,
          goto_location = function()
            held.moves = held.moves + 1
          end,
          goto_location_angle_width = function()
            held.moves = held.moves + 1
            held.faces = held.faces + 1
          end,
          halt = function() end,
          attack_unit = function(_, target)
            held.target = target
          end,
          perform_special_ability = function(_, name)
            held.ability = name
          end,
          release_control = function() end,
        }
        return controller
      end,
    }
  end

  local function install()
    twllm_test_reset()
    orders_text = nil
    state_text = ""
    by_unit = {}
    -- Five of ours. Unit 3 will leave; unit 5 must keep its number.
    ours = {
      live("cav", 0, -10, 24),
      live("art", 10, -10, 32),
      live("inf", 20, -10, 160),
      live("inf", 30, -10, 120),
      live("inf", 40, -10, 160),
    }
    theirs = {
      live("inf", 0, 10, 160),
      live("cav", 20, 10, 60),
    }
    local first = { armies = function() return collection({ army(theirs) }) end }
    local second = { armies = function() return collection({ army(ours) }) end }
    saved_battle = _G.battle
    saved_vector = _G.battle_vector
    _G.battle = {
      alliances = function() return collection({ first, second }) end,
      camera = function() return { move_to = function() end } end,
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

  local function drop_third()
    table.remove(ours, 3)
  end

  it("keeps old unit 5 on its controller after the 3rd unit leaves", function()
    install()
    local ok, err = pcall(function()
      local fifth = ours[5]
      local third = ours[3]
      -- Nearby cavalry would square or, once ignored, let face turn other
      -- infantry. Keep both reflexes off so this test stays about stable ids.
      orders_text = "seq=1\nreflex_square=0\nreflex_face_m=0\nunit=5\naction=move\nx=40\nz=0\nrun=0\nend\n"
      twllm_tick()
      assert.are.equal(fifth, by_unit[fifth].unit)
      assert.are.equal(1, by_unit[fifth].moves)
      assert.is_truthy(state_text:find("u=2,1,5,", 1, true))
      assert.is_truthy(state_text:find(",0\n", 1, true) or state_text:find(",0\r\n", 1, true))

      drop_third()
      twllm_test_clear_lines()
      orders_text = "seq=2\nreflex_square=0\nreflex_face_m=0\nunit=5\naction=move\nx=50\nz=0\nrun=0\nend\n"
      twllm_tick()
      assert.are.equal(2, by_unit[fifth].moves)
      assert.is_nil(by_unit[ours[3]])
      assert.is_truthy(lines_text():find("order seq=2 applied", 1, true))
      assert.is_truthy(state_text:find("u=2,1,5,", 1, true))
      assert.is_truthy(state_text:find("u=2,1,3,", 1, true))
      local gone = false
      for line in (state_text .. "\n"):gmatch("(.-)\n") do
        if line:match("^u=2,1,3,") and line:match(",1$") then gone = true end
      end
      assert.is_true(gone)
      assert.is_nil(lines_text():find("tick ERR", 1, true))

      twllm_test_clear_lines()
      orders_text = "seq=3\nreflex_square=0\nreflex_face_m=0\nunit=3\naction=move\nx=0\nz=0\nrun=0\nend\n"
      twllm_tick()
      assert.is_truthy(lines_text():find("order seq=3 unit 3 is gone", 1, true))
      assert.is_nil(lines_text():find("order seq=3 applied", 1, true))
      assert.is_nil(by_unit[third])
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("sends an ability and a square reflex to the stable id after a shift", function()
    install()
    local ok, err = pcall(function()
      local fifth = ours[5]
      orders_text = "seq=4\nunit=5\naction=ability\nname=square_formation\nend\n"
      twllm_tick()
      assert.are.equal("square_formation", by_unit[fifth].ability)

      drop_third()
      twllm_test_clear_lines()
      by_unit[fifth].ability = nil
      orders_text = "seq=5\nunit=5\naction=ability\nname=fire_and_advance\nend\n"
      twllm_tick()
      assert.are.equal("fire_and_advance", by_unit[fifth].ability)
      assert.is_truthy(lines_text():find("unit 5 ability=fire_and_advance", 1, true))

      -- Cavalry closes on unit 5 (now list place 4). The reflex must name unit 5.
      twllm_test_reset()
      by_unit = {}
      ours = {
        live("cav", 0, -10, 24),
        live("art", 10, -10, 32),
        live("inf", 20, -10, 160),
        live("inf", 30, -10, 120),
        live("inf", 200, 0, 160),
      }
      fifth = ours[5]
      theirs = { live("cav", 335, 0, 60) }
      local first = { armies = function() return collection({ army(theirs) }) end }
      local second = { armies = function() return collection({ army(ours) }) end }
      _G.battle = {
        alliances = function() return collection({ first, second }) end,
      }
      orders_text = nil
      twllm_tick()
      drop_third()
      theirs[1].state.x = 320
      twllm_tick()
      assert.is_truthy(lines_text():find("reflex: unit 5 square", 1, true))
      assert.are.equal("square_formation", by_unit[fifth].ability)
      assert.is_truthy(state_text:find("reflex=5,square", 1, true))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("turns the stable id to face after a shift", function()
    install()
    local ok, err = pcall(function()
      twllm_test_reset()
      by_unit = {}
      ours = {
        live("cav", 0, -10, 24),
        live("art", 10, -10, 32),
        live("inf", 20, -10, 160),
        live("inf", 30, -10, 120),
        live("inf", 40, -10, 160),
      }
      ours[5].state.bearing = 180
      local fifth = ours[5]
      -- 90 m north of unit 5, so the face reflex can turn that unit.
      theirs = { live("inf", 40, 80, 160) }
      local first = { armies = function() return collection({ army(theirs) }) end }
      local second = { armies = function() return collection({ army(ours) }) end }
      _G.battle = {
        alliances = function() return collection({ first, second }) end,
      }
      orders_text = nil
      twllm_tick()
      drop_third()
      twllm_test_clear_lines()
      twllm_tick()
      assert.is_truthy(lines_text():find("reflex: unit 5 face", 1, true))
      assert.is_nil(lines_text():find("reflex: unit 4 face", 1, true))
      assert.are.equal(1, by_unit[fifth].faces)
      assert.is_nil(by_unit[ours[3]])
      assert.is_truthy(state_text:find("reflex=5,face", 1, true))
      assert.is_nil(lines_text():find("tick ERR", 1, true))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("attacks the enemy's stable id after their list shifts", function()
    install()
    local ok, err = pcall(function()
      local first_tick_target = theirs[2]
      orders_text = "seq=6\nunit=1\naction=move\nx=0\nz=0\nrun=0\nend\n"
      twllm_tick()
      table.remove(theirs, 1)
      twllm_test_clear_lines()
      orders_text = "seq=7\nunit=1\naction=attack\ntarget=2\nrun=0\nend\n"
      twllm_tick()
      assert.are.equal(first_tick_target, by_unit[ours[1]].target)
      assert.is_truthy(lines_text():find("target 2", 1, true))
      assert.is_truthy(lines_text():find("order seq=7 applied", 1, true))

      twllm_test_clear_lines()
      orders_text = "seq=8\nunit=1\naction=attack\ntarget=1\nrun=0\nend\n"
      twllm_tick()
      assert.is_truthy(lines_text():find("target 1 is gone", 1, true))
      assert.is_nil(lines_text():find("order seq=8 applied", 1, true))
    end)
    restore()
    if not ok then error(err, 0) end
  end)
end)
