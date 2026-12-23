-- Group-move parser and handler. TWLLM_TEST and battle stand-ins go on _G:
-- Lua 5.1 busted isolates this file, and dofile runs in the real global table.
_G.TWLLM_TEST = true
dofile("game/napoleon/lodi_battle.battle_script")

describe("twllm_parse_units", function()
  it("parses a good comma list", function()
    local ids, reason = twllm_parse_units("3,4,5,6")
    assert.is_nil(reason)
    assert.are.same({ 3, 4, 5, 6 }, ids)
  end)

  it("rejects an empty list", function()
    local ids, reason = twllm_parse_units("")
    assert.is_nil(ids)
    assert.are.equal("missing units", reason)
    local missing, missing_reason = twllm_parse_units(nil)
    assert.is_nil(missing)
    assert.are.equal("missing units", missing_reason)
  end)

  it("rejects garbage", function()
    local ids, reason = twllm_parse_units("3,foo,5")
    assert.is_nil(ids)
    assert.are.equal("bad units", reason)
    local one, one_reason = twllm_parse_units("3")
    assert.is_nil(one)
    assert.are.equal("bad units", one_reason)
  end)

  it("rejects duplicates", function()
    local ids, reason = twllm_parse_units("3,4,3")
    assert.is_nil(ids)
    assert.are.equal("duplicate units", reason)
  end)
end)

