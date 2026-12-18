-- On Lua 5.1, busted gives this file its own environment. dofile runs the battle
-- script in the real global table, so the flag and the stand-ins the script
-- reads (battle, battle_vector, TWLLM_OUR_ALLIANCE) have to be set there.
_G.TWLLM_TEST = true
_G.TWLLM_OUR_ALLIANCE = nil
dofile("game/napoleon/lodi_battle.battle_script")

describe("our side", function()
  local real_open = io.open
  local orders_text
  local created

  local function collection(items)
    return {
      count = function() return #items end,
      item = function(_, index) return items[index] end,
    }
  end

  local function text()
    return table.concat(twllm_test_lines(), "\n")
  end

  local function count(fragment)
    local n = 0
    for line in (text() .. "\n"):gmatch("(.-)\n") do
      if line:find(fragment, 1, true) then n = n + 1 end
    end
    return n
  end

  local function position(x, z)
    return {
      get_x = function() return x end,
      get_z = function() return z end,
    }
  end

  local function plain(x, z)
    return { position = function() return position(x, z) end }
  end

  local function live(kind, x, z)
    local state = { x = x, z = z, men = 80, kind = kind }
    return {
      state = state,
      position = function() return position(state.x, state.z) end,
      number_of_men_alive = function() return state.men end,
      is_cavalry = function() return state.kind == "cav" end,
      is_infantry = function() return state.kind == "inf" end,
      is_artillery = function() return false end,
      is_routing = function() return false end,
      is_shattered = function() return false end,
    }
  end

  local function army(units, label)
    return {
      units = function() return collection(units) end,
      create_unit_controller = function()
        created.label = label
        return {
          add_units = function() end,
          take_control = function() end,
          goto_location = function() end,
          attack_unit = function(_, target) created.target = target end,
          perform_special_ability = function() end,
        }
      end,
    }
  end

  local function install(first_units, second_units)
    twllm_test_reset()
    created = {}
    local first = { armies = function() return collection({ army(first_units, "alliance1") }) end }
    local second = { armies = function() return collection({ army(second_units, "alliance2") }) end }
    _G.battle = {
      alliances = function() return collection({ first, second }) end,
      camera = function() return { move_to = function() end } end,
    }
    _G.battle_vector = { new = function() return { set = function() end } end }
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
        return { write = function() end, close = function() end }
      end
      return real_open(path)
    end
  end

  after_each(function()
    io.open = real_open
    _G.battle = nil
    _G.battle_vector = nil
    _G.TWLLM_OUR_ALLIANCE = nil
    _G.TWLLM_OPPONENT = nil
    orders_text = nil
  end)

  it("logs both indexes and commands that alliance", function()
    local ours = plain(4, 8)
    local theirs = plain(80, -20)
    _G.TWLLM_OUR_ALLIANCE = 1
    install({ ours }, { theirs })
    orders_text = "seq=4\nunit=1\naction=move\nx=10\nz=20\nrun=0\nend\n"
    twllm_tick()
    assert.are.equal(1, count("our side: xml 0 (lua alliance 1)"))
    assert.are.equal("alliance1", created.label)
    twllm_test_clear_lines()
    _G.TWLLM_OUR_ALLIANCE = 2
    twllm_test_reset()
    install({ theirs }, { ours })
    orders_text = "seq=5\nunit=1\naction=move\nx=10\nz=20\nrun=0\nend\n"
    twllm_tick()
    assert.are.equal(1, count("our side: xml 1 (lua alliance 2)"))
    assert.are.equal("alliance2", created.label)
  end)

  it("attacks and films the army the setting names", function()
    local ours = plain(10, 30)
    local enemy = plain(80, -20)
    _G.TWLLM_OUR_ALLIANCE = 1
    install({ ours }, { enemy })
    orders_text = "seq=6\nunit=1\naction=attack\ntarget=1\nrun=0\nend\n"
    twllm_tick()
    assert.are.equal(enemy, created.target)
    assert.are.equal("alliance1", created.label)
    twllm_test_clear_lines()
    orders_text = "seq=7\nunit=1\naction=camera\nend\n"
    twllm_tick()
    assert.is_not_nil(text():find("camera on unit 1 at (10.0, 30.0)", 1, true))
  end)

  it("forms square on our infantry against their cavalry for both sides", function()
    local function charge(setting, infantry_label, cav_label)
      local infantry = live("inf", 0, 0)
      local cavalry = live("cav", 135, 0)
      _G.TWLLM_OUR_ALLIANCE = setting
      if setting == 1 then
        install({ infantry }, { cavalry })
      else
        install({ cavalry }, { infantry })
      end
      twllm_tick()
      assert.is_nil(created.label)
      cavalry.state.x = 120
      twllm_tick()
      assert.are.equal(infantry_label, created.label)
      assert.are.equal(1, count("reflex: unit 1 square (cav " .. cav_label .. " at 120 m, closing 15 m)"))
    end
    charge(1, "alliance1", "a2.1.1")
    charge(2, "alliance2", "a1.1.1")
  end)

  it("falls back to alliance 2 with one log line when the setting is missing or bad", function()
    local function fallback(value)
      _G.TWLLM_OUR_ALLIANCE = value
      install({ plain(1, 1) }, { plain(2, 2) })
      twllm_note_our_side()
      twllm_note_our_side()
      assert.are.equal(1, count("our side: missing or bad, using xml 1 (lua alliance 2)"))
      orders_text = "seq=8\nunit=1\naction=move\nx=1\nz=1\nrun=0\nend\n"
      twllm_tick()
      assert.are.equal("alliance2", created.label)
      assert.are.equal(1, count("our side: missing or bad, using xml 1 (lua alliance 2)"))
    end
    fallback(nil)
    fallback(0)
    fallback(3)
    fallback("2")
  end)
end)
