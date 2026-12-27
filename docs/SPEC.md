# SPEC: what each piece must do

Phases 0 and 1. Newer phases get added as we reach them. `CLAUDE.md` has the why and the in-game findings; this file says what the code must do. If code and spec disagree, fix one of them in the same PR.

## Game constraints (all phases)

These come from Phase 0 testing in Napoleon (see `CLAUDE.md`, "Phase 0 findings").

- Lua and Python talk **only through files** in the game root (`D:\SteamLibrary\steamapps\common\Napoleon Total War`). Lua opens them with relative paths.
- Our Lua runs as a battle's own script, by overriding `napoleon_historical_battles\<battle>\<battle>_battle.battle_script` from a Mod pack (Lodi), or as the `<battle_script>` of a battle XML we generate (see "Battles we generate").
- Napoleon's Lua reports 5.1 but **is missing parts of the standard library**: `math.huge` is nil. Use only functions confirmed in game. The script logs a `lua libs:` line at load.
- **Lua numbers are single precision** (about 7 significant digits). Never compare IDs or large numbers as numbers; compare their text.
- Never call `vfs.exists` or touch `package.loaders` (both crash the game, and pcall can't catch it).
- Never call `show_advisor_message` with words the game does not already have. A known loc key works; our own text crashes the game natively, and pcall can't catch it. See "The plan".
- Every Lua entry point the game calls (timer, phase handler) wraps its work in `pcall`. A bad file, a Lua error or a missing unit must never crash or stall the battle.

## Files

| File | Written by | Read by | When |
| --- | --- | --- | --- |
| `twllm_orders.txt` | Python | Lua | Whenever an order is sent |
| `twllm_state.txt` | Lua | Python (Phase 1) | Every tick (3 s) |
| `twllm_square_units.txt` | Python | Lua | At battle start when the ability table and unit mapping are known, and again only if the mapping changes. Removed at start, and not written when either is empty |
| `twllm_bridge_log.txt` | Lua | People, `test_run` | Load, phase changes, units found, every state write, every order read / applied / FAILED, every cavalry-square reflex, every face-the-enemy reflex, errors |

The orders, state and log files are plain ASCII text, one `key=value` per line, and **last line `end`**. `twllm_square_units.txt` is one `square=` line and has no `end`. Python writes `\n` line endings; files Lua writes come out as `\r\n` (Windows text mode), so every reader accepts both. A reader treats a file without the `end` line as half-written and tries again next tick.

### `twllm_orders.txt`

| Key | Meaning | Rules |
| --- | --- | --- |
| `seq` | Order ID | Positive integer, written as text. Lua acts when the text **differs** from the last one it handled. Python makes it from the clock in ms, always increasing. |
| `unit` | Our unit's stable id: the 1-based place it had in our first army at the first scan | Positive integer. Same number as `a2.1.N` / `a1.1.N` in the report. See Stable unit ids and Order validation |
| `action` | `move`, `release` (#20), `halt` (#41), `attack` (#42), `fire_at_will`, `skirmish` or `melee` (#43), `camera` (#54), `ability` (#44), `group_move` (#227) | Optional; missing means `move` |
| `units` | Our unit ids for `group_move`, comma list, e.g. `3,5,6,7` | Required for `group_move`. 2 to 8 ids, no duplicates |
| `x`, `z` | Target, meters from map center | Finite numbers; required for `move` and `group_move`. See Order validation for the map limit |
| `target` | Enemy unit's stable id: the 1-based place it had in their first army at the first scan | Positive whole number; required for `attack`. Same numbering as `a1.1.N` in the report. Alive, not shattered, and not gone; see Order validation |
| `run` | `1` run, `0` walk | Required for `move`, `attack` and `group_move` |
| `on` | `1` on, `0` off | Required for `fire_at_will`, `skirmish` and `melee`. Must be 0 or 1 |
| `name` | Special ability for `ability` | Required for `ability`. One of `square_formation`, `fire_and_advance`, `wedge_formation`, `unlimber`, `rally`, `light_infantry_behaviour`. Letters and `_` only |
| `angle` | Facing in degrees for a `move` or `group_move`. 0 faces +z (north); the angle increases clockwise, the same convention as `bearing` in the state file | Optional on `move` (both `angle` and `width`, or neither). Required for `group_move`. Must be finite |
| `width` | Line width in metres for a `move` or `group_move` | Optional on `move`. Both or neither. Required for `group_move`. Finite and greater than 0. Order validation also requires 10 to 400 m |
| `speed` | Battle speed for this new `seq` | Optional. Finite number from 0.1 to 1 inclusive. 1 is normal speed. There is no pause. Top-level only, not on an `o=` line. See "Battle speed" |
| `plan` | One line of the general's plan, logged by Lua | Optional. Printable ASCII, at most 120 characters, everything after the first `=`. Top-level only. See "The plan" |
| `reflex_square` | Cavalry-square reflex on (`1`) or off (`0`) | Optional. Top-level only. Only the text `0` or `1`. Absent leaves the reflex as it is. Default on. See "Cavalry square reflex" |
| `reflex_closing_m` | Metres of closing that count as a charge | Optional. Top-level only. A test setting. Finite number from 0 to 50 inclusive. Absent leaves the distance as it is (15). See "Cavalry square reflex" |
| `reflex_release_m` | Metres at which cavalry counts as gone | Optional. Top-level only. A test setting. Finite number from 0 to 1000 inclusive. Absent leaves the distance as it is (200). See "Cavalry square reflex" |
| `reflex_face_m` | Metres at which a standing unit turns to face an enemy | Optional. Top-level only. A test setting. Finite number from 0 to 300 inclusive. 0 turns the reflex off. Absent leaves the distance as it is (150). See "Face the enemy reflex" |

Unknown keys are ignored. `speed=`, `reflex_square=`, `reflex_closing_m=`, `reflex_release_m=` and `reflex_face_m=` are not unknown keys. Python writes the file atomically (`.tmp` then rename, retrying if Windows has it locked). For the three mode orders, Lua calls `controller:fire_at_will(on)`, `controller:skirmish(on)` or `controller:melee(on)` with a boolean, and logs `order seq=... unit N fire_at_will=true` (and the same shape for skirmish and melee).

A `move` with both `angle` and `width` calls `controller:goto_location_angle_width(target, angle, width, run)`. A `move` with neither calls `goto_location(target, run)`, and Python leaves the two keys out of the file.

`group_move` needs `units`, `x`, `z`, `angle`, `width` and `run`. Lua releases each listed unit's single controller, builds one new controller, adds every unit, takes control, and calls `goto_location_angle_width` once. It logs `group_move units=3,5,6,7 -> (x, z) angle=.. width=.. applied` or `FAILED: <error>`. A later single-unit order for one of those units, including the square reflex, releases the group controller first, then takes the remaining units again at once: with 2 or more left, one new group controller (`add_units` each, `take_control`) stored under a new key; with 1 left, that unit's own controller. No move order is sent, so they hold where they stand. Lua logs `regrouped N units after unit X left`. The bridge's `line`, regroup and advance keep the row as one held group.

`camera` needs only `seq` and `unit`. It does not take control of the unit. Lua reads that unit's position and calls `battle:camera():move_to` with the unit as the target, a camera spot at the same x, 40 m up and 80 m back (z - 80), over 1 second. It logs `order seq=... camera on unit N at (x, z)`. If `battle:camera()` is nil or throws, the order's `FAILED` line says so.

`ability` needs `seq`, `unit` and `name`. Lua calls `controller:perform_special_ability(name)` and logs `order seq=... unit N ability=square_formation`. Python only writes the six names above. Lua does not keep that list: it accepts any name made of letters and underscores, and rejects a space or a missing name.

### Several orders in one file

A file with no `o=` lines, no `speed=` line, no `plan=` line, no `reflex_square=` line, no `reflex_closing_m=` line, no `reflex_release_m=` line and no `reflex_face_m=` line is one order, in the format above. `send_order` and a scenario `order` step still write that. A file with `speed=` and no order is the speed-only file in "Battle speed". A file with `plan=` and no order is the plan-only file in "The plan". A file with `reflex_square=` and no order only switches the cavalry-square reflex. A file with `reflex_closing_m=` and no order only changes that test setting. A file with `reflex_release_m=` and no order only changes that test setting. A file with `reflex_face_m=` and no order only changes that test setting.

A file with `o=` lines is one batch. One `seq` for the whole file, then up to 30 `o=` lines, then `end`. Each `o=` line is one order: the same keys as above, joined with `;`. `seq` is not repeated on the line. `action` may be left out and means `move`. Numbers are written the same way as in a single order (`60.0`, not `60`).

```
seq=1793507896188
o=action=move;unit=3;x=60.0;z=0.0;run=1
o=action=fire_at_will;unit=2;on=0
o=action=attack;unit=5;target=4;run=1
end
```

A bad `o=` line does not reject the file. Lua skips it, logs `order seq=<seq>/<n> rejected: <reason>` once (`n` is that line's place in the file, starting at 1), and runs the others. Each order is applied in its own pcall, so one failure does not stop the rest. Batch log lines name the order `order seq=<seq>/<n> ...`. A single-order file keeps `order seq=<seq> ...`.

`last_seq` in the state file is the batch `seq`. The deploy baseline uses that same `seq` and does not act on the file.

A file with `o=` lines and also a single-order key at the top (`unit`, `units`, `action`, `x`, `z`, `run`, `target`, `on`, `name`, `angle`, `width`) is rejected: `orders rejected: mixed formats`. More than 30 `o=` lines is rejected: `orders rejected: too many orders`. Unknown top-level keys are ignored. `speed=`, `plan=`, `reflex_square=`, `reflex_closing_m=`, `reflex_release_m=` and `reflex_face_m=` are not unknown keys. They may sit next to one order, next to `o=` lines, or on their own. `reflex_square`, `reflex_closing_m`, `reflex_release_m` or `reflex_face_m` on an `o=` line is not the setting. The file must still fit in 4096 bytes.

Python writes a batch with the same temp-file rename as one order. One valid order is still written in the single-order format. Two or more go out as `o=` lines under one `seq`. When a speed is set, `speed=` is the line after `seq`. When a plan is set, `plan=` is the next line.

### Battle speed

`speed=` is optional. It is a finite number from 0.1 to 1 inclusive. 1 is normal speed. There is no pause. Speed 0 freezes the battle and this script's timer with it, because the timer runs on game time. The game then writes no more state, so nothing can tell it to start again.

Lua applies it once per new `seq`, before the orders in that file, in its own pcall. It calls `battle:modify_battle_speed(n)` and logs `battle speed=<n> applied` or `battle speed=<n> FAILED: <error>`. `<n>` is the text from the file. If the call is missing or throws, that line is logged once and the orders in the same file still run. The same `seq` is not applied again.

The script's timer runs on game time, so at speed s Lua reads the orders file every 3/s real seconds (6 s at 0.5).

A file with only `seq`, `speed` and `end` is valid. It changes the speed and gives no order:

```
seq=1793507896189
speed=0.5
end
```

An empty `speed=` is `orders rejected: missing speed`. Anything that is not a finite number from 0.1 to 1 (including 0, NaN and infinity) is `orders rejected: bad speed`, and the orders in that file do not run. `speed` on an `o=` line is not the battle speed.

Python refuses a speed outside 0.1 to 1 before it writes the file. `send_order --speed 0.5` writes a speed-only file. `--speed` may also be added to an order, and the file then has both. If that decision's orders were refused, the speed is still written on its own.

### The plan

`plan=` is optional and top-level. It is one line of the general's plan. The text is everything after the first `=`, so it may contain `=`. It may sit next to one order, next to `o=` lines, next to `speed=`, or on its own with `seq` and `end`:

```
seq=1793507896190
plan=Hold the ridge
end
```

Python makes the text safe before it writes the file: line breaks are removed, any character that is not printable ASCII is replaced with `?`, and the line is cut to 120 characters. An empty plan is left out. Lua keeps at most 120 characters.

Lua logs `plan: <text>` when the text differs from the plan it last logged, before the orders in that file. The same text is not logged again. It does not call the advisor.

**Free text in the advisor box crashes the game** (probed in game, 2026-12-18, PR #78). `show_advisor_message` takes a localisation key and a default message. A key the game already has works. Our own words crash Napoleon. The crash is native, the same kind as `vfs.exists`, so `pcall` does not catch it and the battle script never gets to log a failure. Three calls were tried:

- `show_advisor_message("CreativeAssembly.HB_Lodi_Intro_1", "")`, a key the game knows: works. The advisor shows Lodi's intro line.
- `show_advisor_message("twllm_plan", text)`, a made-up key and our own text: crashes.
- `show_advisor_message("", text)`, as this change first shipped it: crashes, 3 runs out of 3. In all 3 runs of `plan_display`, Napoleon closed right after the plan was written, before the script could log anything.

The advisor only shows text the game already has. Our own words would need our own text entries in a mod pack, which is separate work. No other script call in `data.pack` puts text on screen. Until that exists, the plan is the `plan:` line in the Lua log, next to the orders.

The bridge takes `--display plan|off`. The default is `plan`. `off` never writes `plan=`. With `plan`, the commander decider writes the accepted decision's plan on the file for that decision: with the orders, or on its own when the decision is a hold or every order was refused. The decision log records the plan either way.

`send_order --plan "Hold the ridge"` writes a plan-only file. `--plan` may also be added to an order. A scenario step `{"plan": "Hold the ridge"}` sends a plan and no orders.

## Order validation

The bridge checks every order against the live state before writing the orders file. An order that fails is not written. The bridge logs `order rejected: <reason>` and counts it in `invalid_orders`, plus one count per reason kind in `metrics.json` (`rejections`). The reason is short enough to show back to the general. Nothing else is written for a rejection. A speed on the same decision is still written, with the orders that passed or on its own when every order was refused. A plan is written the same way when the display is `plan`.

- `unit` must be a stable id in our first army (our alliance, army 1). Example: `unit 7: no such unit (we have 6)`.
- A unit marked gone is rejected: `unit 3: gone`.
- A wing may only order a unit it owns. The general may order any of our units. Example: `unit 7: owned by wing right`. A unit listed in no wing belongs to the general: `unit 7: owned by the general`. A missing unit is still `no such unit`.
- The unit must be alive (`men` > 0) and not shattered.
- A routing unit may get `release` or `camera`. It may also get `rally` when that unit's type has rally, or when the type is not in the ability table and this battle has not already refused rally for that unit. The reason names only what that unit may still do: `unit 1: routing (only release, camera, or rally)` or `unit 1: routing (only release or camera)`.
- An ability the unit's type does not list is rejected: `unit 3: no rally ability`. A type with no table entry is allowed, and so is a unit whose type the battle file does not map. See Unit abilities.
- `attack`: `target` must be a stable id in the enemy's first army (army 1 of the other alliance, the same numbers Lua uses), alive, not shattered, and not gone. A gone target is `unit 1: target 2 is gone`. An `attack` for our general (our first-army unit 1, type `cav`) is refused: `the general never attacks: if he dies the army routs`.
- `move`: `x` and `z` each within `max_coord` metres of the map centre (`max_coord` defaults to 1500). `width`, when set, from 10 to 400 m. A move for one of our guns is also refused when the target is level with or ahead of our infantry: project the target and our living infantry onto the axis from our infantry centre to the living enemy first-army centre, and reject if the target is past the median infantry projection minus 60 m (`unit 2 (gun): target is level with or ahead of our infantry; keep guns 80 to 100 m behind the line`). This does not apply to other orders, or when we have no living infantry or no living enemy. A gun already ahead may still be ordered back. A move for our general is refused on the same axis when the target is not at least 80 m behind that infantry line, unless the target is farther from the front than he is now (so he can retreat). Same reason as his attack. `halt`, `release`, abilities and `camera` are allowed. No living infantry or no living enemy skips the general move check.
- A `move` or `attack` for a unit the commander is tracking as in square is refused while living enemy cavalry is within 350 m of it: cavalry with at least 25 men, not routing, not shattered, not gone. Example: `unit 5 is in square with enemy cavalry 180 m away`. Cavalry at 400 m, or none, lets the order through. `halt`, `release`, fire, abilities and `camera` stay allowed.
- A general's `move`, `attack`, `halt` or `detach` for a unit with a living, non-routing enemy infantry or cavalry unit within 90 m is refused: `unit 5 is fighting: it stays where it is`. At 91 m the order is accepted. Fire at will, skirmish and melee stay allowed. While every line unit is fighting, `line_advance` and `line_attack` are refused: `the line is fighting: it stands where it is`. While only some line units are fighting, `line_advance` and `line_attack` do not move or turn the row: the fighting units stay, and each free line unit walks forward in its own lane (see Commander). If no free unit can move, the order is refused: `the line is fighting: no free unit can move up`. `line_shift`, `line_wheel`, `detach` and `rejoin` are refused: `flanking is off for now: the line fights as a group`. A single `move` or `attack` for a line unit is refused with that same reason. Bridge reflexes and automatic orders (square, guns, cavalry, routing units) are not limited by the fighting rule.
- `group_move`: 2 to 8 of our units, no duplicates. Each unit must exist, be ours, and be alive (and not gone, shattered or routing). `x` and `z` use the same map limit as `move`. `width` is 10 to 400 m. The order counts as the movement order for each of its units.
- At most one movement order per unit in a batch. Movement orders are `move`, `group_move`, `halt`, `attack` and `release`. The first that passes the checks above is kept; a later one is rejected. Toggles, abilities and `camera` may be combined with a movement order. A move that was itself rejected does not use up that one slot.
- At most 30 orders in a batch, the same limit as Lua. Orders after the 30th are rejected. The first 30 are still checked against the rules above.

Reason kinds: `no_such_unit`, `gone`, `not_owner`, `dead`, `shattered`, `routing`, `no_such_target`, `target_gone`, `target_dead`, `target_shattered`, `off_map`, `bad_width`, `second_movement`, `too_many`, `no_ability`, `gun_forward`, `general_exposed`, `line`, `in_square`, `fighting`.

## Unit abilities

Not every unit has every ability. The table is `src/tw_general/data/unit_abilities.json`, keyed by the unit type in the battle file (for example `Inf_Line_Austrian_German_Fusiliers`). Each value is the ability names that type can be offered, in menu order. A key that starts with `_` is a note, not a unit type. No entry means every ability is still allowed. An empty list means the type was probed and has none of the menu abilities.

The test1 entries come from the ability probe. The probe tests each unit in its starting state, before any move:

| Type | Abilities |
| --- | --- |
| `Gen_Johann_Beaulieu` | rally |
| `Art_Foot_Austrian_12_lber` | unlimber |
| `Inf_Line_Austrian_German_Fusiliers` | square_formation, fire_and_advance |
| `Inf_Light_Austrian_Grenzers` | light_infantry_behaviour |
| `Inf_Gren_Austrian_German_Grenadiers` | square_formation, fire_and_advance |
| `Inf_Militia_Austrian_Landwehr` | none |

`unlimber` on a gun depends on whether the gun is limbered. The 12-lber starts the battle unlimbered, so the probe refuses `unlimber`, and the table still lists it. The same order was applied in the gate battle after the gun had moved and limbered. The file's `_note` says the same.

`bridge --battle test1` (the default) reads `eval/battles/test1.json`. Alliance numbers are the ones in the state file: 1 is the first side, 2 is the second. Which of those we command is the battle file's `our_side`. On test1 that is alliance 2. Unit 1 is that side's first unit. The commander checks abilities before it writes an order. The scenario decider does not, so a probe can order every ability even after the table is filled.

On a commander report, each of our living units gains the list after its status and before the nearest enemy: `a2.1.3 inf 100% (20,0) ok abilities: square_formation, fire_and_advance near ...`. `abilities: unknown` means no table entry. `abilities: none` means the entry is an empty list. That same report is what the next request shows. `commander menu` says abilities depend on the unit and points at the report.

When the game refuses an ability, Lua logs the attempt and then the game's own failure, on two lines with the same seq and the same unit: `order seq=9 unit 3 ability=rally` and `order seq=9 FAILED: ... unit '3' does not support this special ability`. The bridge pairs those lines and remembers the refusal for the rest of the battle. It does not change the table. The next report adds `unavailable: rally`, and a later order for that ability is rejected with `unit 3: no rally ability`. A refusal of `unlimber` is not remembered. That ability depends on whether the gun is limbered, so one refusal must not mark it unavailable for the rest of the battle. Every other refusal is remembered as before.

`eval/scenarios/ability_probe.json` orders `square_formation`, `fire_and_advance`, `wedge_formation`, `unlimber`, `rally` and `light_infantry_behaviour` on each of our units in test1. Square, wedge, unlimber and light infantry mode are ordered twice, so a unit that has the ability ends as it started. The other two are ordered once. Each order waits for the next battle state, which is when Lua has logged the result. The scenario sets `record_unsupported`: a `FAILED` line that says `does not support` does not fail the run, and it counts as handled so the scenario can finish. A `tick ERR` line does not fail this scenario, and neither does a reflex line, so a refusal cannot stop the probe by making the next engine call fail or by tripping the square reflex. Any other failure still fails the run. The probe tests units in their starting state.

`eval/scenarios/french_ability_probe.json` does the same on `eval/battles/french_probe.json`. That battle sets `our_side` to 0, so the probe commands the player side, and its first side is one of each French type the gate battles use. The clock still belongs to the AI, so it holds while the units are in their starting state. The French rows of the ability table are filled from that run's log. They are not in the table until that in-game run.

Fill a type's row from the probe that ordered it: the test1 probe for the Austrian types already in the table, the French probe for the French types. Write an entry only when every menu ability was ordered for that type. List the ones the log did not refuse. Keep `unlimber` on a gun even when the starting-state probe refuses it. If every other ability was refused too, the gun's entry is still `["unlimber"]`. If a type that is not a gun refused every ability, the entry is `[]`. Leave a type out when the probe did not finish it. The French rows stay out of the table until the French probe has been run in game.

### `twllm_state.txt`

```
tick=12
last_seq=1793507896188
u=2,1,1,536.2,362.8,24,120,90.0,inf,0,0,30
...
end
```

- `tick`: ticks since deploy.
- `last_seq`: the last order ID Lua handled (text, exactly as Python wrote it), or empty.
- One `u=` line per unit: `alliance,army,index,x,z,men_alive,initial_men,bearing,type,routing,shattered,ammo,gone`. x, z and bearing are to 0.1 m. A field that can't be read is empty, so the columns stay put. New fields go **on the end** of the line so old readers keep working. A 12-field line (no `gone`) is still read, and that unit is not gone.
- `index` is the unit's stable id for the whole battle: the place it had in that army's list at the first scan. It does not change when a later unit leaves and the game's list shifts up. See "Stable unit ids".
- `gone` is `1` when that unit has left the field, otherwise `0`. A gone unit keeps its old `index`. Lua writes its last known x and z, `men_alive` 0, and the type and starting men it had. Python shows it as gone and refuses orders to it.
- `reflex=<unit>,<square|unsquare|face>` on the tick the cavalry-square reflex forms or leaves square, or the face reflex turns a unit. `unit` is our army's stable id. Several lines are allowed. A bad `reflex=` line is skipped and counted, the same as a bad `u=` line. See "Cavalry square reflex" and "Face the enemy reflex".

## Stable unit ids

A unit's number used to be its place in the game's unit list. When a unit left the field, every unit after it moved up one place, so orders, controllers, the square reflex, the face reflex and abilities hit the wrong unit.

Each army now keeps a stable id per unit: the list place at the first scan. Lua records that place plus a fingerprint (`is_cavalry` / `is_infantry` / `is_artillery` and `initial_number_of_men`) and the last known position. It does not match units by object identity. While the list length stays the same, each stable id keeps its current list place if the fingerprint still matches. When the list length changes, Lua rescans the list and matches each current unit to a living stable id by fingerprint, then by nearest last position. A stable id that nothing matches is marked gone for the rest of the battle.

Orders, controllers, attack targets, the square reflex, the face reflex, abilities and the state file all use the stable id. An order for a gone unit is refused and logged (`unit N is gone` / `target N is gone`). The state file keeps writing every stable id, including gone ones.

## Cavalry square reflex

Infantry forms square without waiting for the general. Each tick applies orders, then this reflex, then writes the state file. Reflex lines in that file are the actions from this tick. The whole reflex is in its own `pcall`. A square or unsquare call that fails stops later square and face calls on that tick, and skips the state write. Other failures still do not stop the remaining units, and they do not stop the state write.

Settings are plain Lua locals at the top of the battle script:

| Setting | Default | Meaning |
| --- | --- | --- |
| `square_trigger_m` | 120 | Enemy cavalry at or inside this distance can trigger square if it is also closing |
| `square_close_m` | 60 | Enemy cavalry at or inside this distance triggers square even when it is not closing |
| `charge_closing_m` | 15 | Cavalry farther than `square_close_m` must also be at least this many metres closer than last tick |
| `square_release_m` | 350 | Leave square only after no enemy cavalry that still counts has been inside this distance |
| `square_release_ticks` | 4 | How many ticks in a row that has to be true |
| `square_cooldown_ticks` | 3 | After leaving square, that unit does not leave again until this many ticks have passed. The same wait applies before a cancelled reflex square may form again |
| `square_infantry_m` | 120 | Do not form square while living enemy infantry is this close, unless charging cavalry is within `square_close_m`. A unit already in square leaves when infantry is this close and no living enemy cavalry is within `square_infantry_cav_m` |
| `square_infantry_cav_m` | 250 | Cavalry this close blocks the infantry-near leave |
| `square_min_cav_men` | 25 | Enemy cavalry with fewer living men than this does not trigger square, and does not keep a square |

Only units whose type has `square_formation` in the ability table may be asked to form or leave square. At the start of a battle the bridge first removes any leftover `twllm_square_units.txt`, then writes that file in the game root when the ability table and the unit mapping are both known, one line: `square=3,5,6` with those unit indexes. `square=` with nothing after it means no unit may square, and is written only when the mapping is known and none of those units can form square. An empty ability table or an empty unit mapping is unknown: the bridge writes no file, removes an old one, and logs one line saying why. Lua reads that file in `twllm_read_square_units`, not in the orders parser, and logs `square units: 3,5,6` when the read succeeds. A missing or garbled file is not an error: the reflex keeps today's behaviour and logs `square units: unknown` once. A unit that is not on the list is left alone, both for forming square and for leaving it.

Our side is the Lua alliance named by `TWLLM_OUR_ALLIANCE` (1 or 2), army 1. Their side is the other alliance, army 1. When that setting is missing or not 1 or 2, Lua logs one line and uses today's side: we are alliance 2 and they are alliance 1. The battle file's `our_side` is the XML id, one less than the Lua index. Unit numbers here are stable ids (see "Stable unit ids"). A unit of ours is checked when it is infantry, alive (`men` > 0), not routing and not shattered. If `is_shattered` or `is_routing` is missing or throws, that answer counts as no. Napoleon has no `is_shattered` in this battle, and the state writer already leaves a failed flag empty. An enemy cavalry unit triggers square when it has at least `square_min_cav_men` living men, is not routing, and either is at or inside `square_close_m`, or is at or inside `square_trigger_m` and the straight-line gap has shrunk by at least `charge_closing_m` since the previous tick. The reflex does not form square while any living enemy infantry unit is within `square_infantry_m`, unless a charging cavalry unit is within `square_close_m`. It does not form square when any living enemy unit is within `square_melee_m` (35 m). Our infantry walking toward cavalry that is standing still counts: closing is the change in the gap, not only the cavalry's own move. The first tick has no previous positions, so it never forms square. At exactly 120 m and exactly 15 m of closing, it does. A cavalry unit closing fast at 200 m does not trigger square. Among several cavalry that qualify, the log names the one that closed the most, then the nearest, then the lowest index.

Forming square calls `perform_special_ability("square_formation")` on a controller for that unit. If this reflex or an earlier order already took control, that same controller is reused, so a later order from the general still finds it. The first time, it creates one the same way an order does (`create_unit_controller`, `add_units`, `take_control`).

`square_formation` is a toggle. The script remembers which units are in square, whether the reflex or the general put them there, and toggles those, once, to leave. Leaving happens when no enemy cavalry with at least `square_min_cav_men` living men, not routing and not shattered, has been within `square_release_m` for `square_release_ticks` ticks in a row. A remnant, routing or shattered cavalry unit does not keep the square. A cavalry unit at exactly 350 m is still inside, so the quiet count resets. A cavalry unit whose position cannot be read also resets it, but only when it still has at least `square_min_cav_men` living men and is not routing or shattered. A unit already in square, whether the reflex or the general put it there, also leaves when living enemy infantry is within `square_infantry_m` and no living enemy cavalry is within `square_infantry_cav_m`. That leave uses the same toggle, retry and cooldown, and does not wait for the quiet ticks. Cavalry within 250 m keeps the square even when infantry is near. After a leave, that unit cannot leave again until `square_cooldown_ticks` ticks have passed, so a short gap in the cavalry does not flicker the formation. The first leave of the battle is not delayed by the cooldown. Lua logs `reflex: unit N leaves square`, or `reflex: unit N leaves square (infantry near)` for the infantry leave.

If the general orders `square_formation` for a unit while cavalry is near, that square stays until the cavalry has gone for the same release ticks. A `move`, `attack` or `halt` still takes the unit out of square at once. After the reflex leaves a general's square, the unit is eligible to form square again.

A `move`, `attack` or `halt` for a unit we track as in square (`in_reflex_square` or `general_square`) first toggles it out of square (`perform_special_ability("square_formation")`, the same call the reflex uses, inside the order's pcall). A unit coming out of square ignores that order on the same tick, so Lua holds it and gives it on the next tick. Lua logs `unit N leaves square for <action>`. One held order is kept per unit. A newer `move`, `attack` or `halt` for that unit replaces it. `release` clears it. `square_formation` also clears it, then that toggle runs. Camera and the mode toggles leave the held order in place. Tracking is cleared as before. A cancelled reflex square still waits `square_cooldown_ticks` before it may form again, so the reflex does not put the same unit straight back into square. A `square_formation` order on a unit already in square is one toggle only: that order is the leave, and it is not toggled a second time. Release, camera and the mode toggles do not cancel a reflex square, and they do not hand a square the general ordered back to the reflex.

`reflex_square=0` on a new `seq` turns the reflex off until `reflex_square=1`. The default is on. While it is off the script still remembers positions and who is in a reflex square, and it does not form or leave. An empty value is `orders rejected: missing reflex_square`. Anything other than `0` or `1` is `orders rejected: bad reflex_square`, and the orders in that file do not run. The same `seq` is not applied again. A file with only `seq`, `reflex_square` and `end` is valid:

```
seq=1793507896191
reflex_square=0
end
```

`reflex_closing_m` is a test setting, top-level like `reflex_square`. It replaces `charge_closing_m` from that tick on, until another file sets it. The value is a finite number from 0 to 50 inclusive. 0 means any closing, including a gap that did not grow, so a scenario can form square by walking our own infantry toward cavalry that is standing still. Lua logs `reflex closing=<text>` with the text from the file. An empty value is `orders rejected: missing reflex_closing_m`. Anything outside 0 to 50, or not a finite number, is `orders rejected: bad reflex_closing_m`, and the orders in that file do not run. It may sit next to one order, next to `o=` lines, or on its own. On an `o=` line it is not the setting.

```
seq=1793507896192
reflex_closing_m=0
end
```

`reflex_release_m` is a test setting, top-level like `reflex_closing_m`. It replaces `square_release_m` from that tick on, until another file sets it. The value is a finite number from 0 to 1000 inclusive. The battle default stays 350. A smaller value lets a scenario treat cavalry that is still nearby as gone, so the reflex leaves square where the infantry already stands. A later `move`, `attack` or `halt` takes a unit out of square, then runs on the next tick, so a scenario can leave square by ordering a move. Lua logs `reflex release=<text>` with the text from the file. An empty value is `orders rejected: missing reflex_release_m`. Anything outside 0 to 1000, or not a finite number, is `orders rejected: bad reflex_release_m`, and the orders in that file do not run. It may sit next to one order, next to `o=` lines, or on its own. On an `o=` line it is not the setting.

```
seq=1793507896193
reflex_release_m=50
end
```

Every action is logged:

```
reflex: unit 3 square (cav a1.1.2 at 84 m, closing 22 m)
reflex: unit 3 leaves square
reflex: unit 3 leaves square (infantry near)
```

The number after `cav a` is their Lua alliance. It is 1 when we command alliance 2, and 2 when we command the player.

Distances in the log are whole metres. The state file gets `reflex=3,square` or `reflex=3,unsquare` on that tick. The report shows `unit 3 formed square (reflex)` or `unit 3 left square (reflex)` on the tick it happened, and omits the line when nothing happened.

A failing `perform_special_ability` (a unit with no square, or the call throws) is logged as `reflex: unit 3 square FAILED (1 of 5): <error>`. That unit is skipped for 3 ticks, then tried again. A failed leave keeps the unit tracked as in square. Five failures in a row log `reflex: unit 3 square gave up` once and skip that unit from then on. A success resets the count. A unit the game refuses square is skipped for the rest of the battle. Any failed square or unsquare call, including a refusal, stops later square and face calls on that tick and skips the state write. Lua logs `tick N skipped after a refused ability`. The next tick runs normally. The battle keeps going.

If a side's unit count is not a finite number, the reflex skips that tick instead of stopping the battle. It logs `reflex: skipped, unit count unreadable` once per battle. The next tick logs `reflex: unit count readable again` when the count is a number, or `reflex: unit count still unreadable` when it is not. Positions are not updated on a skipped tick. The state file is still written.

`eval/scenarios/cavalry_square.json` runs this on test1. Austrian grenadiers (unit 6, they can form square) run to about 110 m south of the French dragoons, face them and turn fire at will on. The French cavalry does not charge on its own. Once the grenadiers have closed 500 m, the scenario waits up to 3 minutes for a charge. That wait is optional: if the dragoons do not charge, the run continues. It then writes `reflex_closing_m=0` with no move, so the square forms where the unit stands. It points the camera at the grenadiers, waits 3 s, and takes a screenshot. It writes `reflex_release_m=50` and `reflex_closing_m=15` in one file: the dragoons at about 112 m count as gone, and after the quiet ticks the reflex leaves square. Closing is 15 and nobody is moving, so the square does not form again. The camera returns to the grenadiers, waits 3 s, and a screenshot follows. It writes `reflex_release_m=200` and does not wait for another square. Forming square again after the cooldown is covered by the Lua tests. Then unit 6 walks 150 m south with `reflex_closing_m` set back to 15 on that same order, and must move at least 30 m within 60 s. The run needs `--total-seconds 900`.

`eval/scenarios/square_then_move.json` runs on test1. It orders `square_formation` on infantry unit 3, waits about 10 s, then orders a move 60 m away. The unit must move at least 30 m within 30 s. That checks that a later move takes a squared unit out of square and then walks on the next tick.

`eval/scenarios/square_release.json` runs on test1. It orders `square_formation` on infantry unit 3 with no cavalry near, then checks that the unit leaves square within a few ticks (`reflex=3,unsquare` or the Lua log line `reflex: unit 3 leaves square`).

## Face the enemy reflex

Infantry turn to face a nearby enemy without waiting for the general. Artillery is left out for now: a move to the gun's own spot has not been checked in Napoleon, and it may limber the gun and stop firing. Guns can come back in a follow-up once that is tested. Each tick applies orders, then the cavalry-square reflex, then this reflex, then writes the state file. The whole reflex is in its own `pcall`. One unit's failure does not stop the others, and it does not stop the state write.

The general is cavalry in the state file, so skipping cavalry leaves him alone. Unit numbers here are stable ids (see "Stable unit ids"). A unit of ours is checked when it is infantry, alive (`men` > 0), not routing and not shattered. If `is_shattered` or `is_routing` is missing or throws, that answer counts as no.

The reflex picks the nearest living, non-routing enemy that is not cavalry, at or inside `reflex_face_m` (default 150 m). Cavalry is ignored. Among several at the same distance, it picks the lowest index. If the unit's `bearing` is more than 35° off the direction to that enemy, it turns in place: `goto_location_angle_width(own position, angle_to_enemy, width, true)`, so the turn is at a run. 0 faces +z, clockwise, the same as `bearing`. The width is the width of that unit's last move order if the move had one, otherwise 90.

It turns only when all of these are true:

- the unit stood still since the last tick (moved under 3 m)
- the unit is not in square, whether the reflex or the general put it there
- the unit has not been released
- the unit's last move, attack or halt was not an attack
- no living enemy is within 20 m
- at least 15 s of game time have passed since that unit last turned

The first tick has no previous position, so it never turns. At exactly 150 m it can turn. At exactly 35° off it does not. At exactly 20 m an enemy counts as melee and it does not turn.

A `move` or `halt` for that unit stops the reflex until the unit stands still again. The order tick itself does not count as standing still, so the reflex does not fight the general's order on the tick it arrives. An `attack` stops it until the general gives that unit a `move` or `halt`: after `attack_unit` the unit stops at about 90 m to shoot, so standing still is not a reason to turn. Camera and the mode toggles do not stop it.

A `release` hands the unit back to the game's AI and sets a released flag. The reflex skips that unit, so it does not take control again. The general's silence fallback sends the same release orders. A later `move`, `attack` or `halt` for that unit clears the flag.

If this reflex or an earlier order already took control, that same controller is reused. The first time, it creates one the same way an order does (`create_unit_controller`, `add_units`, `take_control`).

`reflex_face_m` is a test setting, top-level like `reflex_closing_m`. It replaces the face distance from that tick on, until another file sets it. The value is a finite number from 0 to 300 inclusive. 0 turns the reflex off. The battle default stays 150. Lua logs `reflex face=<text>` with the text from the file. An empty value is `orders rejected: missing reflex_face_m`. Anything outside 0 to 300, or not a finite number, is `orders rejected: bad reflex_face_m`, and the orders in that file do not run. It may sit next to one order, next to `o=` lines, or on its own. On an `o=` line it is not the setting.

```
seq=1793507896194
reflex_face_m=0
end
```

Every turn is logged:

```
reflex: unit 3 face 0 (enemy a1.1.3 at 110 m, off 180 deg)
```

The number after `enemy a` is their Lua alliance. Distances and angles in the log are whole numbers. The state file gets `reflex=3,face` on that tick. The report shows `unit 3 turned to face (reflex)` on the tick it happened.

A failing turn is logged, `reflex: unit 3 face FAILED: <error>`, and that unit waits the same 15 s before trying again. The battle keeps going.

If a side's unit count is not a finite number, this reflex skips that tick. The cavalry-square reflex already logs the skip.

`eval/scenarios/face_enemy.json` runs this on test1. It writes `reflex_face_m=0` so Austrian infantry unit 3 can run toward a spot about 110 m south of the French grenadiers. Once the unit has closed 600 m it halts, then a second move to the same spot with angle 180 turns it south, away from the grenadiers. After that facing check and a halt, it writes `reflex_face_m=150`. The unit is standing still, so the reflex should turn it to face the grenadiers. The run checks that its bearing ends within 35° of north, then takes a screenshot.

## Battles we generate

The game's own Custom Battle menu can't run our script, so we make our own battles.

- A battle is described in `eval/battles/<name>.json`: map preset, climate, `"opponent"` (`"ai"` or `"none"`, and `"none"` when the field is left out), `"timeout_winner"` (the alliance id written as `<timeout_winning_alliance_index>`, `1` when left out), `"our_side"` (`0` or `1`, and `1` when left out), and per side the faction, deployment zone, units (type key and position), and `"aggression"` (`0` or `1`). Left out, the first side's aggression is 1 and the second side's is 0. Python turns it into a battle XML. The gate battles are test2, test3, test4 and ai_attacks. test1 stays as on main, because every scenario uses it. What each setting does in Napoleon, and how wins are counted, is below and in `eval/gate.md`.
- `"our_side"` is the XML alliance id we command. `0` is the first side, which Napoleon always treats as the player, and Lua reaches it with `alliances():item(1)`. `1` is the second side, Lua `item(2)`, which is who we command when the field is left out. `test_run`, the bridge and the commander read this from the battle file. There is no second flag to keep in step with it.
- Output goes to `<game>\data\twllm_battles\<name>\`: `<name>.xml`, plus `<name>.battle_script`, a copy of `game/napoleon/lodi_battle.battle_script`. The copy's first line is `TWLLM_OUR_ALLIANCE = 1` or `2` (the Lua index, one more than `our_side`). The next line is `TWLLM_OPPONENT = "ai"` or `"none"`. The XML's `<battle_script>` is `<name>`. Loose files there load with no pack edit.
- Alliance `id="0"` is the first side (always the player) and `id="1"` is the second (always the game's battle AI). In Lua those are `alliances():item(1)` and `item(2)`, the same as Lodi. `<non_playable />` is written on alliance 1 so the file matches the one that already works. Napoleon ignores that tag for who plays. On test1 the first side is French and the second is Austrian. On the gate battles the armies are arranged the other way, so Claude's enemy matches each battle's description.
- XML `<position x y>` maps to game x/z. The game nudges units at deploy, so the state file, not the XML, is the truth.
- To play one, `user.script.txt` gets the line `game_startup_mode battle data/twllm_battles/<name>/<name>.xml;`. That file is UTF-16 LE with BOM and CRLF line endings. Every other line in it is kept, and a backup is made before the first change. Removing the line puts the game back to its normal menu.
- Reference output: `tests/fixtures/battles/test1.xml`, the file that worked in game on 2026-11-01 (script renamed from `twllm_test` to `test1`).

### Showcase clips

`showcase_march` is a short staged battle for a portfolio clip. Claude commands the player. Two of our line infantry start a little uneven, march out as one line, stop in front of a single enemy line infantry unit of the same strength, and fire. There is no cavalry or guns besides each side's general, kept well behind its own army. The enemy unit stands about 250 m in front of our line, so the march and the firing fit in a short clip. `timeout_winner` is 1, so the clock favours the enemy, the AI holds, and waiting does not win. The overlay shows Claude's quoted plan and the line orders in plain words.

Run it with the overlay on, and start the general beside it:

```
python -m tw_general.controllers.test_run --battle showcase_march --decider commander --full-battle --max-minutes 5 --windowed --overlay
python -m tw_general.controllers.commander auto --model haiku --every 10
```

`showcase_square` is the clip for the square reflex. Two of our line infantry stand side by side, and one enemy dragoon unit starts about 250 m in front of them. `timeout_winner` is 0, so the clock favours us and the enemy AI has to charge. When the cavalry closes, the Lua reflex forms square without waiting for Claude, and takes the units out of square once the threat is gone.

```
python -m tw_general.controllers.test_run --battle showcase_square --decider commander --full-battle --max-minutes 4 --windowed --overlay
python -m tw_general.controllers.commander auto --model haiku --every 10
```

### What the battle file does in Napoleon

Confirmed in game, 2026-12-18. Napoleon has no AI planner. `create_ai_unit_planner` is nil, so the script does not call it.

Alliance 0 is always the player. Putting `<non_playable />` on the French, or on both sides, left the Austrians moving like the AI and the French standing still (`probe_ai_french` and `probe_ai_both`, vanilla, 6 minutes). The battle file can no longer choose that tag. It stays on alliance 1.

`aggression` is `campaign_ai_battle_hints` on that side. Left out, the French get 1 and the Austrians get 0. Aggression 1 on both sides, while the Austrians still won when time ran out, did not make the AI attack: in `probe_ai_both` they closed their line to about z=-360 and held for 6 minutes.

`timeout_winner` is who wins when the clock runs out. The default is 1, the Austrians, so the AI can hold and still win. `ai_attacks` is test1's units with `timeout_winner` 0 and Austrian aggression 1. In vanilla that is the game's AI (the Austrians) against an idle French side. Confirmed on an 8 minute run: the Austrians marched from z=-360 to the French line (z=320-350) and the fight was starting when time ran out (French 588 to 584). The AI attacks when waiting would lose.

`ai_attacks` is the reference battle for that. test1 is unchanged, because every scenario uses it and an attacking AI would break those scenarios. test2, test3 and test4 set `our_side` to 0 and `timeout_winner` to 0. Claude commands the player, and the AI has to attack because waiting would lose. The armies are arranged from Claude's side: on test2 the enemy is cavalry-heavy, on test3 the enemy has the guns and we have none, and on test4 both sides are a full army with the French mix as the enemy. Load logs both numbers, for example `our side: xml 0 (lua alliance 1)`. A missing or bad `TWLLM_OUR_ALLIANCE` logs `our side: missing or bad, using xml 1 (lua alliance 2)` once and commands that side.

`"opponent": "ai"` asks the deployed script to log the other side's positions (their army). When `our_side` is 1, that is still the first side. When `our_side` is 0, it is the AI. `"none"`, or a script with no setting, logs `opponent: off` and writes no positions. The lines in `lua_log.txt`:

```
opponent: ai
opponent: positions 1=(0.0,450.0) 2=(250.0,380.0)
opponent: off
```

`opponent: positions` is written at deploy, then on every tick for about a minute (20 ticks of the 3 s timer), then once a minute, and only when the battle file asks. Compare the first of those lines with the one about a minute later. A coordinate that has moved more than a few metres means that unit advanced.

## Phase 0: bridge (done, 2026-10-31)

Gate: a Python file makes one unit move in battle. Passed with #12, #15 and #17.

- **Python `send_order`** (`python -m tw_general.controllers.send_order`): writes one valid order and prints what it sent. Exits with code 2 if the game folder doesn't exist.
- **Lua tick** (every 3 s after `Deployed`): read orders → parse → act only on a new `seq` → check the unit index → take control the first time → `goto_location` → write the state file. An orders file that already exists at deploy is recorded as the baseline and **not** acted on.
- Follow-ups: Lua CI that imitates Napoleon's Lua (#19); release order (#20).

## Phase 1: read the battlefield

Gate: **the report Python builds matches what's on screen**, checked by Nathan pausing a battle and comparing.

### Lua: richer state

Each `u=` line gains, in this order after `men_alive`: `initial_men`, `bearing` (degrees), `type` (`cav`/`inf`/`art`/`other`), `routing` (0/1), `shattered` (0/1), `ammo`. Each read in its own pcall. A field that fails to read is written as empty (`,,`), not dropped, so columns stay in place. No `is_idle` (it doesn't exist in Napoleon).

### Python: state reader

- A repository reads `twllm_state.txt` and returns the raw text, or nothing if the file is missing or has no `end` line.
- A parser turns it into a Pydantic `BattleState`: `tick`, `last_seq`, and a list of `Unit` (alliance, army, index, x, z, men, initial_men, bearing, type, routing, shattered, ammo, gone). A missing `gone` field means not gone. A bad `u=` line is skipped and counted, not fatal.
- Which alliance is ours is the battle file's `our_side`. Left out, alliance 2 is ours, as on test1 and Lodi. `0` commands the player (Lua alliance 1) so the game's AI is the opponent.

### Python: report builder

A service turns `BattleState` into a short text report for Claude (and people). It must include:
- each of our units: index, type, strength as a % of starting men, position, and status (routing / shattered / ammo low). A gone unit is listed as `a2.1.3 inf gone`. When the commander is running, a living unit's line also lists that unit's abilities (see Unit abilities)
- each enemy unit, the same way, including gone enemies
- the **nearest enemy** to each of our units, with distance in meters and rough direction (N/NE/E/... using +z as north). Routing enemies are skipped. When that unit's bearing is known, the line also says whether the enemy is on its `front` (within 45° of facing), `left`, `right` or `rear` (more than 135°), for example `near a1.1.4 85m N (on left)`. A missing bearing leaves the tag off.
- simple flags: a unit with enemies within 150 m, enemy cavalry within 300 m of our infantry, our units below 50% strength, and a `flanked:` line of our units whose nearest living enemy (the same one as `near`, routing skipped) is within 150 m on a side or rear (`a2.1.6 left by a1.1.4 85m`; `flanked: none` when there are none). A `cavalry:` line says `none`, or each spare cavalry unit and what it is doing (`a2.1.8 waiting`, `charging a1.1.3 (flank)`, `countering a1.1.8`, `pulling back`, `recovering`). Entries are closest first, at most 8, then `+N more`. A unit with no bearing is left off that line. An `idle:` line names our infantry and guns that have stood unused: not routing or gone, and over the last 20 game ticks they have not moved 10 m, lost men, used ammo (rounds per living man), or changed state, while some living enemy is within 500 m of any of our units (`idle: a2.1.4 a2.1.7`; `idle: none` when there are none). Idle time is counted from `state.tick`, so skipped reports still count. An accepted order for a unit clears its idle count. A `guns_threat:` line names our living guns that have a living enemy cavalry unit within 250 m (`guns_threat: a2.1.2`; `guns_threat: none` when there are none). A `battle:` line says whether we are winning, losing or even, from our living men divided by theirs, all units (`battle: winning (ours 640 men, theirs 410, ratio 1.56)`). The word becomes `winning` above 1.15 and `losing` below 0.85; otherwise it keeps the previous word, and it starts as `even`.
- When the commander is running, a `situation:` line every decision: who the game clock favours from the battle file's `timeout_winner` and `our_side`, and, whenever we do not have more than twice their men, that waiting does not win (`game clock favours us, but waiting does not win (need 2x or a rout)`, `clock favours enemy; waiting does not win (need 2x or a rout)`, or `clock unknown; waiting does not win (need 2x or a rout)`). Living men and the ratio (`men 799 v 775 (1.03x)`), and time left on the run's cap (`4:10 left`). Time left is real seconds since the first commander request, not the tick count. The state file has no battle phase, so that first request is the start. The cap is `--max-minutes` on the bridge (test_run passes its own `--max-minutes`); 25 minutes is the fallback. An `opportunities:` line appears only when there is at least one opening, at most 3, or at most 2 when the situation line is long, each opening kept short: an enemy gun with no enemy infantry or cavalry within 150 m, and no further from our line centre than the nearest enemy infantry plus 100 m (`gun a1.1.6 unguarded: line_attack a1.1.6`), an enemy that lost 30% of its men in 60 s (`a1.1.3 wavering 30%: line_attack a1.1.3`), or spare cavalry with no enemy cavalry within 300 m. There is no open-flank opening. The two lines together stay under about 200 characters on a typical tick.
- army totals for both sides (men now / at start)

The report stays small, aiming for under 2,000 tokens for a 40-unit battle, because Phase 3 sends it every tick.

A commander request does not always send that full report. The first request, every 5th request for that commander (`--full-report-every`, default 5), and the request after a wing's units change or an assign, send the full report and say `report: full`. Other requests send a change report and say `report: changes since request N`, where N is that commander's previous request. A unit line appears only when the unit moved 10 m or more, lost 5% or more of its men, changed routing, square, ammo-low or gone, or is named on `within150`, `cav300`, `flanked`, `below50`, `idle` or `guns_threat`. Other of our units collapse to one line, `unchanged: a1.1.3, a1.1.4, ...`. Other enemy units collapse to `enemy unchanged: N units`. Men totals, `within150`, `cav300`, `flanked`, `cavalry`, `below50`, `idle`, `guns_threat`, `battle`, `situation`, `opportunities` (when present) and reflex lines always appear. Each commander, including each wing, compares with its own last request.

### Tests and fixtures

- Save real `twllm_state.txt` files from battles into `tests/fixtures/` (at least: start of battle, mid-fight, someone routing).
- Parser tests on those fixtures, plus broken input (no `end`, bad lines, empty fields).
- Report snapshot tests: report built from each fixture matches a saved snapshot.
- Distance and direction math has its own unit tests.

## Test loop (2026-12-17)

Commands (run from the repo with the venv's Python):

- `python -m tw_general.controllers.deploy --battle test1`: writes the battle XML and `game/napoleon/lodi_battle.battle_script` into `<game>\data\twllm_battles\test1\`. Before overwriting a file the first time, it copies it to `<game>\twllm_backups\<same path>`.
- `python -m tw_general.controllers.bridge --run-dir <folder>`: the bridge loop. Every 0.5 s it reads `twllm_state.txt`; on a new state it saves a snapshot, builds the report, asks the decider, checks each order against the live battle (see Order validation), and writes every order that passes in one file. One order keeps the single-order format; several are `o=` lines under one `seq`. `--display plan` (the default) writes the decision's plan into that file; `--display off` leaves it out. It stops when `<folder>\stop` exists. Deciders: `scripted` (the default; moves our unit 1 halfway to the map centre once), `scenario` (with `--scenario`), `commander` (a live session through files; see Commander), or `vanilla` (writes no orders, so the game's AI keeps our side). `--battle test1` (the default) is the battle file the commander uses to map units to types (see Unit abilities). `--max-minutes` (default 25) is the battle time cap the situation line counts down from. The scenario decider does not apply that table. No decider calls an API.
- `python -m tw_general.controllers.test_run --battle test1`: the smoke test. It refuses to start if Napoleon is already running. `--decider commander` uses the commander decider instead of `scripted`. `--decider vanilla` is only for a full battle. `--windowed` sets `gfx_fullscreen false;` in `preferences.script.txt` (UTF-16 LE with BOM) before launch and restores the original bytes afterwards, including when the run fails. `--overlay` starts `python -m tw_general.controllers.overlay --run-dir <run>` and stops it at the end. If the overlay dies or writes that it could not open its window, `summary.txt` adds `overlay failed`.
- `python -m tw_general.controllers.overlay --run-dir runs/<run>`: a borderless, always-on-top, click-through parchment dispatch over the game's client area, left of the window and below the game's advisor box (260 px down at 1080p, scaled to the client height). Before it opens the window, if `TCL_LIBRARY` / `TK_LIBRARY` are unset and `<sys.base_prefix>/tcl/tcl8.6` and `tk8.6` exist, it sets them to those folders. If the window still cannot start, it writes one line `overlay: could not open window: ...` to stdout and exits. It re-reads `decisions.jsonl` every second and shows Claude as Commanding General: the current plan in quotes and signed, then under `Claude's orders` the last 5 commands across decisions, oldest to newest, in plain English: Claude's own orders, the bridge's marked orders (for example `Unit 3: forms the line at (-70, 205)`, or `The line marches to its position`), and in-game reflexes (for example `Unit 6: forms square against cavalry`). Unknown marks fall back to the plain order text. Then refused orders as `Refused by the staff:` with the reason cut at about 90 characters, and a status line. The panel stays the same width and is still capped at 40% of the client height. Once there is a decision the status is `Decided in N s`, rounded to whole seconds. `Claude is studying the field…` appears as a second line only when the newest request's id is at least 2 higher than the latest decision's id. A missing file, a request-only file, or a half-written file with no complete decision shows the header and `Claude is surveying the battlefield…`. While it runs it logs the foreground window class every 5 s to `overlay_focus.txt`.
- `python -m tw_general.controllers.gate_report`: prints wins, losses and draws from the full-battle table. See `eval/gate.md`.
- `python -m tw_general.controllers.commander`: the live session's tool (`wait`, `send`, `menu`, `playbook`, `status`, `auto`). See Commander.

### Smoke test steps

`bridge_started` → `game_launched` (Napoleon.exe appears, 90 s limit) → `script_loaded` (240 s limit) → `deployment` (clicks Start Battle, again every 10 s) → `battle_started` → `state_written` → `order_sent` → `order_applied` → `unit_moved` (the unit is 10 m or more from where it was when the order was applied). Pass = `unit_moved`.

It fails fast when Napoleon.exe or the bridge exits, a Lua line contains `tick ERR`, `baseline ERR` or the order's `FAILED`, the Lua log is silent for 60 s once the script is loaded, or 420 s pass. When Napoleon.exe exits, `summary.txt` adds one crash line: the last Lua log line, seconds since `Deployed`, and the last Start Battle click (seconds from the start of the run). Whatever happens, it stops the bridge, kills the Napoleon process it started, and removes the `game_startup_mode` line. Before launching it moves any leftover `twllm_state.txt` aside, so the bridge never acts on an old battle.

### Full battles (#70)

`test_run --full-battle [--decider scripted|commander|vanilla] [--max-minutes 25]` plays the battle to the end instead of stopping when one order has moved a unit. `vanilla` is refused without `--full-battle`. Steps are the same up to `state_written`; then it reads the state file every second and stops when:

- **one side is beaten**: every unit of one alliance is routing, shattered or has 0 men (the same check the commander decider uses), step `battle_over`; or
- **the game ends the battle**: the Lua log shows `phase: VictoryCountdown` or `phase: Complete` (CA's names for the phases after the fighting, logged by our phase handler; not yet seen in Napoleon), step `battle_over`; or
- **time runs out**: `--max-minutes` of battle after the first state. The winner is scored by the 2x men rule on the last state's men: our men more than twice theirs is `ours`, their men more than twice ours is `theirs`, otherwise `none` (exactly twice, or both at zero, is `none`). The same 2x rule is used when the game ends the battle (`Complete` or `VictoryCountdown`) and nobody is beaten. A side that is beaten is still scored by who was beaten. `end_reason` stays `time limit (N min)` when the clock runs out.

All three are a pass. It still fails when the game or the bridge exits, on `baseline ERR`, or after 60 s of Lua silence, but a single order that `FAILED` in game does not fail a full battle, and bridge tick errors are counted (`bridge_errors`), not fatal. A `tick ERR` line is counted and the battle continues; five `tick ERR` lines with no `state written` line between them fail the run with the last error line, and any `state written` line resets the count. The overall limit becomes the battle limit plus 6 minutes for loading. With `--decider commander`, it prints the commander folder so a session can start `commander auto`.

`result.json` and `summary.txt` add: `winner` (`ours`, `theirs`, `none`), `end_reason`, `minutes_played`, men alive on each side at the first and last state, the battle phases seen, orders rejected by reason, bridge tick errors, Lua tick errors (`tick errors: N`, and the first error line when N is above 0), report length in characters (p50 and max, one sample per decision, from the bridge), and for the commander: decisions handled, request-to-decision seconds (p50, max) from `decisions.jsonl`, and how often the silence fallback fired (`general silent` lines in the bridge log). With wings, those decision numbers are the general's, and the summary also lists the number of wings, decisions per wing, and p50 decision time per wing. Each full battle appends one row to the "Full battles" table in `eval/metrics.md`, including report chars (p50 / max), decision seconds (p50 / max), and a Wings cell (`0`, or the wing count plus each wing's decisions and p50). How those rows become the gate count is in `eval/gate.md`.

### Run folder

`runs/<YYYYMMDD-HHMMSS>-<battle>/` (git-ignored): `summary.txt`, `result.json` (pass, step reached, error, seconds per step, decision time p50/p95/max, orders sent, invalid orders and rate, unit moved, API cost), `lua_log.txt` (this run's lines only), `bridge_log.txt`, `metrics.json`, `snapshots/state_tickNNNNN.txt`, `last_state.txt`. With the commander decider, also `decisions.jsonl` and `decisions/`. With `--overlay`, also `overlay_focus.txt`, `overlay.png`, and `overlay_stdout.txt`.

### Log formats

- Lua: `YYYY-MM-DD HH:MM:SS message` (whole seconds; `os.date` is all the game's Lua has).
- Bridge: `YYYY-MM-DD HH:MM:SS.mmm LEVEL message`. Events: `state read`, `decision requested`, `decision received in N ms`, `order written`, `order rejected`, `order dropped`, `tick error`, `ability unavailable` when the Lua log refuses an ability, and `general silent: N units handed to the game AI` when the commander has been quiet.

### Scenarios (#46)

`test_run --scenario NAME` runs `eval/scenarios/NAME.json` instead of the one-order smoke test. The bridge plays the scenario's steps with a `scenario` decider, writes progress to `scenario.json` in the run folder after every state, and the run passes when every step has passed **and** Lua has logged `applied` for every order the bridge sent. A scenario may set `time_limit_s`; `test_run` then uses the longer of that limit and `--total-seconds`. Any `FAILED` order line, or an `order seq=... rejected:` line, fails the run. A scenario with `record_unsupported` set counts a `FAILED` line that says `does not support` as handled instead: it does not fail the run, and it counts toward that applied total. A `tick ERR` line and a reflex line do not fail that scenario either. Any other failure still fails the run. A batch order's id is `seq/n` (the `o=` line number); a single order's id is still `seq`.

```json
{
  "name": "infantry_advance",
  "battle": "test1",
  "description": "...",
  "steps": [
    {"screenshot": "before"},
    {"order": {"action": "move", "unit": 3, "x": 60, "z": 0, "run": false}},
    {"check": "closer", "unit": "a2.1.3", "to": "a1.1.5", "since": "start", "min_m": 40, "within_s": 45},
    {"check": "men", "unit": "a2.1.3", "since": "start", "expect": "unchanged"}
  ]
}
```

Steps run in order. An `order` step is one order per bridge tick (about 3 s), still written as a single-order file. An `orders` step sends its whole list in that tick, as one batch. A `speed` step sends a speed-only file in its own tick.

| Step | Does |
| --- | --- |
| `{"order": {...}}` | Sends one order. `unit` is our army's index, as in `send_order`. `action` is `move` (the default; optional `angle` in degrees and `width` in metres, both or neither), `release`, `halt`, `attack` (`target`, `run`), `fire_at_will`, `skirmish` or `melee` (`on` true or false), `camera`, `ability` (`name` one of `square_formation`, `fire_and_advance`, `wedge_formation`, `unlimber`, `rally`, `light_infantry_behaviour`), `group_move` (`units`, `x`, `z`, `angle`, `width`, `run`), or a line order (`line`, `line_advance`, `line_attack`, `line_shift`, `line_wheel`, `detach`, `rejoin`); each new Phase 2 order adds its own. The scenario decider expands line orders into the same group moves the commander sends, using the battle file's unit types so light infantry stay out of the row. An order step may also set `reflex_closing_m` (0 to 50), `reflex_release_m` (0 to 1000) or `reflex_face_m` (0 to 300). The settings and the order go in one file. |
| `{"orders": [ {...}, {...} ]}` | Sends every order in the list as one batch, in one tick. Each item is the same as an `order` step. |
| `{"speed": 0.5}` | Sends a speed-only file. From 0.1 to 1 inclusive. 1 is normal speed. There is no pause, because the script timer runs on game time. |
| `{"plan": "Hold the ridge"}` | Sends a plan and no orders. One line, at most 120 characters. The bridge writes it when display is `plan`. |
| `{"reflex_closing_m": 0}` | Sends that test setting and no orders. 0 to 50 inclusive. See "Cavalry square reflex". |
| `{"reflex_release_m": 50}` | Sends that test setting and no orders. 0 to 1000 inclusive. It may also set `reflex_closing_m` (0 to 50). Both go in one file. See "Cavalry square reflex". |
| `{"reflex_face_m": 0}` | Sends that test setting and no orders. 0 to 300 inclusive. 0 turns the face reflex off. See "Face the enemy reflex". |
| `{"wait": seconds}` | Waits, measured in bridge ticks, so to within about 3 s. |
| `{"mark": "name"}` | Remembers the current state. `start` is set automatically to the first state. |
| `{"screenshot": "label"}` | Saves `screenshots/label.png` (the whole screen, using Windows' own screen copy). A failed screenshot doesn't fail the run. Send a `camera` order first to look at one of our units up close. Otherwise the game camera stays on the player's army and our units are small in the picture. |
| `{"check": "moved", "unit", "since", "min_m"?, "max_m"?, "within_s"?}` | Distance the unit has moved since the mark. |
| `{"check": "closer", "unit", "to", "since", "min_m", "within_s"?}` | The gap between two units shrank by at least `min_m`. |
| `{"check": "facing", "unit", "degrees", "tolerance"?, "within_s"?}` | The unit's bearing is within `tolerance` (default 15) of `degrees`. Bearing as in the state file: 0 = facing +z, clockwise. |
| `{"check": "men" or "ammo", "unit", "since", "expect": "dropped" or "unchanged", "within_s"?}` | Compares with the mark. `ammo` compares rounds per living man (a volley costs one each); "dropped" means at least 0.1 rounds per man (ranks fire in turn, so 30 s of firing costs 0.2-0.4), so men dying with their rounds doesn't count as firing. |
| `{"check": "pace", "unit", "from", "to", "max_ratio", "baseline_from", "baseline_to"}` | Metres per real second between two marks. The pace from `from` to `to` must be at most `max_ratio` times the pace from `baseline_from` to `baseline_to` (0.7 means the later leg is at most 70% of the earlier one). Real seconds are the bridge clock at the two marks, not battle ticks. |
| `{"check": "pace", "unit", "from", "to", "record": true}` | Same pace, and the check passes either way. The detail gives the pace and says whether the unit stopped. 3 m or less over the interval counts as stopped, because a standing unit shuffles a few metres. |
| `{"check": "reflex", "unit", "action": "square" or "unsquare", "within_s"?, "optional"?}` | This tick's state file has `reflex=<index>,<action>` for that unit. `unit` is one of ours (`a2.1.N`). The line is only present on the tick it happens, same as the Lua log. `optional` true: when the time runs out the step passes and the scenario continues. |
| `{"check": "line_slots", "units", "x", "z", "angle", "width", "max_m"?, "since"?, "within_s"?}` | Each listed unit is within `max_m` (default 25) of its slot on the line. Slot `i` (from 0) belongs to the i-th listed unit and sits at the centre of its share of the width: offset `(i - (n-1)/2) * width / n` along the line from `(x, z)`, where `n` is the number of listed units. |
| `{"check": "line_order", "units", "angle", "since"?, "within_s"?}` | Left-to-right order across the line facing `angle` matches the order at `since`, or matches the listed unit order. |
| `{"check": "arrived_together", "units", "x", "z", "angle", "width", "max_m"?, "spread_s"?, "since"?, "within_s"?}` | Each unit reached its slot (the same listed-order, centre-of-share slots as `line_slots`), and the first and last arrival are within `spread_s` (default 15). |
| `{"check": "min_gap", "units", "min_m", "since"?, "within_s"?}` | Once the units have arrived, every pair of neighbouring units along the line has centres at least `min_m` apart. Neighbours are consecutive after sorting the units along the line they currently form. The detail records the smallest gap it saw. |

`eval/scenarios/group_square_hold.json` walks test1's four line infantry as one group 150 m forward, then orders `square_formation` on unit 3. The other three must stay within 20 m of where they stood for 30 s. `eval/scenarios/line_advance.json`, `eval/scenarios/line_wheel.json` and `eval/scenarios/detach_rejoin.json` run on test1. Each forms the 4-unit line with `line` at z=-210, waits until it is formed, then checks `line_slots`, `line_order` and `min_gap` (60 m). `line_advance` then sends `line_advance` 60 m and checks the group against the new centre (0, -150) facing 0. `line_wheel` then wheels the left end 30 degrees and checks the group against the new centre and facing. `detach_rejoin` detaches unit 7, moves it 100 m to the side, checks the other 3 stayed within 20 m, then `rejoin` and checks the line is back in its spots. Each of those three sets `time_limit_s` 720. `eval/scenarios/group_move.json` walks test1's four line infantry as one group 150 m forward, then 120 m to the side and turned 90 degrees, then gives one of them a single `move`. After each group move it checks `line_slots` (within 25 m), `line_order`, `arrived_together` (spread 15 s), and `min_gap` (`min_m` 60), with `within_s` 150 on the slot, arrival, and gap checks. The scenario sets `time_limit_s` 600 so the run is not cut off at the default 420 s. `eval/scenarios/per_unit_move.json` walks the same four units through the same two moves as separate per-unit orders to evenly spaced slots, lists those units in slot order (`5, 6, 3, 7`), runs the same four checks with the same limits, and uses the same 600 s limit. A failed check in one scenario does not fail the other. A scenario run also counts a `group_move ... applied` line toward the orders Lua has applied.

A pace check runs once. A missing mark, a unit missing from either state, or no time between the marks fails it. A baseline pace of 0 fails a `max_ratio` check.

Units in checks use the report's IDs: `a2.1.3` = alliance 2, army 1, unit 3. A check with `within_s` is retried on every state until it passes or the time is up; without it, it's checked once. A failed check stops the scenario and reports the values it saw.

### Replay tests

`tests/fixtures/replay/<battle>/` holds snapshots copied from a run's `snapshots/` folder (kept byte for byte, CRLF). `tests/integration/test_replay.py` feeds them through the real bridge and orders file with fake deciders and checks orders are valid, bad ones are dropped and counted, and every decision takes under 5 s. One replay drives the commander decider: a fake general writes `decision.json` between ticks. No test calls an API.

## Commander

A live session commands the army through files. Nothing in this path calls the Claude API. `bridge --decider commander` and `test_run --decider commander` select it. `scripted` stays the default.

The folder is `runs/commander/` (git-ignored), or `--commander-dir`. The bridge empties it when it starts. `request.json`, `decision.json` and `result.json` are JSON, UTF-8, each written by a temp file and a rename.

`request.json` is written on every new state:

- `request_id`: the state tick.
- `written_at`: an ISO time.
- `battle_over`: true when every unit on one alliance is routing, shattered, or has no men left. A unit with men still up and unknown flags is still fighting. Once this becomes true it stays true, and the decider sends no further orders. Requests keep being written so the session can see that the battle is over.
- `report`: the report text. The first line is the tick, the second says `report: full` or `report: changes since request N` (see the report builder). With the commander, each of our units' lines lists that unit's abilities (see Unit abilities).
- `our_units` and `enemy_units`: indexes in each side's first army (army 1), the same indexes an order's `unit` and `target` use.
- `plan`: the last plan from a decision that was accepted, or `""`.
- `last_result`: the previous result (below), or `null` before the first decision.

The default way to command is `python -m tw_general.controllers.commander auto`. A person starts the battle with `python -m tw_general.controllers.test_run --battle test1 --decider commander` (the game takes the screen), then starts `commander auto`. The steps for a Claude Code session are in `.claude/skills/command-battle/SKILL.md`. On a full army the general starts `auto` and one `auto --wing NAME` per wing. Hand looping of `wait` and `send` still works. Wing sessions that decide by hand follow `.claude/skills/command-wing/SKILL.md`. Nothing in this tool calls an API.

Nathan installs the Claude Code CLI once and logs in with his Claude plan. On Windows, in PowerShell: `irm https://claude.ai/install.ps1 | iex`. Then open a new terminal, run `claude`, and finish the browser login. If `claude` is not on PATH, set `TWLLM_CLAUDE_CMD` to the CLI's full path. If that variable is unset and `claude` is not on PATH, auto uses `%USERPROFILE%\.local\bin\claude.exe` when that file exists.

`python -m tw_general.controllers.commander` reads and writes the same folder (`--commander-dir` on the subcommand, or `runs/commander`). `--wing NAME` on `wait`, `send`, `status`, `menu`, `playbook` and `auto` talks to that wing. For `wait`, `send`, `status`, `menu` and `auto` that means `runs/commander/<NAME>/`. `NAME` is a wing name: one word, and not `general`. Without `--wing`, the tool uses the general's folder.

- `wait [--timeout 120]` polls every 0.5 s until `request.json` has a `request_id` newer than `last_seen`, then prints the request id, tick, report, plan, and last result (each rejected order with its reason) and exits 0. It stores that id in `last_seen`. Exit 3 also prints `battle over` when `battle_over` is true. Exit 4 on timeout says the bridge may not be running. A wing's request prints the wing name, its intent, and the neighbour edges at the top, then the report of its own units and a summary of everyone else. The general's request prints the roster, each wing's intent, and one summary line per wing when the roster has wings. An accepted `assign` is printed with the units that moved.
- `send '<json>'` or `send --file <path>` writes `decision.json` by a temp file and a rename. The JSON is `request_id`, `plan` (one line, at most 120 characters) and `orders` (a list, which may be empty: that is a hold). Any other top-level key is refused, and the message names that key and the allowed ones (`request_id`, `plan`, `orders`). With no `request_id` and no `--request`, it uses `last_seen`. `--request` overrides the JSON. A bad decision prints each problem and exits 2, and the file is left untouched. A `camera` order is refused, because the camera is for tests only. A wing that sends `line` is refused the same way. An `intent` longer than 200 characters, or not one line, is refused the same way. A valid decision prints `sent: N orders for request R`.
- `menu` prints every order the general can give, with fields, ranges and an example taken from the order models. Line width shows the order checker's limits (10 to 400 m). The camera is left out. The ability order says abilities depend on the unit and are listed on that unit's line in the report. The general's menu also prints `line`, `line_advance`, `line_attack`, `assign` and `intent` (see Wings). `menu --wing NAME` prints the unit orders only, and leaves those line orders out.
- `playbook` prints `src/tw_general/prompts/playbook.md`. `playbook --wing NAME` prints `src/tw_general/prompts/wing_playbook.md`.
- `status` prints the age of `request.json`, the last decision handled, and how many of its orders were accepted and rejected. The general's status also lists each wing: its units, its intent, and the seconds since its last decision. A wing with no decision yet says `none`.
- `auto [--model haiku] [--every 20]` loops until the battle is over (exit 3, same as `wait`), or until it has waited 3 times in a row with no new request (exit 4). `--model sonnet` is the other option. Each round it waits for the next request, skips any newer request that arrived while it was waiting, and runs the Claude Code CLI in print mode. The system prompt is the playbook plus that commander's menu, the same on every call. It asks for the JSON only, no explanation, a plan of one line and at most 100 characters, and at most about 8 orders. Stdin is a memory of at most 600 characters (plan, last trigger, last 2 decisions, last rejections) and the request. The trigger is taken from the latest plan: a plan with no wait or trigger clears it. The command is `TWLLM_CLAUDE_CMD` (default `claude`, or the local fallback above) with `-p --model <model> --output-format json --system-prompt <text> --tools "" --disallowedTools "*" --max-turns 1 --setting-sources "" --strict-mcp-config --no-session-persistence`. The call runs in an empty temp folder, so it does not read the repo's CLAUDE.md, settings, or skills. The CLI call times out at 30 s. Auto waits 35 s as a backstop, so the CLI's own kill normally runs first. If the call hangs, auto logs the timeout, skips that request, and carries on. Tools are off, and the call leaves no session to resume. The CLI has no output-length flag, so the prompt is what keeps the reply short. The reply must be one JSON decision in the `send` format; a ```json fence is allowed. A plan longer than 120 characters is cut to 120 before `send`, and the cut is logged. Extra top-level keys in an auto reply are dropped before `send`; the dropped names are logged and recorded as `dropped_keys` in `auto.jsonl`. That decision goes through the same `send` path, which still refuses unknown keys on a hand-typed send. A bad reply, a timeout, or a non-zero CLI exit sends nothing and logs a line. `--every` is the least time between decisions. `--wing` uses that wing's folder and `wing_playbook.md`. Each decision appends one line to `auto.jsonl` in that commander folder: model, system chars, prompt chars, reply chars, seconds, and the CLI's input, cache, output tokens and cost when its JSON gives them. The system prompt plus the user prompt for a replay-fixture report stays under 10,000 characters.

The decider does not wait. If `decision.json` is missing it returns no orders, and units keep their last orders.

On the first accepted decision of a battle, including a hold with no orders, the decider sends `skirmish` on and the `light_infantry_behaviour` ability for each of our living light infantry units. Light infantry is the same test as the line order (`Inf_Light_...` on the ability book). Those orders are checked like any other. Skirmish is marked `skirmish-start` and the ability is marked `light-start` in the decision log and in the next last-result notes. Each happens once per battle. Light infantry mode may be a toggle, so it is never sent again, including from a `line` order. A later `line` order still sends its own skirmish on. A wing only does this for light infantry it owns.

When the file is there, the bridge moves it to `runs/<run>/decisions/<request_id>.json` and keeps it. A file that does not parse is kept as `unreadable.json`, nothing is sent, and `result.json` says why. A `request_id` older than `--max-decision-age-s` (default 45) seconds of battle time is rejected as stale. Age is `(current tick - request_id) × 3` seconds, the script timer. A decision at exactly that age is still accepted.

A toggle the general sends that is already in that state is dropped, not refused. Fire at will starts on; skirmish and melee start off. The next last-result notes say so, for example `fire at will already on for 3, 5, 7`. A dropped toggle still counts as the general naming that unit, so a line order does not turn skirmish back on.

When the battle file's `timeout_winner` is the other XML alliance (we must attack; off for test7, where `timeout_winner` equals `our_side`, and off when the battle is unknown), each accepted general decision may advance the saved line. The rule is on only when `LineFront.z` is set, no living non-routing enemy infantry or cavalry is within 250 m of any of our infantry, the nearest enemy infantry did not get 20 m or more closer to the previous line z, no enemy cavalry is within 250 m of the line, none of our infantry is in square, the general gave no `line`, move or attack to infantry this decision, and the last step was at least 60 s of battle time ago. The step reuses the line expansion at the same `x_center`, spacing and units, walking 60 m toward the enemy centroid, shortened so the new line stays at least 160 m from the nearest enemy infantry. While the row is grouped, the step re-sends one `group_move` for the whole row (`line-march`) on the same cooldown, never single walks for those row units. After a step, if enemy infantry or cavalry comes within 200 m of the line, the bridge re-issues the line once at our infantry's current average z. The general's report adds `advance:` with `stepping to z=...`, `holding (enemy closing)`, `holding (square)`, `holding (cavalry near)`, `in contact`, or `off`.

The general may send one `line` order, for example `{"action": "line", "z": 200}`. `z` is required. `x_center` defaults to 0. `spacing` defaults to 82 m and must be from 50 to 140 m. A bad `z` or `spacing` is refused with a plain reason. The state file only marks a unit as infantry, cavalry or artillery, so light infantry is recognised from the battle-file type name on the ability book (`Inf_Light_...`, for example Grenzers). The bridge expands the line into one walk (`run` false) for each of our living, controllable, non-routing infantry units that is not light infantry: slot `x = x_center + (i - (n-1)/2) * front`, where `front = line_width(spacing)` (70 m at the default), the given `z`, every row unit facing the same way: the bearing from the line centre (`x_center`, `z`) to the enemy centroid, or straight ahead toward the enemy's side of the map when no enemy is known, width equal to the spacing minus a 12 m gap, never above 90 m and never below 30 m. At the default 82 m spacing a unit keeps a 70 m frontage. The allowed spacing range still fits that gap: 50 m leaves a 38 m front, and 140 m is capped at 90 m. The real frontage of a unit in game is not confirmed yet. Cavalry and guns stay out. Every non-light infantry unit takes a slot in the row. Light infantry leave the row. They walk to 8 m ahead of the line z, toward the enemy, each at the x of a gap between row slots (midway between the slot centres), width 80 m, facing the enemy. The gap is chosen with the same rule as the withdraw point: the gap nearest that skirmisher; a tie keeps the left gap. With one row unit, the point is beside that unit, half a spacing away on the skirmisher's side. Each skirmisher takes a free gap, nearest first, so two skirmishers do not share a spot. When every gap is taken, the extra point sits half a spacing outside an end slot. After those walks the bridge sends `skirmish` on for each of them. It does not send `light_infantry_behaviour` from the line. The row slots are filled in the units' current left-to-right order by `x`. Ties keep the lower unit index. A unit the commander is tracking as in square is left alone, and so is a unit already within 15 m of its slot. Those skips write no rejection. When at least 2 row units need to move (more than 15 m from their slot), the bridge sends one `group_move` for the whole eligible row: centre at the line's `x_center` and `z`, the shared line facing, width `n × front` capped at 400 m, `run` false, units listed left to right in slot order. That group is marked `line-march`. The row stays held by that group after it arrives. A single far unit still gets one walk, marked `line`. Skirmisher walks and skirmish-on stay marked `line`. The group is not split into single-unit orders. While the group holds, the report's line text says `marching` until every unit is within 30 m of its slot, then `formed`. The line is in contact when any living line unit that is not in square and not detached has a living, non-routing enemy infantry or cavalry unit within 90 m. A fighting unit stays where it is and fires. While some line units are fighting, the fighting units stay where they are. Free line units (not in combat, not squared, not routing) move up beside the fight: each goes to its own side spot, 50 m out from the fighting group's left or right edge, 85 m short of the nearest living enemy infantry in front along the line's facing. A spot is free only when it is at least 45 m from every friendly unit and every destination already given or still being walked to, is not within 45 m sideways of a fighting friendly, and has enemy infantry within 90 m. The nearest free spot on the unit's own side is chosen first, and only when it is within 150 m of where the unit stands. The other side is allowed only when its spot is also within 150 m. With no such spot, a free unit walks straight forward in its own lane to 85 m short of a living enemy infantry unit in front of it, and only when that enemy is within 45 m sideways of the lane. An enemy farther to the side does not count, so a unit with nothing in its lane holds, or takes a side spot within reach. The forward walk has no 150 m reach limit, and it stays in the unit's own lane. When that spot is more than 100 m from the unit, the unit holds; the walk is not shortened. The same 45 m clear checks apply, and the unit does not walk behind a fighting friend. With no side spot and no forward spot the unit holds, and the report says `unit 3 holding (no free spot)`. While a closing enemy front is within 200 m, or that front has held for less than 15 s, free line units get no side or forward move. The move faces the line's facing and runs when the enemy is within 150 m. It is re-sent only when the unit is more than 30 m from its spot and has not been ordered in the last 15 s. Fighting units never get a move from regroup, the line march re-send, join, auto-engage, or this side step. If every line unit is fighting, no re-send goes out. If the line is still marching when contact starts, it halts once: each line unit gets a plain `halt` that holds it at its own position, the march stops, and nobody is moved or re-centred. Those halts are marked `line-halt`. The overlay says `The line halts and fights`. The enemy front is closing when the nearest-ahead enemy infantry has moved at least 15 m toward us within the last 15 s of game time (5 ticks). That movement is measured from the enemy's own position along our facing, from a fixed point (the line template centre, or the facing at the time), not from the gap, so our own march does not count as closing. The report uses the same rule: `enemy front: z 110, 240 m ahead, closing` or `holding`. While a line march, `line_advance` or `line_attack` group move is active and that closing front is within 200 m ahead, the bridge halts the line in place once, the same way as the contact halt, then stops the march so it is not re-sent. Those halts are marked `line-close`. The overlay and the last-result note say `the enemy is closing: the line stands and fires`. While the enemy is closing within 200 m, `line_advance` and `line_attack` are refused with that same reason. `detach` and single line-unit moves stay refused. Once the enemy holds (not closing) for 15 s, those line orders work again. The first `line` order is not refused by this rule; the existing clamps still apply. If the enemy is closing within 200 m when that first `line` arrives, the spot is clamped to our current infantry centre so the line forms where it is. The 20 s re-form wait applies only once no line unit is fighting: then the whole line re-forms as before, and only after no line unit has had such an enemy within 150 m for 20 s of real time. Until then the line text is `in contact`, then `re-forming`, then `formed`. The first `line` never ends more than 250 m ahead of our current infantry centre along the facing, whatever Z the general sends; the last-result note says so, for example `line stops at z 110: at most 250 m ahead`. When `line` or `line_advance` would put the line centre within 150 m of living enemy infantry that is ahead of our current line along the facing, including a spot past that enemy, the spot is pulled back to 150 m short of the nearest such enemy and the last-result note says so, for example `line stops at z 260: enemy infantry 150 m beyond`. The gap is measured from our current line centre, the row or the saved front, not from the requested spot. Enemy infantry behind our current line does not pull the spot back. `line_attack` is not clamped. The report also has `enemy front: z 110, 240 m ahead, closing` (or `holding`): the nearest-ahead living enemy infantry along our facing, and whether that front moved at least 15 m toward us within the last 15 s of game time. Those slots use the same layout as the group move: centre at the line spot, units spread perpendicular to the facing, share `width / n` with width `n × front` capped at 400 m. A unit that forms square, dies, routes, or gets a move, attack, halt or release from the general leaves the group: it keeps the general's order, or none if it is squared, dead or routing, and the group is re-sent without it. If fewer than 2 units remain, the leftover is held on its own controller. The march never sends `release`. When a unit that left is back in the row (square ended, or the general's own order finished and it is idle again), the next regroup re-sends `group_move` for the full row with it included. Line units get no join and no auto-engage. Units outside the line (light infantry out front, and any unit that is not a row unit) still join and auto-engage as usual. Each expanded move and skirmish order is checked like any other order, marked `line` in the decision log and in the next last-result notes. Only a move, attack, halt or release for a unit in the same decision replaces its line place. Toggles, abilities and camera do not. A model order of any kind for that unit still wins over the line's skirmish on. A wing cannot send `line`. The line order itself is never written to the orders file. After a line exists, the general may move that whole group with `line_advance` (`distance` 20 to 200 m, or -20 to -200 m to step back) or `line_attack` (`target` an enemy infantry or gun id, integer or `a1.1.4`; cavalry is refused, and a target more than 150 m further from our line centre than the nearest living enemy infantry is refused: `a2.1.6 is past their infantry: line_attack the nearest infantry (a2.1.7) first`). `line_shift`, `line_wheel`, `detach` and `rejoin` are refused: `flanking is off for now: the line fights as a group`. Each of those takes an optional `run` (true or false, default false) and sends one `group_move` for the remaining grouped units: centre of the new pose, one facing, width `n × front`, shoulder to shoulder. The near-enemy run rule below still forces that group to run when any of its units has a living enemy close. There are no 12 m gaps and no per-unit row walks. Squared units are left out of that group. With no template the order is refused: `form a line first`. `line_advance` walks the centre along the current facing. `line_shift` slides it along the left-to-right axis. `line_wheel` swings the named end forward when the angle is positive, or back when it is negative, pivoting on the other end, and turns the facing with it. `line_attack` places the centre 85 m from the target, facing it, then holds and fires. While that attack is on, regroup and line-march re-sends use that same facing from the line spot to the target, not the facing toward the enemy centroid. If that target later moves more than 40 m, the next decision re-sends the group to a new 85 m stand-off, until the general orders something else or the target is dead or routed. A single-unit `move`, `attack` or `halt` for a unit still in the line is refused: `flanking is off for now: the line fights as a group`. The expanded group is marked `line-advance` or `line-attack`. The overlay phrases them as Claude's orders, for example `The line advances 60 m`. A group order that runs says so, for example `The line attacks a2.1.7, running`. Once a template exists the report's `line:` text is `formed`, `marching`, `in contact`, `re-forming`, `attacking a1.1.4 (110 m)`, and `side: unit 2 → left of the fight, unit 9 holding (no free spot)` when free units move up beside a fight. When a line order is accepted, the bridge stores a fixed row template: the spacing, the line `z`, `x_center`, and the left-to-right unit order from those same slot rules. A later line order replaces that template. After a line has been formed, each later decision a skirmisher (light infantry, not in the row) with any living enemy infantry within 120 m, or cavalry within 250 m, gets a run (`run` true) move to 15 m behind the line z, at the x of the gap between the two row slots nearest that skirmisher (midway between the slot centres), facing the enemy, width 80 m. With one row unit, the point is beside that unit, half a spacing away on the skirmisher's side. The same point is used if a withdrawn skirmisher is walked back. That order is checked like any other and marked `withdraw` in the decision log. It is skipped if that unit already has a movement order this decision. After withdrawing, the unit stays behind the line, and auto-engage leaves it there, until the next line order sends it forward again.

Each decision the bridge also orders our spare cavalry: living cavalry that is not the general (unit 1), not routing, shattered or gone, not owned by a wing, and given no move, attack, halt or release by the general this decision. The first rule that applies wins. Below 40% of starting men it walks back to its waiting spot and takes no more charges. If it has been within 35 m of its attack target for 20 s of battle time it runs to a point 100 m from that target toward our line, and may charge again 15 s later. A cavalry order goes out only when that unit's rule or target changed since its last order, or that last order is more than 30 s of battle time old. Otherwise it attacks the nearest living, non-routing enemy cavalry within 250 m of any of our infantry or guns, unless that cavalry has any living, non-routing, non-shattered enemy infantry within 150 m. If no such safe cavalry is left, it falls through to the next rules. If a counter is already under way and that target then has enemy infantry that close, the cavalry runs back to its waiting spot. Otherwise, for the engaged enemy infantry closest to it (within 150 m of one of our infantry, not routing or shattered), it attacks when it is on that unit's left, right or rear, and when it is in front it runs to a point 60 m behind that unit, opposite its bearing, going round the nearer flank. It never attacks enemy infantry it is in front of. A flank charge, including the run to the rear, is sent only when no other living, non-routing, non-shattered enemy infantry is within 100 m of the target; otherwise it waits. Otherwise it attacks a routing enemy within 400 m, unless other living, non-routing, non-shattered enemy infantry is within 100 m of that target. Otherwise it walks to its waiting spot, 80 m behind the nearer end of our line, on a 60 s cooldown and only when more than 30 m away; without a line it stays at its deploy spot. Auto-engage and regroup already skip cavalry. These orders are marked `cavalry` in the decision log and in the next last-result notes.

Once the enemy has no infantry left that is living (men above 0, not gone), not routing and not shattered, and still has at least one living gun (artillery, men above 0, not gone), the bridge sends each of our living infantry units and each spare cavalry unit to attack the nearest such gun at a run. Light infantry are included. The general (unit 1) never joins. A unit is left alone when it is routing, shattered, gone, in square, owned by a wing, already attacking that gun, or the general gave it a move, attack, halt or release this decision. The same attack is sent again only when the target gun changes or 30 s of battle time have passed, the same rule as cavalry. While the assault is on, spare cavalry, withdraw, skirmish-spot, auto-engage and regroup steps leave those units alone. These orders are checked like any other and marked `gun-assault` in the decision log and in the next last-result notes. While the assault is on, that same `guns:` line also says `assault on a2.1.7`, naming each living enemy gun. Auto-engage never targets a gun, and spare cavalry do not charge guns while enemy infantry is still fighting.

Each decision the bridge also places our guns and starts them firing. A gun is one of our living artillery units that is not routing, shattered or gone, not owned by a wing, and was given no move, attack, halt, release or ability by the general this decision. Its range is that unit type's `range` in the unit catalogue when the type has one, otherwise 350 m. It aims to stand 50 m inside that range of the nearest living, non-routing enemy. A gun already within range is not moved; if it has not unlimbered since its last move, the bridge sends `unlimber` and fire at will on, once. A gun out of range is sent at a run to a point on the line from our line centre (or from the gun, when no line has been formed) toward that enemy, at 50 m inside range, facing the enemy. The point is kept at least 80 m behind the infantry line, on our side of it. When that would leave the gun short of range, the point is 80 m behind the line and the gun still unlimbers there. The move is sent again only when that point has moved more than 30 m, or 30 s of battle time have passed and the gun has not unlimbered there yet. Once the gun is within 15 m of the point it is sent `unlimber` and fire at will on, once. A gun is never moved while an enemy infantry or cavalry unit is within 100 m. These orders are checked like any other and marked `guns` in the decision log and in the next last-result notes. The report's `guns:` line names each of our guns as `firing`, `moving up` or `unlimbering` (for example `a2.1.7 moving up`), and keeps the assault text on that same line when both apply.

Orders go through the same checks as every other order (see Order validation). After that, idle infantry that the decision left without a movement order are sent in automatically: each such unit that is not in square, not a line unit, and not in the grouped row gets a walk (`run` false) to a stand-off point 85 m from the nearest living enemy infantry or cavalry within 150 m, on the line from that target to the unit, facing the target, width 90. A unit already within 95 m of its target gets no order and stands to fire. Units farther from every enemy stay where they are. Auto-engage never charges. At most three of these orders go out in one decision, and at most two of them share a target. Each added order is checked like any other, marked `auto-engage` in the decision log and in the next last-result notes, and resets that unit's idle count. `TWLLM_AUTO_ENGAGE=0` turns this off; it is on by default. After auto-engage, idle infantry that is not a line unit may join a fight that is on elsewhere: the fight is on when at least one of our living infantry units has a living, non-routing enemy infantry or cavalry within 150 m, and a joiner is our living line infantry that is not routing or shattered, not light infantry on skirmish duty, not squared, not in the grouped row, not owned by a wing, given no move, attack, halt or release by the general this decision, and farther than 150 m from every living enemy. The target is the engaged enemy infantry nearest to the centroid of all engaged enemy infantry. The stand-off point is 85 m from that enemy, on the side facing our own line: the direction from that enemy toward our line centre, or toward the joining unit when no line has been formed. Join points spread along our line (x), 60 m apart, centred on that stand-off point. The first joiner gets the centre. Later joiners take +60 m, -60 m, +120 m and so on, picking the side nearest the joining unit first. A unit already joining keeps its own slot; its point is not moved onto another joiner's slot. A join point is refused when it is within 40 m of another of our units' current positions, of a point already given out in this decision, or of the last point sent to a unit still on the join rule. If the chosen point is still crowded, it slides along our line (x) toward the joining unit. The order is a run to that point, facing the target, width 90. A joining unit that has any living, non-routing enemy infantry within 95 m gets no new join move and stays on the join rule, so regroup still leaves it alone. At most two join orders go out in one decision, and the same order is sent again only when that unit's own slot has moved more than 30 m, or more than 30 s of battle time have passed. A joined unit is left out of regroup and of the line template's slot moves until its target is dead, routing, shattered, or more than 250 m away. These orders are checked like any other and marked `join` in the decision log and in the next last-result notes. While any unit is joining, the report adds a `join:` line naming each of them and its target. After join, free line units move up beside a fight when one is on, marked `side`. The overlay says `Unit N moves up beside the fight`. A free unit that walks forward in its lane is marked `forward`. The overlay says `Unit N moves up to musket range`. While part of the line is fighting, `line_advance` walks each free unit forward in its lane by the given distance, and `line_attack` walks each free unit forward in its lane to 85 m short of the target when the target is within 45 m sideways of that lane, or of the nearest enemy in its lane when the target is not in it. A forward walk longer than 100 m is not sent. Those line orders are still refused while the enemy is closing. Those moves are logged under the line mark. If no free unit can move, the order is refused: `the line is fighting: no free unit can move up`. After that, each decision may regroup a broken infantry line when no line unit is fighting. A unit is regrouped only when it is our living line infantry (not light infantry, guns, cavalry or the general), not routing or shattered, not in square, given no order this decision, not owned by a wing, with no enemy within 90 m, with no men lost in the last 2 decisions, and with its 60 s battle-time regroup cooldown expired, and only while at least 3 line infantry units are alive. If the general has never sent `line`, regroup does nothing. If the unit is more than 30 m from its row slot, it walks to that slot with the same shared facing as the line. While the row is grouped, regroup re-sends one `group_move` for the whole row (`line-march`) on the same cooldown, never single walks for those row units. A unit more than 30 m from its slot is never turned in place; if that slot walk is not allowed, it gets no regroup order. If it is already within 30 m of its slot and its bearing is more than 40 degrees off that same shared facing, it gets a walk to its own position with the new facing, width equal to the stored spacing minus the 12 m gap, never above 90 m and never below 30 m. Slot `k` is `x_center + (k - (n-1)/2) * front` at the template `z`, with `front = line_width(spacing)`, taken from the saved template rather than from where the units stand now. A unit that is dead, routing, shattered, in square or gone keeps its slot empty. After 2 decisions a dead, routing, shattered or gone unit is dropped and the surviving units are re-spaced evenly around the same `x_center` and `z`, with the same spacing and the same left-to-right order. A change in men does not move a unit to a different slot. A close-up never moves a unit more than 15 m farther from the enemy, and never to a point within 85 m of the nearest enemy infantry. Each regroup order is checked like any other and marked `regroup` in the decision log and in the next last-result notes. A unit is not regrouped twice inside the cooldown. After withdraw, and with that regroup step, each later decision after a line exists may also walk a skirmisher back to its spot. The spot is the one the line order uses: 8 m ahead of the template `z` toward the enemy, at the x of a gap between row slots with the same gap rule as the withdraw point, width 80 m, facing the enemy. A skirmisher gets that walk (`run` false) only when it is more than 30 m from the spot, not withdrawn, not in square, given no move, attack, halt or release this decision, not owned by a wing, with no living enemy infantry within 120 m and no cavalry within 250 m, and with its 60 s battle-time cooldown expired. Each such order is checked like any other and marked `skirmish-spot` in the decision log and in the next last-result notes. After every source of orders for this decision has been added (the general's own orders, line, gun assault, gun position, cavalry, withdraw, skirmish spot, auto-engage, join and regroup), each accepted `move` or `attack` is set to run (`run` true) when that unit has a living enemy infantry or cavalry unit, not gone and not shattered, within 150 m. A `group_move` is set to run when any unit in the group has such an enemy within 150 m; a shattered or routing enemy does not count for the group. Artillery and the general's unit keep the `run` they were given. Orders for units with no such enemy within 150 m keep their `run` as given. Claude's `run` true on a line order is kept even when the enemy is far. If the general sends a toggle that is already in that state (for example `fire_at_will` on, which starts on), the order is dropped quietly: it is not accepted and not rejected. The next `last_result` carries a `notes` line such as `fire at will already on for 3, 5, 7`. An off-to-on toggle is kept. `result.json` then holds `request_id`, `accepted` (the orders that passed) and `rejected` (each with `order` and `reason`), and `notes` when a repeat toggle was dropped. The decider handles that decision before it writes the request, so the request carries this result and, when the decision was accepted, the new plan. A file that does not parse, a stale decision, or a decision after the battle is over does not change the plan and does not count as the general having answered.

If no decision has been accepted for `--silence-s` real seconds (default 60), measured from the first request and then from the last accepted decision, the bridge sends `release` once for each unit it has ordered since that unit was last released, and logs `general silent: N units handed to the game AI`. A camera order does not count, because it does not take control. The next accepted decision takes the units back. This does not run after the battle is over. When the roster has wings, that limit is the hand-back time instead, and only his own units are released. See Wings.

`runs/<run>/decisions.jsonl` has one JSON line per request (`id`, `tick`, `report_size` in characters), one per decision, whatever happened to it (`id`, `plan`, `accepted`, `rejected` with reasons, `seconds` from when that request was written to when the decision was handled, and `report_chars`, the same request's length), and one per in-game reflex when the commander decider sees it (`kind` `reflex`, `tick`, `unit`, `action` `square`, `unsquare` or `face`). Each reflex is logged once. When the roster has wings, every line also has `wing`. See Wings.

## Wings

A full-size battle can run one decision loop per wing, plus the general. With no `roster.json`, or a roster with no wings, there is one loop and the files are exactly as above.

The roster is `runs/commander/roster.json`, written by a temp file and a rename. The bridge reads it on every new state. A missing file means every unit belongs to the general. A file that does not parse is logged once (`roster not loaded`) and the previous roster is kept. The bridge still empties `runs/commander/` when it starts, so a roster from the previous battle is not kept.

```json
{
  "wings": [
    {"name": "left", "units": [1, 2], "intent": "Hold the flank"},
    {"name": "centre", "units": [3, 4], "intent": "Advance"},
    {"name": "right", "units": [5, 6], "intent": ""},
    {"name": "reserve", "units": [7], "intent": "Wait"}
  ]
}
```

`name` is one word: a letter, then letters, digits, `_` or `-`, at most 32 characters, and not `general`. The usual names are `left`, `centre`, `right` and `reserve`. Any other word is allowed. `units` are indexes in our first army. A unit is in at most one wing. A unit in no wing belongs to the general. `intent` is one line, at most 200 characters, and may be empty. The roster service moves a unit from one owner to another, so it never has two. Giving a unit to `general` takes it off every wing.

Each wing has its own folder, `runs/commander/<name>/`, with the same `request.json`, `decision.json` and `result.json` as the general. The general's files stay in `runs/commander/`. A wing's decision is kept as `runs/<run>/decisions/<name>-<request_id>.json`. The general's archive name is unchanged. The bridge logs `wings: left, centre, right` when the roster names a wing.

A wing's `request.json` adds:

- `wing`: the wing's name.
- `intent`: the text from the roster.
- `report`: that wing's own units in the same detail as the general's report (abilities, nearest enemy, within 150 m, cavalry, flanked, below half strength). The enemy block is left out. The same full / change-report rules apply, compared with that wing's own last request. After that wing's units change, the next report is full.
- `summary`: one line per other living unit. Our units are marked `wing <name>` or `general`. Enemy units are marked `enemy`.
- `neighbours`: the wing on either side when wings are ordered by the average x of their living units, each with `x_min` and `x_max`. A wing with no living units has no edge. The same average x is ordered by name. A dead unit does not stretch the edge.
- `our_units`: only the units this wing owns. `enemy_units` is still every enemy index in the first army, so the wing can name a target.

The general's request stays as above when the roster has no wings. When it has wings, the request also has `roster` (each wing's name, units and intent) and `wing_summaries` (one line per wing: strength, where its living units are, and that wing's last plan line). After a wing hands units back, the general's next request adds `returned` (one sentence per wing) and the same sentences at the end of `report`.

The general can send two command orders. They are checked, written in the decision log, and never written to the orders file the game reads. A wing that sends either one is refused, and its unit orders in the same decision still run.

- `{"action": "assign", "wing": "left", "units": [3, 4, 9]}` moves those units to that wing. `"wing": "general"` takes them back. A unit that does not exist, or is dead, is refused and does not move. The others still move, and the result lists the units that moved. A bad wing name refuses the whole order.
- `{"action": "intent", "wing": "left", "text": "hold z=250 west of x=-100, protect the guns, square if cavalry comes"}` sets that wing's intent. The text is one line, at most 200 characters, and may be empty. It is shown at the top of that wing's next requests until it is changed. `general` is not a wing, so an intent for it is refused.

Each tick the bridge takes the accepted orders from every loop and writes one orders file. The general's orders come first. A general order for a unit, other than `camera`, overrides that wing's orders for the same unit on that tick. After that, at most one movement order per unit: the general's, then the owning wing's. Toggles, abilities and `camera` from a wing stay when the general did not order that unit. The plan on the file is the general's plan. Wing plans stay in the decision log. The file holds at most 30 orders, the same cap as the battle script. Orders past that are left out, general first. Each wing order that does not fit is listed on that wing's next result as rejected, with the reason `batch full`, so that commander sees it on the following request.

`decisions.jsonl` has one request line and one decision line per loop, and one reflex line per loop when a reflex is seen. With wings, each line includes `wing` (`general`, or the wing's name). With no wings, the lines have no `wing` field.

A wing that has not had a decision accepted for `--silence-s` real seconds (default 60) keeps its last orders. Nothing is released, and the bridge logs `wing <name> silent: units keep their orders` once. At twice that (default 120 s) its units go back to the general, the roster is saved, and the bridge logs `wing <name> silent: N units handed to the general`. The wing and its intent stay, with no units. A wing going quiet does not hand units to the game's AI. An accepted decision, including a hold, starts the wing's silence clock again.

With no wings, the general's silence is unchanged: after `--silence-s` the units he ordered are released to the game's AI. When the roster has wings, his limit is that same hand-back time (default 120 s), because he decides more slowly and 60 s of quiet is normal. He then releases only the units he owns at that moment. A unit that belongs to a wing stays with that wing, even if he ordered it before assigning it.
