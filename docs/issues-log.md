# Issues log

What broke, why, and how we fixed it. Newest first. Open follow-ups are listed first.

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
- **Crashes on test4:** 3 of 6 starts crashed in the first 1-2.5 min (Napoleon access violation 0x002549ac twice, 0x00216b2f once), with no order in flight. 2 of the 3 were wing runs. Cause unknown; nobody touched the PC.
- **Squares stick:** units the reflex or a wing put in square ignored later move orders for minutes (unit 2, run 20261218-175956-test4, 18:08:06; left wing units 2/3 in 20261218-182514-test4). The reflex also squares units near the enemy general's escort while enemy infantry is close.
- **Unlimbered guns ignore move orders.**
- **Release + move in one batch** is rejected ("already has a movement order"); release, then move on the next send, works.
- **A wing agent can go silent** (centre wing sent 1 decision, then only waited); its units came back to the general after 120 s as designed.
- **test2 run started 2026-12-18 ~18:47 is not a valid commander result:** the general stopped deciding at ~6 min (usage limit), so the game's AI took our units for the rest. Drop its metrics row from the gate count.
