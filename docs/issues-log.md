# Issues log

What broke, why, and how we fixed it. Newest first. Open follow-ups are listed first.

## Group move probe (#227)

Probe, not yet run in game. `group_move` asks Napoleon to move 2 to 8 of our units as one group, the way a player's drag does. Scenario `eval/scenarios/group_move.json` walks test1's four line infantry 150 m forward, then 120 m to the side and turned 90 degrees, then gives one of them a single `move`. Scenario `eval/scenarios/per_unit_move.json` walks the same four units through the same two moves as separate per-unit orders, with the same three line checks and limits. Claude Code will fill in the in-game results: whether the group keeps order, pace and a line better than per-unit moves, and whether a single-unit order still works afterwards.

## 2026-12-18: early game crashes (#113)

Napoleon sometimes dies in the first minutes of a test run with a native access violation. The Start Battle click is not the cause. The crash is inside `Napoleon.exe`. No battle-script change.

Each Windows Application Error for these runs names faulting module `Napoleon.exe` and exception `0xc0000005`. Windows writes two records a couple of seconds apart; both are the same crash.

### 20261218-173853-test4 (no wings)

- Fault: `Napoleon.exe` offset `0x002549ac`, Event Viewer 17:41:48.
- Last Lua: `2026-12-18 17:41:44 tick 45 state written (40 units)`. Deployed at 17:39:29, so about 135 s of battle. Last orders were fire-at-will on the guns at 17:40:53, then quiet ticks. No camera, speed change, or reflex square.
- Click: Deployment lasted 2.5 s (`step_seconds` 35.0 → 37.5). One Start Battle click, about two minutes before the crash. The runner only clicks while the step is still `deployment`, and `Deployed` was already in the log.
- Conclusion: **unknown**. Not the click. The script had finished a normal tick.

### 20261218-181911-test4 (wings)

- Fault: `Napoleon.exe` offset `0x002549ac`, Event Viewer 18:21:49.
- Last Lua: `2026-12-18 18:21:46 tick 40 state written (40 units)`. Deployed at 18:19:46, about 120 s of battle. Wings had taken control of the army at 18:20:43–18:20:46, then a minute of quiet ticks and one plan line. No camera, speed, or reflex.
- Click: Deployment lasted 2.5 s (32.8 → 35.3). One click, about two minutes before the crash.
- Conclusion: **unknown**. Same offset as the no-wing crash. The later wing run `20261218-182514-test4` took control of the same army and finished.

### 20261218-182256-test4 (wings)

- Fault: `Napoleon.exe` offset `0x00216b2f`, Event Viewer 18:24:17. That is the same offset as the Phase 3 crash while Nathan alt-tabbed.
- Last Lua: `2026-12-18 18:24:17 opponent: positions ...` on tick 16. `last_state.txt` is still tick 15, so the game died during `write_state`, after the opponent line and before `tick 16 state written`. Deployed at 18:23:29, about 48 s of battle. Mass `take_control` was at 18:23:53, 24 s earlier. No camera, speed, or reflex.
- Click: Deployment lasted 2.5 s (31.7 → 34.2). One click, about 48 s before the crash.
- Conclusion: **unknown**. The shared alt-tab offset does not mean a click: this crash is mid-tick, and nobody touched the window. The same mass move on `20261218-182514-test4` did not crash.

### What the good runs show

- `20261218-175956-test4` sat in deployment for 23 s (27.6 → 50.7), so the runner clicked more than once, and the battle still ran 17 minutes. Extra clicks on the Start Battle screen did not crash it.
- `20261218-174501-test4` and `20261218-182514-test4` left deployment in 2.5 s, same as the crashed runs, and finished.
- The same offsets showed up outside this gate: test1 run `20261218-091524-test1` died at 09:20:54 after `tick 97 state written` (`0x00216b2f`, 5.1 min of battle), and scenario `cavalry_square` (`twllm-review-105/runs/20261218-202255-cavalry_square`) died at 20:24 after `tick 20 state written` (`0x002549ac`). Both also left deployment in 2.5 s.

### Clicking after the battle starts

The runner already stops clicking once the Lua log shows `Deployed` (`run_service._watch` only clicks while the step is `deployment`). These three crashes are 48–135 s after `Deployed`, with a 2.5 s deployment, so a late click or Alt tap is not plausible. No click-path change.

`test_run` now writes the crash line in `summary.txt` so the next crash is easier to line up: last Lua line, seconds since `Deployed`, and last click time.

## Open follow-ups (as of 2026-12-17)

Ideas to make the test loop better, most useful first:

1. **Run the Lua checks locally.** `luacheck` and `busted` only run in CI, so a Lua typo shows up after a 45 s game launch or a push. Install them on Nathan's PC and run them before every `test_run`.
2. ~~Scenario tests for each order type~~: done in #46. Still to add: one scenario per Phase 2 order as each lands (#41-#45), and a camera step so screenshots show our units (CA scripts use `battle:camera()`).
3. **Stop relaunching the game.** About 33 s of each 45 s run is loading. Probe whether the battle script can be reloaded in a running game (`system.ClearRequiredFiles`, `reload_battle_script` appears in the exe) or a battle restarted without quitting.
4. **Fast full battles for Phase 4.** CA scripts use `battle:modify_battle_speed`. A full-battle mode would play to the end at high speed and log the winner, losses on each side, API cost and decision times into `eval/metrics.md`.
5. **Better replay fixtures.** The checked-in snapshots cover only the first 9 s of test1. Save some from fighting and routing.
6. **Start Battle click position** is fixed for 1920x1080. Check it with a screenshot if the resolution changes.

