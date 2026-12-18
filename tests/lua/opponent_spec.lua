-- On Lua 5.1, busted gives this file its own environment. dofile runs the battle
-- script in the real global table, so the flag and the stand-ins the script
-- reads (battle, TWLLM_OPPONENT) have to be set there.
_G.TWLLM_TEST = true
_G.TWLLM_OPPONENT = nil
dofile("game/napoleon/lodi_battle.battle_script")

describe("active opponent", function()
  local calls
  local saved_battle

  local function unit(x, z, men)
    return {
      position = function()
        return {
          get_x = function() return x end,
          get_z = function() return z end,
        }
      end,
      number_of_men_alive = function() return men end,
    }
  end

  local function collection(items)
    return {
      count = function() return #items end,
      item = function(_, index) return items[index] end,
    }
  end

  local function army(units)
    return { units = function() return collection(units) end }
  end

  local function install(mode)
    twllm_test_reset()
    calls = {}
    local french = { unit(0, 450, 24), unit(250, 380, 60) }
    local ours = { unit(10, -320, 0), unit(0, -450, 80) }
    local alliances = collection({
      {
        armies = function() return collection({ army(french) }) end,
        create_ai_unit_planner = function()
          calls[#calls + 1] = "create"
          if mode == "fail" then error("no planner") end
          return {
            add_units = function()
              calls[#calls + 1] = "add"
              if mode == "add-fail" then error("no add") end
            end,
            attack_unit = function()
              calls[#calls + 1] = "attack"
              if mode == "attack-fail" then error("no attack") end
            end,
          }
        end,
      },
      { armies = function() return collection({ army(ours) }) end },
    })
    _G.battle = { alliances = function() return alliances end }
  end

  local function text()
    return table.concat(twllm_test_lines(), "\n")
  end

  local function count_calls(name)
    local n = 0
    for _, call in ipairs(calls) do
      if call == name then n = n + 1 end
    end
    return n
  end

  before_each(function()
    saved_battle = _G.battle
  end)

  after_each(function()
    _G.battle = saved_battle
    _G.TWLLM_OPPONENT = nil
  end)

  it("leaves the player side alone when opponent is off", function()
    install("ok")
    _G.TWLLM_OPPONENT = nil
    twllm_start_opponent()
    assert.are.equal(0, #calls)
    assert.is_not_nil(text():find("opponent: off", 1, true))
  end)

  it("hands the player alliance to the planner", function()
    install("ok")
    _G.TWLLM_OPPONENT = "ai"
    twllm_start_opponent()
    assert.are.equal("create", calls[1])
    assert.are.equal(2, count_calls("add"))
    assert.are.equal(1, count_calls("attack"))
    assert.is_not_nil(text():find("opponent: planner created", 1, true))
    -- The first of our units is dead, so the attack goes to the living one.
    assert.is_not_nil(text():find("opponent: attack unit 2=(0.0,-450.0)", 1, true))
    assert.is_not_nil(text():find("opponent: positions 1=(0.0,450.0) 2=(250.0,380.0)", 1, true))
  end)

  it("logs a failing planner and skips the attack", function()
    install("fail")
    _G.TWLLM_OPPONENT = "ai"
    twllm_start_opponent()
    assert.are.equal(1, #calls)
    assert.is_not_nil(text():find("opponent: planner FAILED", 1, true))
    assert.is_nil(text():find("opponent: attack", 1, true))
    assert.is_not_nil(text():find("opponent: positions", 1, true))
  end)

  it("logs a failing attack and does not stop", function()
    install("attack-fail")
    _G.TWLLM_OPPONENT = "ai"
    twllm_start_opponent()
    assert.is_not_nil(text():find("opponent: attack FAILED", 1, true))
    assert.is_not_nil(text():find("opponent: positions", 1, true))
  end)

  it("logs a failing add and still orders the attack", function()
    install("add-fail")
    _G.TWLLM_OPPONENT = "ai"
    twllm_start_opponent()
    assert.are.equal(2, count_calls("add"))
    assert.are.equal(1, count_calls("attack"))
    assert.is_not_nil(text():find("opponent: add unit 1 FAILED", 1, true))
  end)
end)
