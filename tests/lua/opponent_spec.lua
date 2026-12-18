-- On Lua 5.1, busted gives this file its own environment. dofile runs the battle
-- script in the real global table, so the flag and the stand-ins the script
-- reads (battle, TWLLM_OPPONENT) have to be set there.
_G.TWLLM_TEST = true
_G.TWLLM_OPPONENT = nil
dofile("game/napoleon/lodi_battle.battle_script")

describe("opponent position log", function()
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

  local function install()
    twllm_test_reset()
    local french = { unit(0, 450, 24), unit(250, 380, 60) }
    local ours = { unit(0, -450, 80) }
    local alliances = collection({
      { armies = function() return collection({ army(french) }) end },
      { armies = function() return collection({ army(ours) }) end },
    })
    _G.battle = { alliances = function() return alliances end }
  end

  local function text()
    return table.concat(twllm_test_lines(), "\n")
  end

  before_each(function()
    saved_battle = _G.battle
  end)

  after_each(function()
    _G.battle = saved_battle
    _G.TWLLM_OPPONENT = nil
  end)

  it("stays quiet when the battle file does not ask", function()
    install()
    _G.TWLLM_OPPONENT = nil
    twllm_start_opponent()
    assert.is_not_nil(text():find("opponent: off", 1, true))
    assert.is_nil(text():find("opponent: positions", 1, true))
    assert.is_nil(text():find("planner", 1, true))
  end)

  it("stays quiet when the battle file says none", function()
    install()
    _G.TWLLM_OPPONENT = "none"
    twllm_start_opponent()
    assert.is_not_nil(text():find("opponent: off", 1, true))
    assert.is_nil(text():find("positions", 1, true))
  end)

  it("logs positions when the battle file asks, and does not call a planner", function()
    install()
    _G.TWLLM_OPPONENT = "ai"
    twllm_start_opponent()
    assert.is_not_nil(text():find("opponent: ai", 1, true))
    assert.is_not_nil(text():find("opponent: positions 1=(0.0,450.0) 2=(250.0,380.0)", 1, true))
    assert.is_nil(text():find("planner", 1, true))
    assert.is_nil(text():find("attack", 1, true))
  end)

  it("logs positions again on an early tick, and skips the tick when logging is off", function()
    install()
    _G.TWLLM_OPPONENT = "ai"
    twllm_log_opponent_positions()
    assert.is_not_nil(text():find("opponent: positions 1=(0.0,450.0) 2=(250.0,380.0)", 1, true))
    twllm_test_clear_lines()
    _G.TWLLM_OPPONENT = "none"
    twllm_log_opponent_positions()
    assert.are.equal("", text())
  end)
end)