describe("group_move parse", function()
  it("parses a single-order group_move file", function()
    local batch, reason = twllm_parse_orders(table.concat({
      "seq=9",
      "action=group_move",
      "units=3,5,6,7",
      "x=0",
      "z=-210",
      "angle=0",
      "width=280",
      "run=0",
      "end",
    }, "\n") .. "\n")
    assert.is_nil(reason)
    local order = batch.orders[1]
    assert.are.equal("group_move", order.action)
    assert.are.same({ 3, 5, 6, 7 }, order.units)
    assert.are.equal("3,5,6,7", order.units_text)
    assert.are.equal(0, order.x)
    assert.are.equal(-210, order.z)
    assert.are.equal(0, order.angle)
    assert.are.equal(280, order.width)
    assert.is_false(order.run)
  end)

  it("rejects a bad units= line in a batch and keeps the next order", function()
    local batch, reason = twllm_parse_orders(table.concat({
      "seq=4",
      "o=action=group_move;units=3,3;x=0;z=0;angle=0;width=80;run=0",
      "o=action=halt;unit=1",
      "end",
    }, "\n") .. "\n")
    assert.is_nil(reason)
    assert.are.equal(1, #batch.skipped)
    assert.are.equal("duplicate units", batch.skipped[1].reason)
    assert.are.equal("halt", batch.orders[1].action)
  end)
end)

describe("group_move handler", function()
  local real_open
  local orders_text
  local saved_battle
  local saved_vector
  local calls
  local created
  local added
  local released
  local seen

  local function collection(items)
    return {
      count = function() return #items end,
      item = function(_, index) return items[index] end,
    }
  end

  local function unit_at(x, z)
    return {
      position = function()
        return {
          get_x = function() return x end,
          get_z = function() return z end,
        }
      end,
      is_cavalry = function() return false end,
      is_infantry = function() return true end,
      is_artillery = function() return false end,
      number_of_men_alive = function() return 100 end,
      initial_number_of_men = function() return 100 end,
    }
  end

  local function make_controller()
    created = created + 1
    local id = created
    return {
      add_units = function(_, unit)
        calls[#calls + 1] = "add_units"
        added[#added + 1] = unit
      end,
      take_control = function()
        calls[#calls + 1] = "take_control"
      end,
      release_control = function()
        calls[#calls + 1] = "release_control"
        released[#released + 1] = id
      end,
      goto_location = function()
        calls[#calls + 1] = "goto_location"
      end,
      goto_location_angle_width = function(_, target, angle, width, run)
        calls[#calls + 1] = "goto_location_angle_width"
        seen.target = target
        seen.angle = angle
        seen.width = width
        seen.run = run
        seen.goto_count = (seen.goto_count or 0) + 1
      end,
    }
  end

  local function install()
    twllm_test_reset()
    calls = {}
    created = 0
    added = {}
    released = {}
    seen = {}
    local ours = {
      unit_at(-120, -360),
      unit_at(0, -320),
      unit_at(-120, -360),
      unit_at(-240, -360),
      unit_at(0, -380),
      unit_at(120, -360),
      unit_at(240, -360),
    }
    local army = {
      units = function() return collection(ours) end,
      create_unit_controller = function()
        calls[#calls + 1] = "create_unit_controller"
        return make_controller()
      end,
    }
    local other = {
      units = function() return collection({ unit_at(0, 360) }) end,
      create_unit_controller = function() return make_controller() end,
    }
    local alliance_ours = { armies = function() return collection({ army }) end }
    local alliance_other = { armies = function() return collection({ other }) end }
    saved_battle = battle
    saved_vector = battle_vector
    _G.battle = {
      alliances = function()
        return collection({ alliance_other, alliance_ours })
      end,
    }
    _G.battle_vector = {
      new = function()
        return {
          set = function(self, x, y, z)
            self.x, self.y, self.z = x, y, z
          end,
        }
      end,
    }
    real_open = io.open
    io.open = function(path, mode)
      if path == "twllm_orders.txt" then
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
        return { write = function() end, close = function() end }
      end
      return real_open(path, mode)
    end
  end

  local function restore()
    io.open = real_open
    _G.battle = saved_battle
    _G.battle_vector = saved_vector
  end

  it("builds one controller, adds every unit, and moves the group once", function()
    orders_text = "seq=1\nunit=3\naction=move\nx=-120\nz=-300\nrun=0\nend\n"
    install()
    local ok, err = pcall(function()
      twllm_tick()
      twllm_test_clear_lines()
      calls = {}
      added = {}
      released = {}
      seen = {}
      orders_text = table.concat({
        "seq=2",
        "action=group_move",
        "units=3,5,6,7",
        "x=0",
        "z=-210",
        "angle=0",
        "width=280",
        "run=0",
        "end",
      }, "\n") .. "\n"
      twllm_tick()
      assert.are.equal(1, seen.goto_count)
      assert.are.equal(0, seen.angle)
      assert.are.equal(280, seen.width)
      assert.is_false(seen.run)
      assert.are.equal(0, seen.target.x)
      assert.are.equal(-210, seen.target.z)
      assert.are.equal(4, #added)
      assert.is_truthy(released[1])
      local text = table.concat(twllm_test_lines(), "\n")
      assert.is_truthy(text:find("released unit 3 before group_move", 1, true))
      assert.is_truthy(text:find(
        "group_move units=3,5,6,7 -> (0.0, -210.0) angle=0 width=280 applied", 1, true))
      assert.is_nil(text:find("FAILED", 1, true))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("re-takes the remaining units when one leaves the group", function()
    orders_text = table.concat({
      "seq=1",
      "action=group_move",
      "units=3,5,6,7",
      "x=0",
      "z=-210",
      "angle=0",
      "width=280",
      "run=0",
      "end",
    }, "\n") .. "\n"
    install()
    local ok, err = pcall(function()
      twllm_tick()
      twllm_test_clear_lines()
      calls = {}
      added = {}
      released = {}
      orders_text = "seq=2\nunit=3\naction=move\nx=-120\nz=-300\nrun=0\nend\n"
      twllm_tick()
      local text = table.concat(twllm_test_lines(), "\n")
      assert.is_truthy(text:find("released group 3,5,6,7", 1, true))
      assert.is_truthy(text:find("regrouped 3 units after unit 3 left", 1, true))
      assert.are.equal(4, #added)
      local taken = 0
      for i = 1, #calls do
        if calls[i] == "take_control" then taken = taken + 1 end
      end
      assert.is_true(taken >= 2)
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("gives a single leftover its own controller", function()
    orders_text = table.concat({
      "seq=1",
      "action=group_move",
      "units=3,5",
      "x=0",
      "z=-210",
      "angle=0",
      "width=140",
      "run=0",
      "end",
    }, "\n") .. "\n"
    install()
    local ok, err = pcall(function()
      twllm_tick()
      twllm_test_clear_lines()
      calls = {}
      added = {}
      orders_text = "seq=2\nunit=3\naction=move\nx=-120\nz=-300\nrun=0\nend\n"
      twllm_tick()
      local text = table.concat(twllm_test_lines(), "\n")
      assert.is_truthy(text:find("regrouped 1 units after unit 3 left", 1, true))
      assert.is_truthy(text:find("took control of unit 5", 1, true))
      assert.are.equal(2, #added)
    end)
    restore()
    if not ok then error(err, 0) end
  end)
end)
