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
  }
end

describe("cavalry square reflex", function()
  local real_open
  local orders_text
  local square_units_text
  local state_text
  local state_writes
  local calls
  local seen
  local fault
  local saved_battle
  local saved_vector
  local infantry
  local cavalry
  local foes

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

  local function ability_calls()
    local n = 0
    for _, name in ipairs(calls) do
      if name == "perform_special_ability" then n = n + 1 end
    end
    return n
  end

  local function install()
    twllm_test_reset()
    orders_text = nil
    square_units_text = nil
    state_text = ""
    state_writes = 0
    calls = {}
    seen = {}
    fault = { message = nil }
    infantry = live_unit("inf", 0, 0)
    cavalry = live_unit("cav", 200, 0)
    foes = { cavalry }
    local controller = {
      add_units = function() calls[#calls + 1] = "add_units" end,
      take_control = function() calls[#calls + 1] = "take_control" end,
      goto_location = function() calls[#calls + 1] = "goto_location" end,
      halt = function() calls[#calls + 1] = "halt" end,
      attack_unit = function() calls[#calls + 1] = "attack_unit" end,
      release_control = function() calls[#calls + 1] = "release_control" end,
      fire_at_will = function() calls[#calls + 1] = "fire_at_will" end,
      perform_special_ability = function(_, name)
        calls[#calls + 1] = "perform_special_ability"
        seen.ability = name
        if fault.message then error(fault.message, 0) end
      end,
    }
    local army = {
      units = function() return collection({ infantry }) end,
      create_unit_controller = function()
        seen.created = (seen.created or 0) + 1
        return controller
      end,
    }
    local enemy = { armies = function() return collection({ army }) end }
    local player_army = {
      units = function() return collection(foes) end,
    }
    local player = { armies = function() return collection({ player_army }) end }
    saved_battle = battle
    saved_vector = _G.battle_vector
    _G.battle = {
      alliances = function() return collection({ player, enemy }) end,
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
      if path == "twllm_square_units.txt" then
        if square_units_text == nil then return nil end
        local pos = 1
        return {
          read = function(_, n)
            if pos > #square_units_text then return nil end
            local chunk = square_units_text:sub(pos, pos + n - 1)
            pos = pos + n
            return chunk
          end,
          close = function() end,
        }
      end
      if path == "twllm_state.txt" then
        state_writes = state_writes + 1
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

  it("forms square at 120 m when the cavalry has closed exactly 15 m", function()
    install()
    local ok, err = pcall(function()
      cavalry.state.x = 135
      tick()
      assert.are.equal(0, ability_calls())
      assert.is_nil(state_text:find("reflex=", 1, true))
      cavalry.state.x = 120
      tick()
      assert.are.equal(1, ability_calls())
      assert.are.equal("square_formation", seen.ability)
      assert.are.equal(1, count_text(
        "reflex: unit 1 square (cav a1.1.1 at 120 m, closing 15 m)"))
      assert.is_truthy(state_text:find("reflex=1,square", 1, true))
      assert.is_nil(lines_text():find("tick ERR", 1, true))
      assert.is_nil(lines_text():find("FAILED", 1, true))
      tick()
      assert.are.equal(1, ability_calls())
      assert.is_nil(state_text:find("reflex=", 1, true))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("does not form square at 200 m when the cavalry is closing fast", function()
    install()
    local ok, err = pcall(function()
      cavalry.state.x = 250
      tick()
      cavalry.state.x = 200
      tick()
      assert.are.equal(0, ability_calls())
      assert.are.equal(0, count_text("reflex: unit 1 square"))
      assert.is_nil(state_text:find("reflex=", 1, true))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("forms square at 110 m when the cavalry is closing fast", function()
    install()
    local ok, err = pcall(function()
      cavalry.state.x = 200
      tick()
      cavalry.state.x = 110
      tick()
      assert.are.equal(1, ability_calls())
      assert.are.equal(1, count_text(
        "reflex: unit 1 square (cav a1.1.1 at 110 m, closing 90 m)"))
      assert.is_truthy(state_text:find("reflex=1,square", 1, true))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("does not form square when the cavalry is close but has not closed 15 m", function()
    install()
    local ok, err = pcall(function()
      cavalry.state.x = 110
      tick()
      cavalry.state.x = 96
      tick()
      assert.are.equal(0, ability_calls())
      assert.are.equal(0, count_text("reflex: unit 1 square"))
      assert.is_nil(state_text:find("reflex=", 1, true))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("does not form square at 120 m when the cavalry has not closed 15 m", function()
    install()
    local ok, err = pcall(function()
      cavalry.state.x = 130
      tick()
      cavalry.state.x = 120
      tick()
      assert.are.equal(0, ability_calls())
      assert.are.equal(0, count_text("reflex: unit 1 square"))
      assert.is_nil(state_text:find("reflex=", 1, true))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("does not form square at 121 m even when the cavalry closed more than 15 m", function()
    install()
    local ok, err = pcall(function()
      cavalry.state.x = 140
      tick()
      cavalry.state.x = 121
      tick()
      assert.are.equal(0, ability_calls())
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("forms square when our infantry closes the gap on standing cavalry", function()
    install()
    local ok, err = pcall(function()
      tick()
      infantry.state.x = 80
      tick()
      assert.are.equal(1, ability_calls())
      assert.are.equal(1, count_text(
        "reflex: unit 1 square (cav a1.1.1 at 120 m, closing 80 m)"))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("does not form square against routing cavalry", function()
    install()
    local ok, err = pcall(function()
      tick()
      cavalry.state.x = 100
      cavalry.state.routing = true
      tick()
      assert.are.equal(0, ability_calls())
      assert.are.equal(0, count_text("reflex: unit 1 square"))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("leaves square after the quiet ticks, and 350 m is still inside", function()
    install()
    local ok, err = pcall(function()
      tick()
      cavalry.state.x = 100
      tick()
      assert.are.equal(1, ability_calls())
      cavalry.state.x = 350
      tick()
      tick()
      tick()
      tick()
      assert.are.equal(0, count_text("leaves square"))
      cavalry.state.x = 351
      tick()
      tick()
      tick()
      assert.are.equal(0, count_text("leaves square"))
      tick()
      assert.are.equal(1, count_text("reflex: unit 1 leaves square"))
      assert.are.equal(2, ability_calls())
      assert.is_truthy(state_text:find("reflex=1,unsquare", 1, true))
      assert.is_nil(lines_text():find("tick ERR", 1, true))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("keeps the square while cavalry is at 300 m", function()
    install()
    local ok, err = pcall(function()
      tick()
      cavalry.state.x = 100
      tick()
      assert.are.equal(1, ability_calls())
      cavalry.state.x = 300
      tick()
      tick()
      tick()
      tick()
      assert.are.equal(0, count_text("leaves square"))
      assert.are.equal(1, ability_calls())
      assert.is_nil(state_text:find("reflex=1,unsquare", 1, true))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("a 10-man cavalry remnant at 200 m does not keep the square", function()
    install()
    local ok, err = pcall(function()
      tick()
      cavalry.state.x = 100
      tick()
      assert.are.equal(1, ability_calls())
      cavalry.state.men = 10
      cavalry.state.x = 200
      tick()
      tick()
      tick()
      assert.are.equal(0, count_text("leaves square"))
      tick()
      assert.are.equal(1, count_text("reflex: unit 1 leaves square"))
      assert.are.equal(2, ability_calls())
      assert.is_truthy(state_text:find("reflex=1,unsquare", 1, true))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("a 30-man cavalry unit at 300 m keeps the square", function()
    install()
    local ok, err = pcall(function()
      tick()
      cavalry.state.x = 100
      tick()
      assert.are.equal(1, ability_calls())
      cavalry.state.men = 30
      cavalry.state.x = 300
      tick()
      tick()
      tick()
      tick()
      assert.are.equal(0, count_text("leaves square"))
      assert.are.equal(1, ability_calls())
      assert.is_nil(state_text:find("reflex=1,unsquare", 1, true))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("a routing 40-man cavalry unit does not keep the square", function()
    install()
    local ok, err = pcall(function()
      tick()
      cavalry.state.x = 100
      tick()
      assert.are.equal(1, ability_calls())
      cavalry.state.men = 40
      cavalry.state.routing = true
      cavalry.state.x = 200
      tick()
      tick()
      tick()
      assert.are.equal(0, count_text("leaves square"))
      tick()
      assert.are.equal(1, count_text("reflex: unit 1 leaves square"))
      assert.are.equal(2, ability_calls())
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("a shattered 40-man cavalry unit does not keep the square", function()
    install()
    local ok, err = pcall(function()
      tick()
      cavalry.state.x = 100
      tick()
      assert.are.equal(1, ability_calls())
      cavalry.state.men = 40
      cavalry.state.shattered = true
      cavalry.state.x = 200
      tick()
      tick()
      tick()
      assert.are.equal(0, count_text("leaves square"))
      tick()
      assert.are.equal(1, count_text("reflex: unit 1 leaves square"))
      assert.are.equal(2, ability_calls())
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("leaves square after cavalry stays at 400 m for 4 ticks", function()
    install()
    local ok, err = pcall(function()
      tick()
      cavalry.state.x = 100
      tick()
      assert.are.equal(1, ability_calls())
      cavalry.state.x = 400
      tick()
      tick()
      tick()
      assert.are.equal(0, count_text("leaves square"))
      tick()
      assert.are.equal(1, count_text("reflex: unit 1 leaves square"))
      assert.are.equal(2, ability_calls())
      assert.is_truthy(state_text:find("reflex=1,unsquare", 1, true))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("does not leave square again until the cooldown has passed", function()
    install()
    twllm_test_square_settings({ release_ticks = 1 })
    local ok, err = pcall(function()
      tick()
      cavalry.state.x = 100
      tick()
      cavalry.state.x = 400
      tick()
      assert.are.equal(1, count_text("leaves square"))
      cavalry.state.x = 100
      tick()
      assert.are.equal(3, ability_calls())
      cavalry.state.x = 400
      tick()
      assert.are.equal(1, count_text("leaves square"))
      tick()
      assert.are.equal(2, count_text("leaves square"))
      assert.are.equal(4, ability_calls())
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("a general-formed square stays while cavalry is within release distance", function()
    install()
    local ok, err = pcall(function()
      tick()
      orders_text = "seq=1\nunit=1\naction=ability\nname=square_formation\nend\n"
      cavalry.state.x = 80
      tick()
      assert.are.equal(1, ability_calls())
      assert.are.equal("square_formation", seen.ability)
      assert.are.equal(0, count_text("reflex: unit 1 square"))
      cavalry.state.x = 350
      tick()
      tick()
      tick()
      tick()
      assert.are.equal(0, count_text("leaves square"))
      assert.are.equal(1, ability_calls())
      assert.is_nil(lines_text():find("tick ERR", 1, true))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("a general-formed square is left once cavalry is gone for the release ticks", function()
    install()
    local ok, err = pcall(function()
      tick()
      orders_text = "seq=1\nunit=1\naction=ability\nname=square_formation\nend\n"
      cavalry.state.x = 80
      tick()
      assert.are.equal(1, ability_calls())
      assert.are.equal(0, count_text("reflex: unit 1 square"))
      cavalry.state.x = 351
      tick()
      tick()
      tick()
      assert.are.equal(0, count_text("leaves square"))
      tick()
      assert.are.equal(1, count_text("reflex: unit 1 leaves square"))
      assert.are.equal(2, ability_calls())
      assert.is_truthy(state_text:find("reflex=1,unsquare", 1, true))
      assert.is_nil(lines_text():find("tick ERR", 1, true))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("a move cancels the reflex square until the cooldown, then it can form again", function()
    install()
    local ok, err = pcall(function()
      tick()
      cavalry.state.x = 100
      tick()
      assert.are.equal(1, seen.created)
      orders_text = "seq=4\nunit=1\nx=10\nz=0\nrun=0\nend\n"
      cavalry.state.x = 300
      tick()
      assert.are.equal(1, count_text("unit 1 leaves square for move"))
      assert.are.equal(0, count_text("reflex: unit 1 leaves square"))
      cavalry.state.x = 50
      tick()
      tick()
      assert.are.equal(1, count_text("reflex: unit 1 square"))
      assert.are.equal(2, ability_calls())
      cavalry.state.x = 400
      tick()
      cavalry.state.x = 80
      tick()
      assert.are.equal(2, count_text("reflex: unit 1 square"))
      assert.are.equal(3, ability_calls())
      assert.are.equal(1, seen.created)
      assert.is_truthy(lines_text():find("order seq=4 applied", 1, true))
      assert.is_nil(lines_text():find("tick ERR", 1, true))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  local function calls_after(mark)
    local later = {}
    for i = mark + 1, #calls do
      later[#later + 1] = calls[i]
    end
    return later
  end

  it("a reflex square leaves on a move, then the move runs", function()
    install()
    local ok, err = pcall(function()
      tick()
      cavalry.state.x = 100
      tick()
      assert.are.equal(1, ability_calls())
      local mark = #calls
      orders_text = "seq=4\nunit=1\nx=10\nz=0\nrun=0\nend\n"
      tick()
      assert.are.same({ "perform_special_ability" }, calls_after(mark))
      assert.are.equal("square_formation", seen.ability)
      assert.are.equal(1, count_text("unit 1 leaves square for move"))
      assert.is_nil(lines_text():find("order seq=4 applied", 1, true))
      tick()
      assert.are.same({ "perform_special_ability", "goto_location" }, calls_after(mark))
      assert.is_truthy(lines_text():find("order seq=4 applied", 1, true))
      assert.is_nil(lines_text():find("tick ERR", 1, true))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("a general square leaves on an attack, then the attack runs", function()
    install()
    local ok, err = pcall(function()
      tick()
      orders_text = "seq=1\nunit=1\naction=ability\nname=square_formation\nend\n"
      tick()
      assert.are.equal(1, ability_calls())
      local mark = #calls
      orders_text = "seq=2\nunit=1\naction=attack\ntarget=1\nrun=1\nend\n"
      tick()
      assert.are.same({ "perform_special_ability" }, calls_after(mark))
      assert.are.equal("square_formation", seen.ability)
      assert.are.equal(1, count_text("unit 1 leaves square for attack"))
      assert.is_nil(lines_text():find("order seq=2 applied", 1, true))
      tick()
      assert.are.same({ "perform_special_ability", "attack_unit" }, calls_after(mark))
      assert.is_truthy(lines_text():find("order seq=2 applied", 1, true))
      assert.is_nil(lines_text():find("tick ERR", 1, true))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("a move on a unit that is not in square does not toggle square", function()
    install()
    local ok, err = pcall(function()
      tick()
      local mark = #calls
      orders_text = "seq=1\nunit=1\nx=10\nz=0\nrun=0\nend\n"
      tick()
      assert.are.same({ "add_units", "take_control", "goto_location" }, calls_after(mark))
      assert.are.equal(0, ability_calls())
      assert.are.equal(0, count_text("leaves square for"))
      assert.is_truthy(lines_text():find("order seq=1 applied", 1, true))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("a halt on a squared unit waits until the next tick", function()
    install()
    local ok, err = pcall(function()
      tick()
      orders_text = "seq=1\nunit=1\naction=ability\nname=square_formation\nend\n"
      tick()
      local mark = #calls
      orders_text = "seq=2\nunit=1\naction=halt\nend\n"
      tick()
      assert.are.same({ "perform_special_ability" }, calls_after(mark))
      assert.are.equal(1, count_text("unit 1 leaves square for halt"))
      tick()
      assert.are.same({ "perform_special_ability", "halt", "goto_location" }, calls_after(mark))
      assert.is_truthy(lines_text():find("order seq=2 applied", 1, true))
      assert.is_nil(lines_text():find("tick ERR", 1, true))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("a newer move replaces the held order after leaving square", function()
    install()
    local ok, err = pcall(function()
      tick()
      orders_text = "seq=1\nunit=1\naction=ability\nname=square_formation\nend\n"
      tick()
      local mark = #calls
      orders_text = "seq=2\no=action=move;unit=1;x=10.0;z=0.0;run=0\n"
        .. "o=action=move;unit=1;x=20.0;z=0.0;run=0\nend\n"
      tick()
      assert.are.same({ "perform_special_ability" }, calls_after(mark))
      assert.are.equal(1, count_text("unit 1 leaves square for move"))
      tick()
      assert.are.same({ "perform_special_ability", "goto_location" }, calls_after(mark))
      assert.is_nil(lines_text():find("order seq=2/1 applied", 1, true))
      assert.is_truthy(lines_text():find("order seq=2/2 applied", 1, true))
      assert.is_nil(lines_text():find("tick ERR", 1, true))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("release clears a held order after leaving square", function()
    install()
    local ok, err = pcall(function()
      tick()
      orders_text = "seq=1\nunit=1\naction=ability\nname=square_formation\nend\n"
      tick()
      orders_text = "seq=2\nunit=1\nx=10\nz=0\nrun=0\nend\n"
      tick()
      assert.are.equal(1, count_text("unit 1 leaves square for move"))
      local mark = #calls
      orders_text = "seq=3\nunit=1\naction=release\nend\n"
      tick()
      assert.are.same({ "release_control" }, calls_after(mark))
      assert.is_nil(lines_text():find("order seq=2 applied", 1, true))
      assert.is_truthy(lines_text():find("order seq=3 applied: released unit 1", 1, true))
      tick()
      assert.are.same({ "release_control" }, calls_after(mark))
      assert.is_nil(lines_text():find("tick ERR", 1, true))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("fire at will does not drop a held move after leaving square", function()
    install()
    local ok, err = pcall(function()
      tick()
      orders_text = "seq=1\nunit=1\naction=ability\nname=square_formation\nend\n"
      tick()
      local mark = #calls
      orders_text = "seq=2\no=action=move;unit=1;x=10.0;z=0.0;run=0\n"
        .. "o=action=fire_at_will;unit=1;on=0\nend\n"
      tick()
      assert.are.same({ "perform_special_ability", "fire_at_will" }, calls_after(mark))
      tick()
      assert.are.same(
        { "perform_special_ability", "fire_at_will", "goto_location" },
        calls_after(mark))
      assert.is_truthy(lines_text():find("order seq=2/1 applied", 1, true))
      assert.is_truthy(lines_text():find("order seq=2/2 applied", 1, true))
      assert.is_nil(lines_text():find("tick ERR", 1, true))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("a square_formation order on a unit already in square toggles once", function()
    install()
    local ok, err = pcall(function()
      tick()
      orders_text = "seq=1\nunit=1\naction=ability\nname=square_formation\nend\n"
      tick()
      assert.are.equal(1, ability_calls())
      local mark = #calls
      orders_text = "seq=2\nunit=1\naction=ability\nname=square_formation\nend\n"
      tick()
      assert.are.same({ "perform_special_ability" }, calls_after(mark))
      assert.are.equal(2, ability_calls())
      assert.are.equal(0, count_text("leaves square for"))
      assert.is_truthy(lines_text():find("order seq=2 applied", 1, true))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("after a move leaves square, the reflex does not square again during cooldown", function()
    install()
    local ok, err = pcall(function()
      tick()
      cavalry.state.x = 100
      tick()
      assert.are.equal(1, count_text("reflex: unit 1 square"))
      orders_text = "seq=4\nunit=1\nx=10\nz=0\nrun=0\nend\n"
      cavalry.state.x = 80
      tick()
      assert.are.equal(1, count_text("unit 1 leaves square for move"))
      assert.are.equal(1, count_text("reflex: unit 1 square"))
      assert.are.equal(2, ability_calls())
      cavalry.state.x = 60
      tick()
      cavalry.state.x = 40
      tick()
      assert.are.equal(1, count_text("reflex: unit 1 square"))
      assert.are.equal(2, ability_calls())
      -- Still at 40 m, outside melee. This tick is the cooldown ending.
      tick()
      assert.are.equal(2, count_text("reflex: unit 1 square"))
      assert.are.equal(3, ability_calls())
      assert.is_nil(lines_text():find("tick ERR", 1, true))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("a square the general ordered is eligible again after he orders square again", function()
    install()
    local ok, err = pcall(function()
      tick()
      orders_text = "seq=1\nunit=1\naction=ability\nname=square_formation\nend\n"
      tick()
      assert.are.equal(1, ability_calls())
      assert.are.equal(0, count_text("reflex: unit 1 square"))
      orders_text = "seq=2\nunit=1\naction=ability\nname=square_formation\nend\n"
      cavalry.state.x = 80
      tick()
      assert.are.equal(1, count_text("reflex: unit 1 square"))
      assert.are.equal(3, ability_calls())
      assert.is_nil(lines_text():find("tick ERR", 1, true))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("a move, attack or halt hands a general's square back to the reflex", function()
    install()
    local ok, err = pcall(function()
      local samples = {
        "seq=2\nunit=1\nx=10\nz=0\nrun=0\nend\n",
        "seq=2\nunit=1\naction=attack\ntarget=1\nrun=1\nend\n",
        "seq=2\nunit=1\naction=halt\nend\n",
      }
      for n = 1, #samples do
        local sample = samples[n]
        twllm_test_reset()
        calls = {}
        seen = {}
        infantry.state.x = 0
        cavalry.state.x = 200
        orders_text = nil
        tick()
        orders_text = "seq=1\nunit=1\naction=ability\nname=square_formation\nend\n"
        tick()
        orders_text = sample
        cavalry.state.x = 300
        tick()
        assert.are.equal(2, ability_calls())
        assert.are.equal(0, count_text("reflex: unit 1 square"))
        cavalry.state.x = 70
        tick()
        assert.are.equal(1, count_text("reflex: unit 1 square"))
        assert.are.equal(3, ability_calls())
        assert.are.equal(1, seen.created)
        assert.is_nil(lines_text():find("tick ERR", 1, true))
      end
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("reflex_square=0 turns the reflex off until reflex_square=1", function()
    install()
    local ok, err = pcall(function()
      tick()
      orders_text = "seq=1\nreflex_square=0\nend\n"
      cavalry.state.x = 80
      tick()
      assert.are.equal(0, ability_calls())
      assert.are.equal(1, count_text("reflex square=0"))
      orders_text = "seq=2\nreflex_square=1\nend\n"
      cavalry.state.x = 60
      tick()
      assert.are.equal(1, ability_calls())
      assert.are.equal(1, count_text("reflex square=1"))
      assert.are.equal(1, count_text("reflex: unit 1 square"))
      assert.is_truthy(state_text:find("reflex=1,square", 1, true))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("forms square when is_shattered is missing and is_routing errors", function()
    install()
    local ok, err = pcall(function()
      infantry.is_shattered = nil
      cavalry.is_shattered = nil
      infantry.is_routing = function() error("missing") end
      cavalry.is_routing = function() error("missing") end
      tick()
      cavalry.state.x = 100
      tick()
      assert.are.equal(1, ability_calls())
      assert.are.equal(1, count_text("reflex: unit 1 square"))
      assert.is_nil(lines_text():find("tick ERR", 1, true))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("does not form square for infantry that is shattered", function()
    install()
    local ok, err = pcall(function()
      infantry.state.shattered = true
      tick()
      cavalry.state.x = 100
      tick()
      assert.are.equal(0, ability_calls())
      assert.are.equal(0, count_text("reflex: unit 1 square"))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("reflex_closing_m=0 forms square when the gap shrinks by less than 15 m", function()
    install()
    local ok, err = pcall(function()
      cavalry.state.x = 110
      orders_text = "seq=1\nreflex_closing_m=0\nend\n"
      tick()
      assert.are.equal(1, count_text("reflex closing=0"))
      assert.are.equal(0, ability_calls())
      cavalry.state.x = 109
      tick()
      assert.are.equal(1, ability_calls())
      assert.are.equal(1, count_text(
        "reflex: unit 1 square (cav a1.1.1 at 109 m, closing 1 m)"))
      assert.is_nil(lines_text():find("tick ERR", 1, true))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("reflex_release_m=50 leaves square while cavalry is still inside 200 m", function()
    install()
    local ok, err = pcall(function()
      cavalry.state.x = 112
      orders_text = "seq=1\nreflex_closing_m=0\nend\n"
      tick()
      assert.are.equal(1, count_text("reflex closing=0"))
      assert.are.equal(0, ability_calls())
      tick()
      assert.are.equal(1, ability_calls())
      assert.are.equal(1, count_text(
        "reflex: unit 1 square (cav a1.1.1 at 112 m, closing 0 m)"))
      orders_text = "seq=2\nreflex_release_m=50\nend\n"
      tick()
      assert.are.equal(1, count_text("reflex release=50"))
      assert.are.equal(0, count_text("leaves square"))
      tick()
      tick()
      tick()
      assert.are.equal(1, count_text("reflex: unit 1 leaves square"))
      assert.is_truthy(state_text:find("reflex=1,unsquare", 1, true))
      orders_text = "seq=3\nreflex_release_m=200\nend\n"
      tick()
      assert.are.equal(1, count_text("reflex release=200"))
      assert.are.equal(3, ability_calls())
      assert.is_truthy(state_text:find("reflex=1,square", 1, true))
      tick()
      tick()
      assert.are.equal(1, count_text("leaves square"))
      assert.is_nil(lines_text():find("tick ERR", 1, true))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  local function count_script(results)
    local n = 0
    local function units_of(unit)
      return {
        count = function()
          n = n + 1
          local value = results[n]
          if value == nil then return 1 end
          return value
        end,
        item = function(_, index)
          if index == 1 then return unit end
          return nil
        end,
      }
    end
    local function side(unit)
      return {
        armies = function()
          return collection({ { units = function() return units_of(unit) end } })
        end,
      }
    end
    _G.battle = {
      alliances = function()
        return collection({ side(cavalry), side(infantry) })
      end,
    }
  end

  it("skips the reflex when the unit count is not a number", function()
    install()
    local ok, err = pcall(function()
      -- Tick 1: refresh counts fail, then the state write falls back.
      -- Tick 2: refresh counts succeed; reflexes and state use the roster.
      count_script({ "nope", "nope", 1, 1, 1, 1 })
      tick()
      assert.are.equal(1, count_text("reflex: skipped, unit count unreadable"))
      assert.is_nil(lines_text():find("readable again", 1, true))
      assert.is_nil(lines_text():find("tick ERR", 1, true))
      assert.are.equal(0, ability_calls())
      assert.are.equal(1, state_writes)
      tick()
      assert.are.equal(1, count_text("reflex: skipped, unit count unreadable"))
      assert.are.equal(1, count_text("reflex: unit count readable again"))
      assert.is_nil(lines_text():find("tick ERR", 1, true))
      assert.are.equal(2, state_writes)
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("logs when the unit count is still unreadable on the next tick", function()
    install()
    local ok, err = pcall(function()
      count_script({ "nope", "nope", 1, 1, "nope", "nope", 1, 1 })
      tick()
      tick()
      assert.are.equal(1, count_text("reflex: skipped, unit count unreadable"))
      assert.are.equal(1, count_text("reflex: unit count still unreadable"))
      assert.is_nil(lines_text():find("readable again", 1, true))
      assert.is_nil(lines_text():find("tick ERR", 1, true))
      assert.are.equal(0, ability_calls())
      assert.are.equal(2, state_writes)
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("logs a throwing ability and skips the state write on that tick", function()
    install()
    local ok, err = pcall(function()
      tick()
      fault.message = "no square"
      cavalry.state.x = 100
      tick()
      assert.are.equal(1, ability_calls())
      assert.are.equal(1, count_text("reflex: unit 1 square FAILED (1 of 5):"))
      assert.is_truthy(lines_text():find("no square", 1, true))
      assert.are.equal(1, count_text("tick 2 skipped after a refused ability"))
      assert.is_nil(lines_text():find("tick ERR", 1, true))
      assert.are.equal(1, state_writes)
      cavalry.state.x = 70
      tick()
      assert.are.equal(1, ability_calls())
      assert.are.equal(1, count_text("square FAILED"))
      assert.is_nil(lines_text():find("tick ERR", 1, true))
      assert.are.equal(2, state_writes)
      assert.is_truthy(lines_text():find("tick 3 state written", 1, true))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("a failing square call stops later reflex calls and skips write_state", function()
    install()
    local second = live_unit("inf", 0, 10)
    infantry.bearing = function() return 180 end
    second.bearing = function() return 180 end
    -- 140 m is outside the 120 m infantry block, and inside the 150 m face range.
    local enemy_inf = live_unit("inf", 140, 0)
    enemy_inf.bearing = function() return 0 end
    foes[2] = enemy_inf
    local our_units = { infantry, second }
    local function face_calls()
      local n = 0
      for _, name in ipairs(calls) do
        if name == "goto_location_angle_width" then n = n + 1 end
      end
      return n
    end
    _G.battle = {
      alliances = function()
        return collection({
          { armies = function()
            return collection({ { units = function() return collection(foes) end } })
          end },
          { armies = function()
            return collection({
              {
                units = function() return collection(our_units) end,
                create_unit_controller = function()
                  return {
                    add_units = function() calls[#calls + 1] = "add_units" end,
                    take_control = function() calls[#calls + 1] = "take_control" end,
                    goto_location = function() calls[#calls + 1] = "goto_location" end,
                    goto_location_angle_width = function()
                      calls[#calls + 1] = "goto_location_angle_width"
                    end,
                    perform_special_ability = function(_, name)
                      calls[#calls + 1] = "perform_special_ability"
                      seen.ability = name
                      if fault.message then error(fault.message, 0) end
                    end,
                  }
                end,
              },
            })
          end },
        })
      end,
    }
    local ok, err = pcall(function()
      tick()
      assert.are.equal(1, state_writes)
      fault.message = "no square"
      cavalry.state.x = 100
      tick()
      assert.are.equal(1, ability_calls())
      assert.are.equal(0, face_calls())
      assert.are.equal(1, count_text("reflex: unit 1 square FAILED (1 of 5):"))
      assert.are.equal(0, count_text("reflex: unit 2 square"))
      assert.are.equal(0, count_text("reflex: unit 1 face"))
      assert.are.equal(0, count_text("reflex: unit 2 face"))
      assert.are.equal(1, count_text("tick 2 skipped after a refused ability"))
      assert.are.equal(1, state_writes)
      assert.is_nil(lines_text():find("tick 2 state written", 1, true))
      fault.message = nil
      tick()
      assert.are.equal(2, state_writes)
      assert.is_truthy(lines_text():find("tick 3 state written", 1, true))
      assert.is_true(face_calls() > 0)
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("retries a failed form toggle after 3 ticks", function()
    install()
    local ok, err = pcall(function()
      tick()
      fault.message = "no square"
      cavalry.state.x = 100
      tick()
      assert.are.equal(1, ability_calls())
      assert.are.equal(1, count_text("square FAILED (1 of 5)"))
      assert.are.equal(0, count_text("reflex: unit 1 square ("))
      cavalry.state.x = 80
      tick()
      cavalry.state.x = 60
      tick()
      assert.are.equal(1, ability_calls())
      fault.message = nil
      cavalry.state.x = 40
      tick()
      assert.are.equal(2, ability_calls())
      assert.are.equal(1, count_text("reflex: unit 1 square (cav a1.1.1 at 40 m"))
      assert.is_truthy(state_text:find("reflex=1,square", 1, true))
      assert.is_nil(lines_text():find("tick ERR", 1, true))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("retries a failed leave toggle after 3 ticks and stays in square until then", function()
    install()
    local ok, err = pcall(function()
      tick()
      cavalry.state.x = 100
      tick()
      assert.are.equal(1, ability_calls())
      cavalry.state.x = 400
      tick()
      tick()
      tick()
      fault.message = "busy"
      tick()
      assert.are.equal(2, ability_calls())
      assert.are.equal(1, count_text("square FAILED (1 of 5)"))
      assert.are.equal(0, count_text("leaves square"))
      assert.are.equal(1, count_text("tick 6 skipped after a refused ability"))
      assert.is_nil(state_text:find("reflex=1,unsquare", 1, true))
      tick()
      tick()
      assert.are.equal(2, ability_calls())
      assert.are.equal(0, count_text("leaves square"))
      fault.message = nil
      tick()
      assert.are.equal(3, ability_calls())
      assert.are.equal(1, count_text("reflex: unit 1 leaves square"))
      assert.is_truthy(state_text:find("reflex=1,unsquare", 1, true))
      assert.is_nil(lines_text():find("tick ERR", 1, true))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("gives up after 5 failures in a row and logs once", function()
    install()
    local ok, err = pcall(function()
      tick()
      fault.message = "no square"
      cavalry.state.x = 100
      tick()
      -- Each retry stays outside melee, so a failure is a refused square.
      local x = 100
      for _ = 1, 4 do
        tick()
        tick()
        x = x - 15
        cavalry.state.x = x
        tick()
      end
      assert.are.equal(5, ability_calls())
      assert.are.equal(1, count_text("square FAILED (5 of 5)"))
      assert.are.equal(1, count_text("reflex: unit 1 square gave up"))
      tick()
      tick()
      tick()
      cavalry.state.x = 10
      tick()
      assert.are.equal(5, ability_calls())
      assert.are.equal(1, count_text("square gave up"))
      assert.is_nil(lines_text():find("tick ERR", 1, true))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("a success resets the failure count", function()
    install()
    local ok, err = pcall(function()
      tick()
      fault.message = "no square"
      cavalry.state.x = 100
      tick()
      assert.are.equal(1, count_text("square FAILED (1 of 5)"))
      tick()
      tick()
      fault.message = nil
      cavalry.state.x = 80
      tick()
      assert.are.equal(1, count_text("reflex: unit 1 square (cav a1.1.1 at 80 m"))
      cavalry.state.x = 400
      tick()
      tick()
      tick()
      tick()
      assert.are.equal(1, count_text("leaves square"))
      fault.message = "busy"
      cavalry.state.x = 100
      tick()
      assert.are.equal(2, count_text("square FAILED (1 of 5)"))
      assert.are.equal(0, count_text("square FAILED (2 of 5)"))
      assert.is_nil(lines_text():find("tick ERR", 1, true))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("does not form square when enemy infantry is at 100 m and cavalry charges", function()
    install()
    foes[2] = live_unit("inf", 100, 0)
    local ok, err = pcall(function()
      tick()
      cavalry.state.x = 100
      tick()
      assert.are.equal(0, ability_calls())
      assert.are.equal(0, count_text("reflex: unit 1 square"))
      assert.is_nil(state_text:find("reflex=", 1, true))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("forms square when enemy infantry is at 150 m and cavalry charges", function()
    install()
    foes[2] = live_unit("inf", 150, 0)
    local ok, err = pcall(function()
      tick()
      cavalry.state.x = 100
      tick()
      assert.are.equal(1, ability_calls())
      assert.are.equal(1, count_text("reflex: unit 1 square"))
      assert.is_truthy(state_text:find("reflex=1,square", 1, true))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("does not form square for a 20-man cavalry unit", function()
    install()
    cavalry.state.men = 20
    local ok, err = pcall(function()
      tick()
      cavalry.state.x = 100
      tick()
      assert.are.equal(0, ability_calls())
      assert.are.equal(0, count_text("reflex: unit 1 square"))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("forms square for a 25-man cavalry unit", function()
    install()
    cavalry.state.men = 25
    local ok, err = pcall(function()
      tick()
      cavalry.state.x = 100
      tick()
      assert.are.equal(1, ability_calls())
      assert.are.equal(1, count_text("reflex: unit 1 square"))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("leaves square when infantry is at 100 m and no cavalry is within 250 m", function()
    install()
    local enemy_inf = live_unit("inf", 400, 0)
    foes[2] = enemy_inf
    local ok, err = pcall(function()
      tick()
      cavalry.state.x = 100
      tick()
      assert.are.equal(1, ability_calls())
      cavalry.state.x = 260
      enemy_inf.state.x = 100
      tick()
      assert.are.equal(2, ability_calls())
      assert.are.equal(1, count_text("reflex: unit 1 leaves square (infantry near)"))
      assert.is_truthy(state_text:find("reflex=1,unsquare", 1, true))
      assert.is_nil(lines_text():find("tick ERR", 1, true))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("stays in square when cavalry is within 120 m even with infantry near", function()
    install()
    local enemy_inf = live_unit("inf", 400, 0)
    foes[2] = enemy_inf
    local ok, err = pcall(function()
      tick()
      cavalry.state.x = 100
      tick()
      assert.are.equal(1, ability_calls())
      enemy_inf.state.x = 100
      tick()
      tick()
      assert.are.equal(1, ability_calls())
      assert.are.equal(0, count_text("leaves square"))
      assert.is_nil(state_text:find("reflex=1,unsquare", 1, true))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("stays in square when infantry is near and cavalry is at 200 m", function()
    install()
    local enemy_inf = live_unit("inf", 400, 0)
    foes[2] = enemy_inf
    local ok, err = pcall(function()
      tick()
      cavalry.state.x = 100
      tick()
      assert.are.equal(1, ability_calls())
      cavalry.state.x = 200
      enemy_inf.state.x = 100
      tick()
      tick()
      tick()
      tick()
      assert.are.equal(1, ability_calls())
      assert.are.equal(0, count_text("leaves square"))
      assert.is_nil(state_text:find("reflex=1,unsquare", 1, true))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("forms square for cavalry at 50 m that is not closing, even with infantry at 100 m", function()
    install()
    cavalry.state.x = 50
    foes[2] = live_unit("inf", 100, 0)
    local ok, err = pcall(function()
      tick()
      tick()
      assert.are.equal(1, ability_calls())
      assert.are.equal(1, count_text(
        "reflex: unit 1 square (cav a1.1.1 at 50 m, closing 0 m)"))
      assert.is_truthy(state_text:find("reflex=1,square", 1, true))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("does not form square for cavalry at 100 m that is not closing with infantry at 100 m", function()
    install()
    cavalry.state.x = 100
    foes[2] = live_unit("inf", 100, 0)
    local ok, err = pcall(function()
      tick()
      tick()
      assert.are.equal(0, ability_calls())
      assert.are.equal(0, count_text("reflex: unit 1 square"))
      assert.is_nil(state_text:find("reflex=", 1, true))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("skips a unit for the rest of the battle after the game refuses square", function()
    install()
    local ok, err = pcall(function()
      tick()
      fault.message = "unit '1' does not support this special ability"
      cavalry.state.x = 100
      tick()
      assert.are.equal(1, ability_calls())
      assert.are.equal(1, count_text("reflex: unit 1 square refused"))
      cavalry.state.x = 70
      tick()
      tick()
      tick()
      cavalry.state.x = 40
      tick()
      assert.are.equal(1, ability_calls())
      assert.are.equal(0, count_text("reflex: unit 1 square ("))
      assert.is_nil(lines_text():find("tick ERR", 1, true))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("does not form square when cavalry at 50 m is closing and infantry is 10 m away", function()
    install()
    cavalry.state.x = 80
    foes[2] = live_unit("inf", 10, 0)
    local ok, err = pcall(function()
      tick()
      cavalry.state.x = 50
      tick()
      assert.are.equal(0, ability_calls())
      assert.are.equal(0, count_text("reflex: unit 1 square"))
      assert.is_nil(state_text:find("reflex=", 1, true))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("forms square when cavalry at 50 m is closing and infantry is 80 m away", function()
    install()
    cavalry.state.x = 80
    foes[2] = live_unit("inf", 80, 0)
    local ok, err = pcall(function()
      tick()
      cavalry.state.x = 50
      tick()
      assert.are.equal(1, ability_calls())
      assert.are.equal("square_formation", seen.ability)
      assert.are.equal(1, count_text(
        "reflex: unit 1 square (cav a1.1.1 at 50 m, closing 30 m)"))
      assert.is_truthy(state_text:find("reflex=1,square", 1, true))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("does not form square when the cavalry itself is at 30 m", function()
    install()
    cavalry.state.x = 30
    local ok, err = pcall(function()
      tick()
      tick()
      assert.are.equal(0, ability_calls())
      assert.are.equal(0, count_text("reflex: unit 1 square"))
      assert.is_nil(state_text:find("reflex=", 1, true))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("reads square=3,5,6,7 and logs the list", function()
    install()
    square_units_text = "square=3,5,6,7\n"
    local ok, err = pcall(function()
      assert.is_true(twllm_read_square_units())
      assert.are.equal(1, count_text("square units: 3,5,6,7"))
      assert.is_true(twllm_read_square_units())
      assert.are.equal(1, count_text("square units: 3,5,6,7"))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("reads square= as nobody may form square", function()
    install()
    square_units_text = "square=\n"
    local ok, err = pcall(function()
      assert.is_true(twllm_read_square_units())
      assert.are.equal(1, count_text("square units: "))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("a missing or garbled square-units file does not error", function()
    install()
    local ok, err = pcall(function()
      assert.is_false(twllm_read_square_units())
      square_units_text = "not a list\n"
      assert.is_false(twllm_read_square_units())
      square_units_text = "square=3,abc\n"
      assert.is_false(twllm_read_square_units())
      assert.is_nil(lines_text():find("tick ERR", 1, true))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("skips a unit that is not on the square list", function()
    install()
    square_units_text = "square=\n"
    cavalry.state.x = 135
    local ok, err = pcall(function()
      tick()
      cavalry.state.x = 120
      tick()
      assert.are.equal(0, ability_calls())
      assert.are.equal(0, count_text("reflex: unit 1 square"))
      assert.are.equal(1, count_text("square units: "))
      assert.is_nil(lines_text():find("square units: unknown", 1, true))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("still forms square when the unit is on the list", function()
    install()
    square_units_text = "square=1\n"
    cavalry.state.x = 135
    local ok, err = pcall(function()
      tick()
      cavalry.state.x = 120
      tick()
      assert.are.equal(1, ability_calls())
      assert.are.equal(1, count_text(
        "reflex: unit 1 square (cav a1.1.1 at 120 m, closing 15 m)"))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("logs square units unknown once when the file was never read", function()
    install()
    local ok, err = pcall(function()
      tick()
      tick()
      assert.are.equal(1, count_text("square units: unknown"))
    end)
    restore()
    if not ok then error(err, 0) end
  end)
end)