7. **Line width isn't confirmed by eye.** The camera sits 80 m behind and 40 m up, too far to tell a 60 m line from a 120 m one, and the first camera shot of a run sometimes shows empty ground. A closer camera option, or reading unit width from the game, would settle it.
8. **Confirm unlimber** from `abilities` screenshots (`runs/<run>/screenshots/art_unlimber.png`).
9. **`unit_has_ability` opens the unit catalogue itself** instead of taking a repository like other services. Tidy it when the bridge uses it (Phase 3).

Known problems:

- The report marks units with no guns (generals) as `ammo-low`, because their ammo is 0. It should only flag units that started with ammo.
- `data\battle_scripted.lua` in the game folder still loads the November hook probe (`pcall(require, "data.twllm_hook_probe")`). The clean original is `battle_scripted.lua.twllm-backup` next to it. Restoring it needs Nathan's OK, since it's a game file.
- **Halt only pauses a unit** (#49). After `controller:halt()` the unit stops at once, then about 15 s later resumes its last `goto_location` toward the old target. `move_then_halt` catches it. Two traps found while tuning that scenario: a halted general's horsemen shuffle 4-5 m while standing, and a unit halted inside our own line gets pushed by our AI infantry, so the scenario halts on the empty left flank and allows 6 m.
- **The game sometimes stalls at deployment** (1 run in about 20 on 2026-12-17): Start Battle was clicked, then no Lua line for 60 s. The run fails cleanly; rerun it.
- `is_shattered` fails in our generated battle (`attempt to call field '?'`), so that column is always empty. Logged once per battle.
- One order per tick (see DECISIONS and CLAUDE.md "Open decisions").


## 2026-12-17: scenario tests (#46)

- **A run failed 1 s after launch.** The second of two back-to-back runs said "Napoleon.exe exited". The previous game was still shutting down, so Steam started and dropped the new one (or restarted it under a new process ID). Fix: after closing the game, wait until the process is really gone, plus 3 s for Steam. While watching, if the game process vanishes and a new one appears within 10 s, follow the new one instead of calling it a crash. After the fix, 4 runs in a row passed.
- **A scenario passed before its last order reached the game.** The scenario counted as passed as soon as the bridge wrote its last order, so the run closed the game before Lua had read it. Fix: a scenario run passes only once Lua has logged `applied` for every order the bridge sent.

## 2026-12-17: building the automated test loop

- **Background click on Start Battle refused.** The screen-control tool can't click the game in the background: Napoleon's window (a DirectX surface) only accepts real mouse input. Fix: the test runner brings the window to the front itself and sends a real click with Windows' own mouse calls.
- **The click went nowhere at first.** Napoleon has two windows. The first one found was a hidden `D3DProxyWindow`, and Windows also ignored the request to bring the game to the front, because a background program isn't allowed to steal focus. Fix: find the window by its class name `Napoleon`, and tap the Alt key just before asking for focus, which Windows accepts.
- **A leftover state file could fool the bridge.** `twllm_state.txt` from the last battle stays in the game folder. The bridge would have decided on it and written an order before the new battle started, and Lua ignores any order already there at deploy. Fix: the runner moves the old state file into the run folder before launching.
- **Logs couldn't be lined up.** The Lua log only had `HH:MM:SS`, with no date, and logged nothing per tick, so a silent freeze looked the same as a quiet battle. Fix: full date on every line and a `tick N state written` line every 3 s, which doubles as a heartbeat for freeze detection.
- **No `rpfm_cli`.** The RPFM install has no command-line tool, so packs can't be built by a script. Worked around it: test battles are loose files and need no pack (see DECISIONS).

## Phase 4 gate runs (2026-12-18, live general)

- **#106 unit numbers shift** when a unit leaves the field; renumbered units ignore orders (controllers cached by index), attack targets and abilities land on the wrong unit. Seen in every test4 battle.
- **Crashes on test4:** 3 of 6 starts crashed in the first 1-2.5 min (Napoleon access violation 0x002549ac twice, 0x00216b2f once), with no order in flight. 2 of the 3 were wing runs. Cause unknown; nobody touched the PC. See "early game crashes (#113)" above: not the Start Battle click.
- **Squares stick:** units the reflex or a wing put in square ignored later move orders for minutes (unit 2, run 20261218-175956-test4, 18:08:06; left wing units 2/3 in 20261218-182514-test4). The reflex also squares units near the enemy general's escort while enemy infantry is close.
- **Unlimbered guns ignore move orders.**
- **Release + move in one batch** is rejected ("already has a movement order"); release, then move on the next send, works.
- **A wing agent can go silent** (centre wing sent 1 decision, then only waited); its units came back to the general after 120 s as designed.
- **test2 run started 2026-12-18 ~18:47 is not a valid commander result:** the general stopped deciding at ~6 min (usage limit), so the game's AI took our units for the rest. Drop its metrics row from the gate count.
