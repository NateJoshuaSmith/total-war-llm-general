-- Napoleon's Lua numbers are single precision (~7 digits). Never compare IDs or large numbers as numbers; compare text.
-- On Lua 5.1, busted gives this file its own environment. dofile runs the battle
-- script in the real global table, so the flag and the stand-ins the script
-- reads (battle, battle_vector) have to be set there.
_G.TWLLM_TEST = true
dofile("game/napoleon/lodi_battle.battle_script")

local napoleon_env = dofile("tests/lua/napoleon_env.lua")

local function read_text(path)
  local handle = assert(io.open(path, "rb"))
  local text = handle:read("*a")
  handle:close()
  return text
end

local function as_lf(text)
  return text:gsub("\r\n", "\n"):gsub("\r", "\n")
end

local function drop_key(text, key)
  local kept = {}
  for line in (as_lf(text) .. "\n"):gmatch("(.-)\n") do
    if line ~= "" and not line:match("^" .. key .. "=") then
      kept[#kept + 1] = line
    end
  end
  return table.concat(kept, "\n") .. "\n"
end

local function replace_value(text, key, value)
  local kept = {}
  for line in (as_lf(text) .. "\n"):gmatch("(.-)\n") do
    if line:match("^" .. key .. "=") then
      kept[#kept + 1] = key .. "=" .. value
    elseif line ~= "" then
      kept[#kept + 1] = line
    end
  end
  return table.concat(kept, "\n") .. "\n"
end

local function insert_before_end(text, extra)
  local normalized = as_lf(text)
  if not normalized:match("\n$") then
    normalized = normalized .. "\n"
  end
  local updated = normalized:gsub("end\n$", extra .. "\nend\n")
  return updated
end

local function assert_rejected(text)
  local order, reason = twllm_parse_orders(text)
  assert.is_nil(order)
  assert.is_not_nil(reason)
  return reason
end

local fixture = read_text("tests/fixtures/orders_example.txt")
local release_fixture = read_text("tests/fixtures/orders_release_example.txt")

describe("twllm_parse_orders", function()
  it("parses the fixture", function()
    local order, reason = twllm_parse_orders(fixture)
    assert.is_nil(reason)
    assert.are.equal(1730400000000, order.seq)
    assert.are.equal("1730400000000", order.seq_text)
    assert.are.equal(1, order.unit)
    assert.are.equal(536.0, order.x)
    assert.are.equal(363.0, order.z)
    assert.is_true(order.run)
    assert.are.equal("move", order.action)
  end)

  it("parses CRLF line endings", function()
    local order, reason = twllm_parse_orders(as_lf(fixture):gsub("\n", "\r\n"))
    assert.is_nil(reason)
    assert.are.equal(1, order.unit)
    assert.is_true(order.run)
  end)

  it("ignores an unknown key", function()
    local order, reason = twllm_parse_orders(insert_before_end(fixture, "foo=bar"))
    assert.is_nil(reason)
    assert.are.equal(1730400000000, order.seq)
    assert.are.equal(536.0, order.x)
    assert.is_true(order.run)
  end)

  it("rejects an empty string", function()
    assert.are.equal("no end line", assert_rejected(""))
  end)

  it("rejects nil", function()
    assert_rejected(nil)
  end)

  it("rejects a missing end line", function()
    local without_end = as_lf(fixture):gsub("\nend\n$", "\n")
    assert.are.equal("no end line", assert_rejected(without_end))
  end)

  it("rejects a missing seq", function()
    assert_rejected(drop_key(fixture, "seq"))
  end)

  it("rejects a missing unit", function()
    assert_rejected(drop_key(fixture, "unit"))
  end)

  it("rejects a missing x", function()
    assert_rejected(drop_key(fixture, "x"))
  end)

  it("rejects a missing z", function()
    assert_rejected(drop_key(fixture, "z"))
  end)

  it("rejects a missing run", function()
    assert_rejected(drop_key(fixture, "run"))
  end)

  it("rejects x=abc", function()
    assert_rejected(replace_value(fixture, "x", "abc"))
  end)

  it("rejects x=nan", function()
    assert_rejected(replace_value(fixture, "x", "nan"))
  end)

  it("rejects x=inf", function()
    assert_rejected(replace_value(fixture, "x", "inf"))
  end)

  it("rejects unit=0", function()
    assert_rejected(replace_value(fixture, "unit", "0"))
  end)

  it("rejects unit=1.5", function()
    assert_rejected(replace_value(fixture, "unit", "1.5"))
  end)

  it("rejects seq=-3", function()
    assert_rejected(replace_value(fixture, "seq", "-3"))
  end)

  it("rejects run=2", function()
    assert_rejected(replace_value(fixture, "run", "2"))
  end)

  it("rejects a line with no equals sign", function()
    assert_rejected(insert_before_end(fixture, "hello"))
  end)

  it("keeps seq text that a short float would round together", function()
    local function with_seq(seq)
      return "seq=" .. seq .. "\nunit=1\nx=1\nz=1\nrun=1\nend\n"
    end
    local first = twllm_parse_orders(with_seq("1793506662635"))
    local second = twllm_parse_orders(with_seq("1793506672640"))
    assert.are.equal("1793506662635", first.seq_text)
    assert.are.equal("1793506672640", second.seq_text)
    assert.is_true(first.seq_text ~= second.seq_text)
  end)

  it("parses when math.huge is missing", function()
    local restore = napoleon_env()
    local ok, err = pcall(function()
      dofile("game/napoleon/lodi_battle.battle_script")
      local order, reason = twllm_parse_orders(fixture)
      assert.is_nil(reason)
      assert.are.equal(1730400000000, order.seq)
      assert.are.equal("1730400000000", order.seq_text)
      assert.is_true(order.run)
      assert_rejected(replace_value(fixture, "x", "inf"))
      assert_rejected(replace_value(fixture, "x", "nan"))
      assert_rejected(replace_value(fixture, "unit", "1.5"))
      assert_rejected(replace_value(fixture, "seq", "-3"))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("rejects text over 4096 bytes", function()
    local text = "seq=1\nunit=1\nx=0\nz=0\nrun=1\nfoo=" .. string.rep("a", 5000) .. "\nend\n"
    assert.is_true(#text > 4096)
    assert_rejected(text)
  end)

  it("parses a release order", function()
    local order, reason = twllm_parse_orders(release_fixture)
    assert.is_nil(reason)
    assert.are.equal("release", order.action)
    assert.are.equal("1793600000000", order.seq_text)
    assert.are.equal(1, order.unit)
    assert.is_nil(order.x)
    assert.is_nil(order.z)
    assert.is_nil(order.run)
  end)

  it("ignores coordinates on a release order", function()
    local order, reason = twllm_parse_orders(
      "seq=1\nunit=1\naction=release\nx=abc\nz=nope\nrun=9\nend\n")
    assert.is_nil(reason)
    assert.are.equal("release", order.action)
    assert.is_nil(order.x)
  end)

  it("parses an attack order", function()
    local order, reason = twllm_parse_orders(
      "seq=9\nunit=2\naction=attack\ntarget=4\nrun=1\nend\n")
    assert.is_nil(reason)
    assert.are.equal("attack", order.action)
    assert.are.equal("9", order.seq_text)
    assert.are.equal(2, order.unit)
    assert.are.equal(4, order.target)
    assert.is_true(order.run)
    assert.is_nil(order.x)
    assert.is_nil(order.z)
  end)

  it("parses attack run=0 as a walk", function()
    local order, reason = twllm_parse_orders(
      "seq=9\nunit=2\naction=attack\ntarget=4\nrun=0\nend\n")
    assert.is_nil(reason)
    assert.is_false(order.run)
  end)

  it("rejects attack without a target", function()
    assert.are.equal(
      "missing target",
      assert_rejected("seq=9\nunit=2\naction=attack\nrun=1\nend\n"))
  end)

  it("rejects attack without a run", function()
    assert.are.equal(
      "missing run",
      assert_rejected("seq=9\nunit=2\naction=attack\ntarget=4\nend\n"))
  end)

  it("rejects attack target=0", function()
    assert.are.equal(
      "bad target",
      assert_rejected("seq=9\nunit=2\naction=attack\ntarget=0\nrun=1\nend\n"))
  end)

  it("rejects attack target=2.5", function()
    assert.are.equal(
      "bad target",
      assert_rejected("seq=9\nunit=2\naction=attack\ntarget=2.5\nrun=1\nend\n"))
  end)

  it("rejects attack run=2", function()
    assert.are.equal(
      "bad run",
      assert_rejected("seq=9\nunit=2\naction=attack\ntarget=4\nrun=2\nend\n"))
  end)

  it("ignores coordinates on an attack order", function()
    local order, reason = twllm_parse_orders(
      "seq=9\nunit=2\naction=attack\ntarget=4\nrun=1\nx=abc\nz=nope\nend\n")
    assert.is_nil(reason)
    assert.are.equal("attack", order.action)
    assert.are.equal(4, order.target)
    assert.is_nil(order.x)
  end)

  it("still needs x, z and run when action is move", function()
    local named = insert_before_end(fixture, "action=move")
    assert_rejected(drop_key(named, "x"))
    assert_rejected(drop_key(named, "z"))
    assert_rejected(drop_key(named, "run"))
  end)

  it("parses halt with only seq and unit", function()
    local order, reason = twllm_parse_orders("seq=5\nunit=2\naction=halt\nend\n")
    assert.is_nil(reason)
    assert.are.equal("halt", order.action)
    assert.are.equal("5", order.seq_text)
    assert.are.equal(2, order.unit)
    assert.is_nil(order.x)
    assert.is_nil(order.z)
    assert.is_nil(order.run)
  end)

  it("rejects halt without a unit", function()
    assert.are.equal("missing unit", assert_rejected("seq=5\naction=halt\nend\n"))
  end)

  it("ignores an unknown key on halt", function()
    local order, reason = twllm_parse_orders("seq=5\nunit=2\naction=halt\nfoo=bar\nend\n")
    assert.is_nil(reason)
    assert.are.equal("halt", order.action)
    assert.are.equal(2, order.unit)
  end)

  for _, action in ipairs({ "fire_at_will", "skirmish", "melee" }) do
    -- Lua 5.1 reuses the for-loop variable. Copy it so each spec keeps its own.
    local name = action
    it("parses " .. name .. " with on as a boolean", function()
      local turned_on, on_reason = twllm_parse_orders(
        "seq=6\nunit=3\naction=" .. name .. "\non=1\nend\n")
      assert.is_nil(on_reason)
      assert.are.equal(name, turned_on.action)
      assert.are.equal("6", turned_on.seq_text)
      assert.are.equal(3, turned_on.unit)
      assert.is_true(turned_on.on)
      assert.are.equal("boolean", type(turned_on.on))
      assert.is_nil(turned_on.x)
      assert.is_nil(turned_on.run)

      local turned_off, off_reason = twllm_parse_orders(
        "seq=6\nunit=3\naction=" .. name .. "\non=0\nend\n")
      assert.is_nil(off_reason)
      assert.is_false(turned_off.on)
      assert.are.equal("boolean", type(turned_off.on))
    end)

    it("rejects " .. name .. " when on=2", function()
      assert.are.equal(
        "bad on",
        assert_rejected("seq=6\nunit=3\naction=" .. name .. "\non=2\nend\n"))
    end)

    it("rejects " .. name .. " when on is missing", function()
      assert.are.equal(
        "missing on",
        assert_rejected("seq=6\nunit=3\naction=" .. name .. "\nend\n"))
    end)
  end

  it("parses a camera order with seq and unit", function()
    local order, reason = twllm_parse_orders("seq=7\nunit=3\naction=camera\nend\n")
    assert.is_nil(reason)
    assert.are.equal("camera", order.action)
    assert.are.equal("7", order.seq_text)
    assert.are.equal(3, order.unit)
    assert.is_nil(order.x)
    assert.is_nil(order.z)
    assert.is_nil(order.run)
  end)

  it("rejects camera without a unit", function()
    assert.are.equal("missing unit", assert_rejected("seq=7\naction=camera\nend\n"))
  end)

  it("leaves angle and width unset on a plain move", function()
    local order, reason = twllm_parse_orders(fixture)
    assert.is_nil(reason)
    assert.is_nil(order.angle)
    assert.is_nil(order.width)
  end)

  it("parses a move with angle and width", function()
    local order, reason = twllm_parse_orders(
      "seq=9\nunit=3\nx=0\nz=-200\nrun=1\nangle=0\nwidth=80\nend\n")
    assert.is_nil(reason)
    assert.are.equal("move", order.action)
    assert.are.equal(0, order.x)
    assert.are.equal(-200, order.z)
    assert.is_true(order.run)
    assert.are.equal(0, order.angle)
    assert.are.equal(80, order.width)
  end)

  it("parses a negative angle", function()
    local order, reason = twllm_parse_orders(
      insert_before_end(fixture, "angle=-89.07\nwidth=40"))
    assert.is_nil(reason)
    assert.are.equal(-89.07, order.angle)
    assert.are.equal(40, order.width)
  end)

  it("rejects angle without width", function()
    assert.are.equal("missing width", assert_rejected(insert_before_end(fixture, "angle=0")))
  end)

  it("rejects width without angle", function()
    assert.are.equal("missing angle", assert_rejected(insert_before_end(fixture, "width=80")))
  end)

  it("rejects width=0", function()
    assert.are.equal("bad width", assert_rejected(
      insert_before_end(fixture, "angle=0\nwidth=0")))
  end)

  it("rejects a negative width", function()
    assert.are.equal("bad width", assert_rejected(
      insert_before_end(fixture, "angle=90\nwidth=-5")))
  end)

  it("rejects a non-finite angle", function()
    assert.are.equal("bad angle", assert_rejected(
      insert_before_end(fixture, "angle=nan\nwidth=80")))
    assert.are.equal("bad angle", assert_rejected(
      insert_before_end(fixture, "angle=inf\nwidth=80")))
  end)

  it("rejects a non-finite width", function()
    assert.are.equal("bad width", assert_rejected(
      insert_before_end(fixture, "angle=0\nwidth=nan")))
    assert.are.equal("bad width", assert_rejected(
      insert_before_end(fixture, "angle=0\nwidth=inf")))
  end)

  for _, ability_name in ipairs({
    "square_formation",
    "fire_and_advance",
    "wedge_formation",
    "unlimber",
    "rally",
    "inspire_unit",
  }) do
    -- Lua 5.1 reuses the for-loop variable. Copy it so each spec keeps its own.
    local name = ability_name
    it("parses ability name=" .. name, function()
      local order, reason = twllm_parse_orders(
        "seq=8\nunit=3\naction=ability\nname=" .. name .. "\nend\n")
      assert.is_nil(reason)
      assert.are.equal("ability", order.action)
      assert.are.equal("8", order.seq_text)
      assert.are.equal(3, order.unit)
      assert.are.equal(name, order.name)
      assert.is_nil(order.x)
      assert.is_nil(order.run)
    end)
  end

  it("rejects an ability name with a space", function()
    assert.are.equal(
      "bad name",
      assert_rejected("seq=8\nunit=3\naction=ability\nname=square formation\nend\n"))
  end)

  it("rejects an ability with no name", function()
    assert.are.equal(
      "missing name",
      assert_rejected("seq=8\nunit=3\naction=ability\nend\n"))
  end)

  it("a single-order file is a batch of one", function()
    local batch, reason = twllm_parse_orders(fixture)
    assert.is_nil(reason)
    assert.are.equal(1, #batch.orders)
    assert.are.equal(0, #batch.skipped)
    assert.are.equal(batch.unit, batch.orders[1].unit)
    assert.are.equal(batch.action, batch.orders[1].action)
    assert.are.equal(batch.seq_text, batch.orders[1].seq_text)
    assert.is_nil(batch.orders[1].line_id)
  end)

  it("parses a batch of 3", function()
    local text = table.concat({
      "seq=1793507896188",
      "o=action=move;unit=3;x=60;z=0;run=1",
      "o=action=fire_at_will;unit=2;on=0",
      "o=action=attack;unit=5;target=4;run=1",
      "end",
    }, "\n") .. "\n"
    local batch, reason = twllm_parse_orders(text)
    assert.is_nil(reason)
    assert.are.equal("1793507896188", batch.seq_text)
    assert.are.equal(0, #batch.skipped)
    assert.are.equal(3, #batch.orders)
    assert.is_nil(batch.unit)

    local move = batch.orders[1]
    assert.are.equal("move", move.action)
    assert.are.equal("1793507896188/1", move.line_id)
    assert.are.equal(3, move.unit)
    assert.are.equal(60, move.x)
    assert.are.equal(0, move.z)
    assert.is_true(move.run)

    local hold = batch.orders[2]
    assert.are.equal("fire_at_will", hold.action)
    assert.are.equal("1793507896188/2", hold.line_id)
    assert.are.equal(2, hold.unit)
    assert.is_false(hold.on)
    assert.are.equal("boolean", type(hold.on))

    local attack = batch.orders[3]
    assert.are.equal("attack", attack.action)
    assert.are.equal("1793507896188/3", attack.line_id)
    assert.are.equal(5, attack.unit)
    assert.are.equal(4, attack.target)
    assert.is_true(attack.run)
  end)

  it("treats a missing action on an o= line as a move", function()
    local batch, reason = twllm_parse_orders(
      "seq=4\no=unit=4;x=10;z=-5;run=0\nend\n")
    assert.is_nil(reason)
    assert.are.equal("move", batch.orders[1].action)
    assert.are.equal(4, batch.orders[1].unit)
    assert.are.equal(10, batch.orders[1].x)
    assert.are.equal(-5, batch.orders[1].z)
    assert.is_false(batch.orders[1].run)
  end)

  it("ignores an unknown top-level key on a batch", function()
    local batch, reason = twllm_parse_orders(
      "seq=4\nextra=advance\no=action=halt;unit=2\nend\n")
    assert.is_nil(reason)
    assert.are.equal(1, #batch.orders)
    assert.are.equal("halt", batch.orders[1].action)
    assert.are.equal(2, batch.orders[1].unit)
    assert.are.equal("4/1", batch.orders[1].line_id)
    assert.is_nil(batch.plan)
  end)

  it("parses a plan on a single order", function()
    local batch, reason = twllm_parse_orders(
      "seq=4\nplan=Hold the ridge\nunit=1\naction=halt\nend\n")
    assert.is_nil(reason)
    assert.are.equal("Hold the ridge", batch.plan)
    assert.are.equal(1, #batch.orders)
    assert.are.equal("halt", batch.orders[1].action)
  end)

  it("parses a plan on a batch, including equals signs", function()
    local batch, reason = twllm_parse_orders(
      "seq=4\nplan=Hold=the ridge\no=action=halt;unit=2\nend\n")
    assert.is_nil(reason)
    assert.are.equal("Hold=the ridge", batch.plan)
    assert.are.equal(1, #batch.orders)
    assert.are.equal("halt", batch.orders[1].action)
    assert.are.equal("4/1", batch.orders[1].line_id)
  end)

  it("accepts a plan-only file", function()
    local batch, reason = twllm_parse_orders("seq=7\nplan=Hold the ridge\nend\n")
    assert.is_nil(reason)
    assert.are.equal("Hold the ridge", batch.plan)
    assert.are.equal(0, #batch.orders)
    assert.are.equal(0, #batch.skipped)
    assert.are.equal("7", batch.seq_text)
  end)

  it("cuts a plan to 120 characters and ignores an empty one", function()
    local long = string.rep("a", 121)
    local batch, reason = twllm_parse_orders("seq=1\nplan=" .. long .. "\nend\n")
    assert.is_nil(reason)
    assert.are.equal(120, #batch.plan)
    assert.are.equal(string.rep("a", 120), batch.plan)
    local order, order_reason = twllm_parse_orders(
      "seq=2\nplan=\nunit=1\naction=halt\nend\n")
    assert.is_nil(order_reason)
    assert.is_nil(order.plan)
    assert.are.equal("halt", order.orders[1].action)
  end)

  it("skips a bad middle line and parses the others", function()
    local text = table.concat({
      "seq=9",
      "o=action=move;unit=1;x=1;z=2;run=1",
      "o=action=move;unit=2;x=abc;z=1;run=1",
      "o=action=halt;unit=3",
      "end",
    }, "\n") .. "\n"
    local batch, reason = twllm_parse_orders(text)
    assert.is_nil(reason)
    assert.are.equal(1, #batch.skipped)
    assert.are.equal(2, batch.skipped[1].n)
    assert.are.equal("bad x", batch.skipped[1].reason)
    assert.are.equal(2, #batch.orders)
    assert.are.equal("move", batch.orders[1].action)
    assert.are.equal(1, batch.orders[1].unit)
    assert.are.equal("9/1", batch.orders[1].line_id)
    assert.are.equal("halt", batch.orders[2].action)
    assert.are.equal(3, batch.orders[2].unit)
    assert.are.equal("9/3", batch.orders[2].line_id)
  end)

  it("rejects a file that mixes both formats", function()
    assert.are.equal(
      "mixed formats",
      assert_rejected("seq=1\nunit=3\no=action=halt;unit=1\nend\n"))
    assert.are.equal(
      "mixed formats",
      assert_rejected("seq=1\naction=move\no=unit=1;x=0;z=0;run=1\nend\n"))
  end)

  it("rejects 31 o= lines and accepts 30", function()
    local function batch_text(count)
      local lines = { "seq=1" }
      for _ = 1, count do
        lines[#lines + 1] = "o=action=halt;unit=1"
      end
      lines[#lines + 1] = "end"
      return table.concat(lines, "\n") .. "\n"
    end
    local ok_batch, ok_reason = twllm_parse_orders(batch_text(30))
    assert.is_nil(ok_reason)
    assert.are.equal(30, #ok_batch.orders)
    assert.are.equal(0, #ok_batch.skipped)
    assert.are.equal("1/1", ok_batch.orders[1].line_id)
    assert.are.equal("1/30", ok_batch.orders[30].line_id)
    assert.are.equal("too many orders", assert_rejected(batch_text(31)))
  end)

  it("parses speed on a single order", function()
    local batch, reason = twllm_parse_orders(insert_before_end(fixture, "speed=0.5"))
    assert.is_nil(reason)
    assert.are.equal(0.5, batch.speed)
    assert.are.equal("0.5", batch.speed_text)
    assert.are.equal(1, #batch.orders)
    assert.are.equal("move", batch.orders[1].action)
    assert.are.equal(1, batch.orders[1].unit)
  end)

  it("parses speed on a batch", function()
    local batch, reason = twllm_parse_orders(
      "seq=4\nspeed=1\no=action=halt;unit=2\nend\n")
    assert.is_nil(reason)
    assert.are.equal(1, batch.speed)
    assert.are.equal("1", batch.speed_text)
    assert.are.equal(1, #batch.orders)
    assert.are.equal("halt", batch.orders[1].action)
    assert.are.equal("4/1", batch.orders[1].line_id)
  end)

  it("accepts a speed-only file", function()
    local batch, reason = twllm_parse_orders("seq=7\nspeed=0.1\nend\n")
    assert.is_nil(reason)
    assert.are.equal(0.1, batch.speed)
    assert.are.equal("0.1", batch.speed_text)
    assert.are.equal(0, #batch.orders)
    assert.are.equal(0, #batch.skipped)
    assert.are.equal("7", batch.seq_text)
  end)

  it("accepts speed 0.1 and 1", function()
    local slow, slow_reason = twllm_parse_orders("seq=1\nspeed=0.1\nend\n")
    local one, one_reason = twllm_parse_orders("seq=1\nspeed=1.0\nend\n")
    assert.is_nil(slow_reason)
    assert.is_nil(one_reason)
    assert.are.equal(0.1, slow.speed)
    assert.are.equal(1, one.speed)
  end)

  for _, sample in ipairs({
    { text = "speed=", reason = "missing speed" },
    { text = "speed=nan", reason = "bad speed" },
    { text = "speed=NaN", reason = "bad speed" },
    { text = "speed=inf", reason = "bad speed" },
    { text = "speed=-inf", reason = "bad speed" },
    { text = "speed=0", reason = "bad speed" },
    { text = "speed=0.05", reason = "bad speed" },
    { text = "speed=1.1", reason = "bad speed" },
    { text = "speed=-0.1", reason = "bad speed" },
    { text = "speed=2", reason = "bad speed" },
  }) do
    local case = sample
    it("rejects " .. case.text .. " even with a valid order", function()
      assert.are.equal(case.reason, assert_rejected(
        "seq=1\nunit=1\nx=0\nz=0\nrun=1\n" .. case.text .. "\nend\n"))
      assert.are.equal(case.reason, assert_rejected(
        "seq=1\n" .. case.text .. "\no=action=halt;unit=1\nend\n"))
    end)
  end

  it("leaves reflex_square nil when the line is absent", function()
    local batch, reason = twllm_parse_orders(fixture)
    assert.is_nil(reason)
    assert.is_nil(batch.reflex_square)
  end)

  it("accepts a reflex_square-only file", function()
    local batch, reason = twllm_parse_orders("seq=8\nreflex_square=0\nend\n")
    assert.is_nil(reason)
    assert.is_false(batch.reflex_square)
    assert.are.equal(0, #batch.orders)
    assert.are.equal("8", batch.seq_text)
  end)

  it("parses reflex_square next to an order", function()
    local batch, reason = twllm_parse_orders(
      "seq=9\nreflex_square=1\nunit=3\naction=halt\nend\n")
    assert.is_nil(reason)
    assert.is_true(batch.reflex_square)
    assert.are.equal(1, #batch.orders)
    assert.are.equal("halt", batch.orders[1].action)
    assert.are.equal(3, batch.orders[1].unit)
  end)

  it("rejects a bad reflex_square and does not keep the order", function()
    assert.are.equal("bad reflex_square", assert_rejected(
      "seq=1\nreflex_square=2\nunit=1\naction=halt\nend\n"))
    assert.are.equal("missing reflex_square", assert_rejected(
      "seq=1\nreflex_square=\nend\n"))
  end)

  it("leaves reflex_closing_m nil when the line is absent", function()
    local batch, reason = twllm_parse_orders(fixture)
    assert.is_nil(reason)
    assert.is_nil(batch.reflex_closing_m)
  end)

  it("accepts a reflex_closing_m-only file at 0 and at 50", function()
    local zero, zero_reason = twllm_parse_orders("seq=8\nreflex_closing_m=0\nend\n")
    assert.is_nil(zero_reason)
    assert.are.equal(0, zero.reflex_closing_m)
    assert.are.equal("0", zero.reflex_closing_text)
    assert.are.equal(0, #zero.orders)
    local top, top_reason = twllm_parse_orders("seq=9\nreflex_closing_m=50\nend\n")
    assert.is_nil(top_reason)
    assert.are.equal(50, top.reflex_closing_m)
    assert.are.equal("50", top.reflex_closing_text)
  end)

  it("parses reflex_closing_m next to an order and a batch", function()
    local single, single_reason = twllm_parse_orders(
      "seq=9\nreflex_closing_m=0\nunit=3\naction=halt\nend\n")
    assert.is_nil(single_reason)
    assert.are.equal(0, single.reflex_closing_m)
    assert.are.equal(1, #single.orders)
    assert.are.equal("halt", single.orders[1].action)
    local batch, batch_reason = twllm_parse_orders(
      "seq=4\nreflex_closing_m=12\no=action=halt;unit=1\nend\n")
    assert.is_nil(batch_reason)
    assert.are.equal(12, batch.reflex_closing_m)
    assert.are.equal(1, #batch.orders)
  end)

  it("does not treat reflex_closing_m on an o= line as the setting", function()
    local batch, reason = twllm_parse_orders(
      "seq=3\no=action=halt;unit=1;reflex_closing_m=0\nend\n")
    assert.is_nil(reason)
    assert.is_nil(batch.reflex_closing_m)
    assert.are.equal(1, #batch.orders)
  end)

  it("rejects a bad reflex_closing_m and does not keep the order", function()
    assert.are.equal("bad reflex_closing_m", assert_rejected(
      "seq=1\nreflex_closing_m=51\nunit=1\naction=halt\nend\n"))
    assert.are.equal("bad reflex_closing_m", assert_rejected(
      "seq=1\nreflex_closing_m=-1\nend\n"))
    assert.are.equal("bad reflex_closing_m", assert_rejected(
      "seq=1\nreflex_closing_m=nan\nend\n"))
    assert.are.equal("missing reflex_closing_m", assert_rejected(
      "seq=1\nreflex_closing_m=\nend\n"))
  end)

  it("leaves reflex_release_m nil when the line is absent", function()
    local batch, reason = twllm_parse_orders(fixture)
    assert.is_nil(reason)
    assert.is_nil(batch.reflex_release_m)
  end)

  it("accepts a reflex_release_m-only file at 0 and at 1000", function()
    local zero, zero_reason = twllm_parse_orders("seq=8\nreflex_release_m=0\nend\n")
    assert.is_nil(zero_reason)
    assert.are.equal(0, zero.reflex_release_m)
    assert.are.equal("0", zero.reflex_release_text)
    assert.are.equal(0, #zero.orders)
    local top, top_reason = twllm_parse_orders("seq=9\nreflex_release_m=1000\nend\n")
    assert.is_nil(top_reason)
    assert.are.equal(1000, top.reflex_release_m)
    assert.are.equal("1000", top.reflex_release_text)
  end)

  it("parses reflex_release_m next to an order and a batch", function()
    local single, single_reason = twllm_parse_orders(
      "seq=9\nreflex_release_m=50\nunit=3\naction=halt\nend\n")
    assert.is_nil(single_reason)
    assert.are.equal(50, single.reflex_release_m)
    assert.are.equal(1, #single.orders)
    assert.are.equal("halt", single.orders[1].action)
    local batch, batch_reason = twllm_parse_orders(
      "seq=4\nreflex_release_m=200\no=action=halt;unit=1\nend\n")
    assert.is_nil(batch_reason)
    assert.are.equal(200, batch.reflex_release_m)
    assert.are.equal(1, #batch.orders)
  end)

  it("does not treat reflex_release_m on an o= line as the setting", function()
    local batch, reason = twllm_parse_orders(
      "seq=3\no=action=halt;unit=1;reflex_release_m=50\nend\n")
    assert.is_nil(reason)
    assert.is_nil(batch.reflex_release_m)
    assert.are.equal(1, #batch.orders)
  end)

  it("rejects a bad reflex_release_m and does not keep the order", function()
    assert.are.equal("bad reflex_release_m", assert_rejected(
      "seq=1\nreflex_release_m=1001\nunit=1\naction=halt\nend\n"))
    assert.are.equal("bad reflex_release_m", assert_rejected(
      "seq=1\nreflex_release_m=-1\nend\n"))
    assert.are.equal("bad reflex_release_m", assert_rejected(
      "seq=1\nreflex_release_m=nan\nend\n"))
    assert.are.equal("missing reflex_release_m", assert_rejected(
      "seq=1\nreflex_release_m=\nend\n"))
  end)

  it("leaves reflex_face_m nil when the line is absent", function()
    local batch, reason = twllm_parse_orders(fixture)
    assert.is_nil(reason)
    assert.is_nil(batch.reflex_face_m)
  end)

  it("accepts a reflex_face_m-only file at 0 and at 300", function()
    local zero, zero_reason = twllm_parse_orders("seq=8\nreflex_face_m=0\nend\n")
    assert.is_nil(zero_reason)
    assert.are.equal(0, zero.reflex_face_m)
    assert.are.equal("0", zero.reflex_face_text)
    assert.are.equal(0, #zero.orders)
    local top, top_reason = twllm_parse_orders("seq=9\nreflex_face_m=300\nend\n")
    assert.is_nil(top_reason)
    assert.are.equal(300, top.reflex_face_m)
    assert.are.equal("300", top.reflex_face_text)
  end)

  it("parses reflex_face_m next to an order and a batch", function()
    local single, single_reason = twllm_parse_orders(
      "seq=9\nreflex_face_m=150\nunit=3\naction=halt\nend\n")
    assert.is_nil(single_reason)
    assert.are.equal(150, single.reflex_face_m)
    assert.are.equal(1, #single.orders)
    assert.are.equal("halt", single.orders[1].action)
    local batch, batch_reason = twllm_parse_orders(
      "seq=4\nreflex_face_m=80\no=action=halt;unit=1\nend\n")
    assert.is_nil(batch_reason)
    assert.are.equal(80, batch.reflex_face_m)
    assert.are.equal(1, #batch.orders)
  end)

  it("does not treat reflex_face_m on an o= line as the setting", function()
    local batch, reason = twllm_parse_orders(
      "seq=3\no=action=halt;unit=1;reflex_face_m=0\nend\n")
    assert.is_nil(reason)
    assert.is_nil(batch.reflex_face_m)
    assert.are.equal(1, #batch.orders)
  end)

  it("rejects a bad reflex_face_m and does not keep the order", function()
    assert.are.equal("bad reflex_face_m", assert_rejected(
      "seq=1\nreflex_face_m=301\nunit=1\naction=halt\nend\n"))
    assert.are.equal("bad reflex_face_m", assert_rejected(
      "seq=1\nreflex_face_m=-1\nend\n"))
    assert.are.equal("bad reflex_face_m", assert_rejected(
      "seq=1\nreflex_face_m=nan\nend\n"))
    assert.are.equal("missing reflex_face_m", assert_rejected(
      "seq=1\nreflex_face_m=\nend\n"))
  end)

  it("leaves square_units nil when the line is absent", function()
    local batch, reason = twllm_parse_orders(fixture)
    assert.is_nil(reason)
    assert.is_nil(batch.square_units)
  end)

  it("accepts a square_units-only file, including an empty list", function()
    local batch, reason = twllm_parse_orders("seq=8\nsquare_units=3,4,9\nend\n")
    assert.is_nil(reason)
    assert.are.same({ 3, 4, 9 }, batch.square_units)
    assert.are.equal("3,4,9", batch.square_units_text)
    assert.are.equal(0, #batch.orders)
    local empty, empty_reason = twllm_parse_orders("seq=9\nsquare_units=\nend\n")
    assert.is_nil(empty_reason)
    assert.are.same({}, empty.square_units)
    assert.are.equal("", empty.square_units_text)
  end)

  it("parses square_units next to an order and a batch", function()
    local single, single_reason = twllm_parse_orders(
      "seq=9\nsquare_units=3,5\nunit=3\naction=halt\nend\n")
    assert.is_nil(single_reason)
    assert.are.same({ 3, 5 }, single.square_units)
    assert.are.equal(1, #single.orders)
    local batch, batch_reason = twllm_parse_orders(
      "seq=4\nsquare_units=6\no=action=halt;unit=1\nend\n")
    assert.is_nil(batch_reason)
    assert.are.same({ 6 }, batch.square_units)
    assert.are.equal(1, #batch.orders)
  end)

  it("does not treat square_units on an o= line as the setting", function()
    local batch, reason = twllm_parse_orders(
      "seq=3\no=action=halt;unit=1;square_units=3\nend\n")
    assert.is_nil(reason)
    assert.is_nil(batch.square_units)
    assert.are.equal(1, #batch.orders)
  end)

  it("rejects a bad square_units and does not keep the order", function()
    assert.are.equal("bad square_units", assert_rejected(
      "seq=1\nsquare_units=3,x\nunit=1\naction=halt\nend\n"))
    assert.are.equal("bad square_units", assert_rejected(
      "seq=1\nsquare_units=0\nend\n"))
    assert.are.equal("bad square_units", assert_rejected(
      "seq=1\nsquare_units=3,\nend\n"))
    assert.are.equal("bad square_units", assert_rejected(
      "seq=1\nsquare_units=3, 4\nend\n"))
  end)
end)

describe("order dispatch", function()
  local function order(action, seq)
    return {
      seq = seq,
      seq_text = tostring(seq),
      unit = 1,
      action = action,
      x = 536,
      z = 363,
      run = true,
    }
  end

  it("halt calls halt() then goto_location at its own position and logs applied", function()
    twllm_test_clear_lines()
    local calls = {}
    local seen = {}
    local position = {
      get_x = function() return 12.34 end,
      get_z = function() return -5 end,
    }
    local controller = {
      halt = function()
        calls[#calls + 1] = "halt"
      end,
      goto_location = function(_, target, run)
        calls[#calls + 1] = "goto_location"
        seen.target = target
        seen.run = run
      end,
    }
    local unit = {
      position = function() return position end,
    }
    assert.is_true(twllm_perform_order(order("halt", 1), unit, controller))
    assert.are.same({ "halt", "goto_location" }, calls)
    assert.are.equal(position, seen.target)
    assert.is_false(seen.run)
    local lines = twllm_test_lines()
    assert.is_truthy(lines[1]:find("order seq=1 unit 1 halted at (12.3, -5.0)", 1, true))
    assert.are.equal("order seq=1 applied", lines[#lines])
  end)

  for _, case in ipairs({
    { action = "fire_at_will", on = true, text = "true" },
    { action = "skirmish", on = false, text = "false" },
    { action = "melee", on = true, text = "true" },
  }) do
    local sample = case
    it(sample.action .. " calls " .. sample.action .. " with a boolean", function()
      twllm_test_clear_lines()
      local seen = {}
      local controller = {
        fire_at_will = function(_, flag)
          seen.method = "fire_at_will"
          seen.flag = flag
        end,
        skirmish = function(_, flag)
          seen.method = "skirmish"
          seen.flag = flag
        end,
        melee = function(_, flag)
          seen.method = "melee"
          seen.flag = flag
        end,
      }
      local toggle = order(sample.action, 9)
      toggle.unit = 4
      toggle.on = sample.on
      assert.is_true(twllm_perform_order(toggle, {}, controller))
      assert.are.equal(sample.action, seen.method)
      assert.are.equal(sample.on, seen.flag)
      assert.are.equal("boolean", type(seen.flag))
      local lines = twllm_test_lines()
      assert.is_truthy(lines[1]:find(
        "order seq=9 unit 4 " .. sample.action .. "=" .. sample.text, 1, true))
      assert.are.equal("order seq=9 applied", lines[#lines])
    end)
  end

  it("move still calls goto_location and logs applied", function()
    local saved = battle_vector
    _G.battle_vector = {
      new = function()
        return {
          set = function(self, x, y, z)
            self.x, self.y, self.z = x, y, z
          end,
        }
      end,
    }
    twllm_test_clear_lines()
    local seen = {}
    local controller = {
      goto_location = function(_, target, run)
        seen.x = target.x
        seen.z = target.z
        seen.run = run
      end,
    }
    local unit = {
      position = function()
        return {
          get_x = function() return 10 end,
          get_z = function() return 20 end,
        }
      end,
    }
    local ok, err = pcall(function()
      assert.is_true(twllm_perform_order(order("move", 4), unit, controller))
      assert.are.equal(536, seen.x)
      assert.are.equal(363, seen.z)
      assert.is_true(seen.run)
      local lines = twllm_test_lines()
      assert.are.equal("order seq=4 applied", lines[#lines])
      assert.is_truthy(lines[1]:find("run=true", 1, true))
    end)
    _G.battle_vector = saved
    if not ok then error(err, 0) end
  end)

  it("move with angle and width calls goto_location_angle_width", function()
    local saved = battle_vector
    _G.battle_vector = {
      new = function()
        return {
          set = function(self, x, y, z)
            self.x, self.y, self.z = x, y, z
          end,
        }
      end,
    }
    twllm_test_clear_lines()
    local seen = {}
    local controller = {
      goto_location = function()
        seen.plain = true
      end,
      goto_location_angle_width = function(_, target, angle, width, run)
        seen.x = target.x
        seen.z = target.z
        seen.angle = angle
        seen.width = width
        seen.run = run
      end,
    }
    local unit = {
      position = function()
        return {
          get_x = function() return 1 end,
          get_z = function() return 2 end,
        }
      end,
    }
    local move = order("move", 8)
    move.unit = 3
    move.x = 0
    move.z = -200
    move.run = false
    move.angle = 90
    move.width = 40
    local ok, err = pcall(function()
      assert.is_true(twllm_perform_order(move, unit, controller))
      assert.is_nil(seen.plain)
      assert.are.equal(0, seen.x)
      assert.are.equal(-200, seen.z)
      assert.are.equal(90, seen.angle)
      assert.are.equal(40, seen.width)
      assert.is_false(seen.run)
      local lines = twllm_test_lines()
      assert.is_truthy(lines[1]:find("angle=90", 1, true))
      assert.is_truthy(lines[1]:find("width=40", 1, true))
      assert.are.equal("order seq=8 applied", lines[#lines])
    end)
    _G.battle_vector = saved
    if not ok then error(err, 0) end
  end)

  local function collection(items)
    return {
      count = function() return #items end,
      item = function(_, index) return items[index] end,
    }
  end

  local function with_player_units(player_units, fn)
    local saved = _G.battle
    _G.battle = {
      alliances = function()
        return collection({
          {
            armies = function()
              return collection({
                { units = function() return collection(player_units) end },
              })
            end,
          },
        })
      end,
    }
    local ok, err = pcall(fn)
    _G.battle = saved
    if not ok then error(err, 0) end
  end

  local function standing(x, z)
    return {
      position = function()
        return {
          get_x = function() return x end,
          get_z = function() return z end,
        }
      end,
    }
  end

  it("attack calls attack_unit with the target unit and true, run", function()
    local target_unit = standing(100, 200)
    local attacker = standing(10, 20)
    with_player_units({ {}, {}, target_unit }, function()
      local function once(run)
        twllm_test_clear_lines()
        local seen = {}
        local controller = {
          attack_unit = function(_, unit, primary, run_flag)
            seen.unit = unit
            seen.primary = primary
            seen.run = run_flag
          end,
        }
        local attack = order("attack", 7)
        attack.target = 3
        attack.run = run
        assert.is_true(twllm_perform_order(attack, attacker, controller))
        assert.are.equal(target_unit, seen.unit)
        assert.is_true(seen.primary)
        assert.are.equal(run, seen.run)
        local lines = twllm_test_lines()
        local places = string.format(
          "at (10.0, 20.0) -> target 3 at (100.0, 200.0) run=%s", tostring(run))
        -- The first touch of our side logs which alliance we command, so the
        -- attack line is not always the first line.
        assert.is_truthy(table.concat(lines, "\n"):find(places, 1, true))
        assert.are.equal("order seq=7 applied", lines[#lines])
      end
      once(true)
      once(false)
    end)
  end)

  it("attack with a target past the end logs and does not call attack_unit", function()
    with_player_units({ {}, {} }, function()
      twllm_test_clear_lines()
      local calls = 0
      local controller = {
        attack_unit = function()
          calls = calls + 1
        end,
      }
      local attack = order("attack", 8)
      attack.target = 3
      attack.run = true
      assert.is_false(twllm_perform_order(attack, standing(1, 2), controller))
      assert.are.equal(0, calls)
      assert.are.same(
        { "order seq=8 target 3 is out of range (2 units)" },
        twllm_test_lines())
    end)
  end)

  it("camera calls move_to with the unit position, a spot 40 up and 80 back, and 1", function()
    local saved_battle = _G.battle
    local saved_vector = _G.battle_vector
    local position = {
      get_x = function() return 12.5 end,
      get_z = function() return 30 end,
    }
    local seen = {}
    _G.battle_vector = {
      new = function()
        return {
          set = function(self, x, y, z)
            self.x, self.y, self.z = x, y, z
          end,
        }
      end,
    }
    _G.battle = {
      camera = function()
        return {
          move_to = function(_, target, camera_position, seconds)
            seen.target = target
            seen.camera_position = camera_position
            seen.seconds = seconds
          end,
        }
      end,
    }
    twllm_test_clear_lines()
    local unit = { position = function() return position end }
    local camera_order = order("camera", 6)
    camera_order.unit = 3
    local ok, err = pcall(function()
      assert.is_true(twllm_perform_order(camera_order, unit, nil))
      assert.are.equal(position, seen.target)
      assert.are.equal(12.5, seen.camera_position.x)
      assert.are.equal(40, seen.camera_position.y)
      assert.are.equal(-50, seen.camera_position.z)
      assert.are.equal(1, seen.seconds)
      local lines = twllm_test_lines()
      assert.is_truthy(lines[1]:find(
        "order seq=6 camera on unit 3 at (12.5, 30.0)", 1, true))
      assert.are.equal("order seq=6 applied", lines[#lines])
    end)
    _G.battle = saved_battle
    _G.battle_vector = saved_vector
    if not ok then error(err, 0) end
  end)

  it("camera logs FAILED when battle:camera() is nil", function()
    local saved_battle = _G.battle
    local saved_vector = _G.battle_vector
    _G.battle_vector = {
      new = function()
        return { set = function() end }
      end,
    }
    _G.battle = { camera = function() return nil end }
    twllm_test_clear_lines()
    local unit = {
      position = function()
        return {
          get_x = function() return 1 end,
          get_z = function() return 2 end,
        }
      end,
    }
    local ok, err = pcall(function()
      assert.is_false(twllm_perform_order(order("camera", 8), unit, nil))
      local lines = twllm_test_lines()
      assert.is_truthy(lines[#lines]:find("order seq=8 FAILED:", 1, true))
      assert.is_truthy(lines[#lines]:find("battle:camera() is nil", 1, true))
    end)
    _G.battle = saved_battle
    _G.battle_vector = saved_vector
    if not ok then error(err, 0) end
  end)

  it("ability calls perform_special_ability with the name", function()
    twllm_test_clear_lines()
    local seen = {}
    local controller = {
      perform_special_ability = function(_, name)
        seen.name = name
      end,
    }
    local ability_order = order("ability", 4)
    ability_order.unit = 3
    ability_order.name = "square_formation"
    assert.is_true(twllm_perform_order(ability_order, {}, controller))
    assert.are.equal("square_formation", seen.name)
    local lines = twllm_test_lines()
    assert.is_truthy(lines[1]:find(
      "order seq=4 unit 3 ability=square_formation", 1, true))
    assert.are.equal("order seq=4 applied", lines[#lines])
  end)

  it("an unsupported ability logs the attempt and the game's FAILED line", function()
    twllm_test_clear_lines()
    local controller = {
      perform_special_ability = function()
        error(
          "lodi_battle.battle_script:662: calling 'perform_special_ability' on bad self "
            .. "(error: unit '3' does not support this special ability)",
          0)
      end,
    }
    local ability_order = order("ability", 9)
    ability_order.unit = 3
    ability_order.name = "rally"
    assert.is_false(twllm_perform_order(ability_order, {}, controller))
    local text = table.concat(twllm_test_lines(), "\n")
    assert.is_truthy(text:find("order seq=9 unit 3 ability=rally", 1, true))
    assert.is_truthy(text:find("order seq=9 FAILED:", 1, true))
    assert.is_truthy(text:find(
      "unit '3' does not support this special ability", 1, true))
    assert.is_nil(text:find("unsupported:", 1, true))
    assert.is_nil(text:find("applied", 1, true))
  end)

  it("release still calls release_control and logs the release line", function()
    twllm_test_clear_lines()
    local calls = {}
    local controller = {
      release_control = function()
        calls[#calls + 1] = "release"
      end,
    }
    local release = order("release", 5)
    release.unit = 3
    assert.is_true(twllm_perform_order(release, {}, controller))
    assert.are.same({ "release" }, calls)
    assert.are.equal(
      "order seq=5 applied: released unit 3",
      twllm_test_lines()[#twllm_test_lines()])
  end)

  it("a throwing handler logs FAILED and does not stop the next order", function()
    local handlers = twllm_order_handlers()
    handlers.explode = function() error("boom") end
    twllm_test_clear_lines()
    local ok, err = pcall(function()
      local ran = twllm_perform_order(order("explode", 2), {}, {})
      assert.is_false(ran)
      local lines = twllm_test_lines()
      assert.is_truthy(lines[#lines]:find("order seq=2 FAILED:", 1, true))
      assert.is_truthy(lines[#lines]:find("boom", 1, true))
      assert.is_nil(lines[#lines]:find("tick ERR", 1, true))
    end)
    handlers.explode = nil
    if not ok then error(err, 0) end

    twllm_test_clear_lines()
    local calls = {}
    local position = {
      get_x = function() return 1 end,
      get_z = function() return 2 end,
    }
    local controller = {
      halt = function()
        calls[#calls + 1] = "halt"
      end,
      goto_location = function(_, target, run)
        calls[#calls + 1] = "goto_location"
        assert.are.equal(position, target)
        assert.is_false(run)
      end,
    }
    local unit = {
      position = function() return position end,
    }
    assert.is_true(twllm_perform_order(order("halt", 3), unit, controller))
    assert.are.same({ "halt", "goto_location" }, calls)
    assert.are.equal("order seq=3 applied", twllm_test_lines()[#twllm_test_lines()])
  end)
end)

describe("order tick", function()
  local real_open
  local orders_text
  local state_writes
  local calls
  local seen
  local saved_battle

  local function collection(items)
    return {
      count = function() return #items end,
      item = function(_, index) return items[index] end,
    }
  end

  local function install(opts)
    opts = opts or {}
    twllm_test_reset()
    calls = {}
    seen = {}
    state_writes = 0
    local controller = {
      add_units = function() calls[#calls + 1] = "add_units" end,
      take_control = function() calls[#calls + 1] = "take_control" end,
      halt = function() calls[#calls + 1] = "halt" end,
      goto_location = function(_, target, run)
        calls[#calls + 1] = "goto_location"
        seen.goto_target = target
        seen.goto_run = run
      end,
      attack_unit = function(_, target, primary, run)
        calls[#calls + 1] = "attack_unit"
        seen.target = target
        seen.primary = primary
        seen.run = run
      end,
      fire_at_will = function(_, flag)
        calls[#calls + 1] = "fire_at_will"
        seen.on = flag
      end,
      skirmish = function(_, flag)
        calls[#calls + 1] = "skirmish"
        seen.on = flag
      end,
      melee = function(_, flag)
        calls[#calls + 1] = "melee"
        seen.on = flag
      end,
      perform_special_ability = function(_, name)
        calls[#calls + 1] = "perform_special_ability"
        seen.ability = name
      end,
    }
    local enemy_units = opts.enemy_units or { {} }
    local player_units = opts.player_units or {}
    local army = {
      units = function() return collection(enemy_units) end,
      create_unit_controller = function()
        seen.created = (seen.created or 0) + 1
        return controller
      end,
    }
    local enemy = { armies = function() return collection({ army }) end }
    local player_army = {
      units = function() return collection(player_units) end,
    }
    local player = { armies = function() return collection({ player_army }) end }
    saved_battle = battle
    local battle_obj = {
      alliances = function() return collection({ player, enemy }) end,
    }
    if opts.camera ~= nil then
      battle_obj.camera = opts.camera
    end
    if opts.speed ~= nil then
      battle_obj.modify_battle_speed = opts.speed
    end
    _G.battle = battle_obj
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
        state_writes = state_writes + 1
        return { write = function() end, close = function() end }
      end
      return real_open(path, mode)
    end
  end

  local function restore()
    io.open = real_open
    _G.battle = saved_battle
    local handlers = twllm_order_handlers()
    handlers.explode = nil
  end

  local function lines_text()
    return table.concat(twllm_test_lines(), "\n")
  end

  it("attack takes control and calls attack_unit with the target", function()
    local target = {
      position = function()
        return {
          get_x = function() return 80 end,
          get_z = function() return -20 end,
        }
      end,
    }
    local attacker = {
      position = function()
        return {
          get_x = function() return 1.5 end,
          get_z = function() return 2.5 end,
        }
      end,
    }
    orders_text = "seq=13\nunit=1\naction=attack\ntarget=1\nrun=0\nend\n"
    install({ enemy_units = { attacker }, player_units = { target } })
    local ok, err = pcall(function()
      twllm_tick()
      assert.are.same({ "add_units", "take_control", "attack_unit" }, calls)
      assert.are.equal(target, seen.target)
      assert.is_true(seen.primary)
      assert.is_false(seen.run)
      local text = lines_text()
      assert.is_truthy(text:find("order seq=13 read: attack unit 1", 1, true))
      assert.is_truthy(text:find("at (1.5, 2.5)", 1, true))
      assert.is_truthy(text:find("target 1 at (80.0, -20.0)", 1, true))
      assert.is_truthy(text:find("run=false", 1, true))
      assert.is_truthy(text:find("order seq=13 applied", 1, true))
      assert.is_nil(text:find("FAILED", 1, true))
      assert.are.equal(1, state_writes)
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("attack with a target past the end does not take control or attack", function()
    orders_text = "seq=14\nunit=1\naction=attack\ntarget=2\nrun=1\nend\n"
    install({ player_units = { {} } })
    local ok, err = pcall(function()
      twllm_tick()
      assert.are.same({}, calls)
      local text = lines_text()
      assert.is_truthy(text:find("order seq=14 read: attack unit 1", 1, true))
      assert.is_truthy(text:find(
        "order seq=14 target 2 is out of range (1 units)", 1, true))
      assert.is_nil(text:find("applied", 1, true))
      assert.is_nil(text:find("FAILED", 1, true))
      assert.is_nil(text:find("took control", 1, true))
      assert.are.equal(1, state_writes)
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  for _, case in ipairs({
    { action = "fire_at_will", on = "0", flag = false, text = "false" },
    { action = "skirmish", on = "1", flag = true, text = "true" },
    { action = "melee", on = "0", flag = false, text = "false" },
  }) do
    local sample = case
    it(sample.action .. " takes control, calls the method with a boolean, and logs applied", function()
      orders_text = "seq=15\nunit=1\naction=" .. sample.action .. "\non=" .. sample.on .. "\nend\n"
      install()
      local ok, err = pcall(function()
        twllm_tick()
        assert.are.same({ "add_units", "take_control", sample.action }, calls)
        assert.are.equal(sample.flag, seen.on)
        assert.are.equal("boolean", type(seen.on))
        local text = lines_text()
        assert.is_truthy(text:find("order seq=15 read: " .. sample.action .. " unit 1", 1, true))
        assert.is_truthy(text:find(
          "order seq=15 unit 1 " .. sample.action .. "=" .. sample.text, 1, true))
        assert.is_truthy(text:find("order seq=15 applied", 1, true))
        assert.is_nil(text:find("FAILED", 1, true))
        assert.are.equal(1, state_writes)
      end)
      restore()
      if not ok then error(err, 0) end
    end)
  end

  it("camera on a unit we do not control does not create a controller or take control", function()
    local position = {
      get_x = function() return 10 end,
      get_z = function() return 50 end,
    }
    local moved = {}
    local saved_vector = _G.battle_vector
    _G.battle_vector = {
      new = function()
        return {
          set = function(self, x, y, z)
            self.x, self.y, self.z = x, y, z
          end,
        }
      end,
    }
    orders_text = "seq=16\nunit=1\naction=camera\nend\n"
    install({
      enemy_units = {
        { position = function() return position end },
      },
      camera = function()
        return {
          move_to = function(_, target, camera_position, seconds)
            moved.target = target
            moved.spot = camera_position
            moved.seconds = seconds
          end,
        }
      end,
    })
    local ok, err = pcall(function()
      twllm_tick()
      assert.are.same({}, calls)
      assert.is_nil(seen.created)
      assert.are.equal(position, moved.target)
      assert.are.equal(10, moved.spot.x)
      assert.are.equal(40, moved.spot.y)
      assert.are.equal(-30, moved.spot.z)
      assert.are.equal(1, moved.seconds)
      local text = lines_text()
      assert.is_truthy(text:find("order seq=16 read: camera unit 1", 1, true))
      assert.is_truthy(text:find(
        "order seq=16 camera on unit 1 at (10.0, 50.0)", 1, true))
      assert.is_truthy(text:find("order seq=16 applied", 1, true))
      assert.is_nil(text:find("took control", 1, true))
      assert.is_nil(text:find("FAILED", 1, true))
      assert.are.equal(1, state_writes)
    end)
    _G.battle_vector = saved_vector
    restore()
    if not ok then error(err, 0) end
  end)

  it("halt calls halt() once, logs applied, and still writes state", function()
    local position = {
      get_x = function() return 4 end,
      get_z = function() return 8 end,
    }
    orders_text = "seq=11\nunit=1\naction=halt\nend\n"
    install({
      enemy_units = {
        { position = function() return position end },
      },
    })
    local ok, err = pcall(function()
      twllm_tick()
      assert.are.same({ "add_units", "take_control", "halt", "goto_location" }, calls)
      assert.are.equal(position, seen.goto_target)
      assert.is_false(seen.goto_run)
      local text = lines_text()
      assert.is_truthy(text:find("order seq=11 read: halt unit 1", 1, true))
      assert.is_truthy(text:find("halted at (4.0, 8.0)", 1, true))
      assert.is_truthy(text:find("order seq=11 applied", 1, true))
      assert.is_nil(text:find("FAILED", 1, true))
      assert.are.equal(1, state_writes)
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("ability takes control and calls perform_special_ability", function()
    orders_text = "seq=13\nunit=1\naction=ability\nname=square_formation\nend\n"
    install()
    local ok, err = pcall(function()
      twllm_tick()
      assert.are.same({ "add_units", "take_control", "perform_special_ability" }, calls)
      assert.are.equal("square_formation", seen.ability)
      local text = lines_text()
      assert.is_truthy(text:find("order seq=13 read: ability unit 1", 1, true))
      assert.is_truthy(text:find(
        "order seq=13 unit 1 ability=square_formation", 1, true))
      assert.is_truthy(text:find("order seq=13 applied", 1, true))
      assert.is_nil(text:find("FAILED", 1, true))
      assert.are.equal(1, state_writes)
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("a bad o= line is logged once and the next order still runs", function()
    orders_text = table.concat({
      "seq=21",
      "o=action=move;unit=1;x=abc;z=0;run=1",
      "o=action=fire_at_will;unit=1;on=1",
      "end",
    }, "\n") .. "\n"
    install()
    local ok, err = pcall(function()
      twllm_tick()
      assert.are.same({ "add_units", "take_control", "fire_at_will" }, calls)
      assert.is_true(seen.on)
      local text = lines_text()
      assert.is_truthy(text:find("order seq=21/1 rejected: bad x", 1, true))
      assert.is_truthy(text:find("order seq=21/2 applied", 1, true))
      assert.is_nil(text:find("orders rejected", 1, true))
      assert.is_nil(text:find("tick ERR", 1, true))
      twllm_test_clear_lines()
      twllm_tick()
      local again = lines_text()
      assert.is_nil(again:find("rejected", 1, true))
      assert.is_nil(again:find("applied", 1, true))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("one throwing order does not stop the next order in the batch", function()
    orders_text = table.concat({
      "seq=20",
      "o=action=halt;unit=1",
      "o=action=fire_at_will;unit=1;on=0",
      "end",
    }, "\n") .. "\n"
    install()
    local handlers = twllm_order_handlers()
    local saved_halt = handlers.halt
    handlers.halt = function() error("boom") end
    local ok, err = pcall(function()
      twllm_tick()
      assert.are.same({ "add_units", "take_control", "fire_at_will" }, calls)
      assert.is_false(seen.on)
      local text = lines_text()
      assert.is_truthy(text:find("order seq=20/1 FAILED:", 1, true))
      assert.is_truthy(text:find("boom", 1, true))
      assert.is_truthy(text:find("order seq=20/2 read: fire_at_will unit 1", 1, true))
      assert.is_truthy(text:find("order seq=20/2 applied", 1, true))
      assert.is_nil(text:find("tick ERR", 1, true))
      assert.are.equal(1, state_writes)
    end)
    handlers.halt = saved_halt
    restore()
    if not ok then error(err, 0) end
  end)

  it("a throwing handler logs FAILED and the tick still writes state", function()
    orders_text = "seq=12\nunit=1\naction=halt\nend\n"
    install()
    local handlers = twllm_order_handlers()
    local saved_halt = handlers.halt
    handlers.halt = function() error("boom") end
    local ok, err = pcall(function()
      twllm_tick()
      local text = lines_text()
      assert.is_truthy(text:find("order seq=12 FAILED:", 1, true))
      assert.is_truthy(text:find("boom", 1, true))
      assert.is_nil(text:find("tick ERR", 1, true))
      assert.are.equal(1, state_writes)
    end)
    handlers.halt = saved_halt
    restore()
    if not ok then error(err, 0) end
  end)

  local function standing_unit()
    return {
      position = function()
        return {
          get_x = function() return 4 end,
          get_z = function() return 8 end,
        }
      end,
    }
  end

  it("a throwing modify_battle_speed does not stop the orders", function()
    orders_text = "seq=30\nspeed=0.5\nunit=1\naction=halt\nend\n"
    install({
      enemy_units = { standing_unit() },
      speed = function() error("no speed") end,
    })
    local ok, err = pcall(function()
      twllm_tick()
      assert.are.same({ "add_units", "take_control", "halt", "goto_location" }, calls)
      local text = lines_text()
      assert.is_truthy(text:find("battle speed=0.5 FAILED:", 1, true))
      assert.is_truthy(text:find("no speed", 1, true))
      assert.is_truthy(text:find("order seq=30 applied", 1, true))
      assert.is_nil(text:find("tick ERR", 1, true))
      local speed_at = text:find("battle speed=0.5 FAILED:", 1, true)
      local order_at = text:find("order seq=30 read:", 1, true)
      assert.is_true(speed_at < order_at)
      twllm_test_clear_lines()
      twllm_tick()
      assert.is_nil(lines_text():find("battle speed", 1, true))
      assert.are.equal(2, state_writes)
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("a missing modify_battle_speed is logged and the order still runs", function()
    orders_text = "seq=31\nspeed=0.5\nunit=1\naction=fire_at_will\non=0\nend\n"
    install()
    local ok, err = pcall(function()
      twllm_tick()
      assert.are.same({ "add_units", "take_control", "fire_at_will" }, calls)
      local text = lines_text()
      assert.is_truthy(text:find(
        "battle speed=0.5 FAILED: modify_battle_speed is missing", 1, true))
      assert.is_truthy(text:find("order seq=31 applied", 1, true))
      assert.is_nil(text:find("tick ERR", 1, true))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("applies speed before the order and logs applied", function()
    local seen_speed = {}
    orders_text = "seq=32\nspeed=0.5\no=action=halt;unit=1\nend\n"
    install({
      enemy_units = { standing_unit() },
      speed = function(_, n)
        seen_speed.n = n
        seen_speed.calls_before = #calls
      end,
    })
    local ok, err = pcall(function()
      twllm_tick()
      assert.are.equal(0.5, seen_speed.n)
      assert.are.equal(0, seen_speed.calls_before)
      assert.are.same({ "add_units", "take_control", "halt", "goto_location" }, calls)
      local text = lines_text()
      assert.is_truthy(text:find("battle speed=0.5 applied", 1, true))
      assert.is_truthy(text:find("order seq=32/1 applied", 1, true))
      assert.is_nil(text:find("FAILED", 1, true))
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("a speed-only file changes speed and does not take control", function()
    local seen_speed = {}
    orders_text = "seq=33\nspeed=0.1\nend\n"
    install({
      speed = function(_, n) seen_speed.n = n end,
    })
    local ok, err = pcall(function()
      twllm_tick()
      assert.are.equal(0.1, seen_speed.n)
      assert.are.same({}, calls)
      assert.is_nil(seen.created)
      local text = lines_text()
      assert.is_truthy(text:find("battle speed=0.1 applied", 1, true))
      assert.is_nil(text:find("order seq=", 1, true))
      assert.is_nil(text:find("took control", 1, true))
      assert.are.equal(1, state_writes)
    end)
    restore()
    if not ok then error(err, 0) end
  end)

  it("logs plan: once per change, before the orders", function()
    local position = {
      get_x = function() return 4 end,
      get_z = function() return 8 end,
    }
    orders_text = "seq=40\nplan=Hold the ridge\nend\n"
    install({
      enemy_units = { { position = function() return position end } },
    })
    local ok, err = pcall(function()
      twllm_tick()
      orders_text = "seq=41\nplan=Hold the ridge\nend\n"
      twllm_tick()
      orders_text = "seq=42\nplan=Fall back\nunit=1\naction=halt\nend\n"
      twllm_tick()
      local text = lines_text()
      local shown = 0
      for line in text:gmatch("[^\n]+") do
        if line:find("plan:", 1, true) then shown = shown + 1 end
      end
      assert.are.equal(2, shown)
      assert.is_truthy(text:find("plan: Hold the ridge", 1, true))
      assert.is_truthy(text:find("plan: Fall back", 1, true))
      assert.is_nil(text:find("show_advisor_message", 1, true))
      local before_order = text:sub(1, text:find("plan: Fall back", 1, true) - 1)
      assert.is_nil(before_order:find("took control", 1, true))
      assert.is_nil(before_order:find("order seq=", 1, true))
      assert.is_truthy(text:find("order seq=42 applied", 1, true))
      local plan_at = text:find("plan: Fall back", 1, true)
      local order_at = text:find("order seq=42 applied", 1, true)
      assert.is_true(plan_at < order_at)
      assert.is_nil(text:find("FAILED", 1, true))
      assert.is_nil(text:find("tick ERR", 1, true))
    end)
    restore()
    if not ok then error(err, 0) end
  end)
end)
