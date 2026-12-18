# Issues log

What broke, why, and how we fixed it. Newest first. Open follow-ups are listed first.

## Open follow-ups (as of 2026-12-17)

Ideas to make the test loop better, most useful first:

1. **Run the Lua checks locally.** `luacheck` and `busted` only run in CI, so a Lua typo shows up after a 45 s game launch or a push. Install them on Nathan's PC and run them before every `test_run`.
2. **Scenario tests for each order type (Phase 2 gate).** Let `test_run` take a short scenario (send order X, expect Y in the state file: attacked, halted, formation changed) instead of only "unit moved 10 m".
3. **Stop relaunching the game.** About 33 s of each 45 s run is loading. Probe whether the battle script can be reloaded in a running game (`system.ClearRequiredFiles`, `reload_battle_script` appears in the exe) or a battle restarted without quitting.
4. **Fast full battles for Phase 4.** CA scripts use `battle:modify_battle_speed`. A full-battle mode would play to the end at high speed and log the winner, losses on each side, API cost and decision times into `eval/metrics.md`.
5. **Better replay fixtures.** The checked-in snapshots cover only the first 9 s of test1. Save some from fighting and routing.
6. **Start Battle click position** is fixed for 1920x1080. Check it with a screenshot if the resolution changes.

Known problems:

- The report marks units with no guns (generals) as `ammo-low`, because their ammo is 0. It should only flag units that started with ammo.
- `data\battle_scripted.lua` in the game folder still loads the November hook probe (`pcall(require, "data.twllm_hook_probe")`). The clean original is `battle_scripted.lua.twllm-backup` next to it. Restoring it needs Nathan's OK, since it's a game file.
- `is_shattered` fails in our generated battle (`attempt to call field '?'`), so that column is always empty. Logged once per battle.
- One order per tick (see DECISIONS and CLAUDE.md "Open decisions").


## 2026-12-17: building the automated test loop

- **Background click on Start Battle refused.** The screen-control tool can't click the game in the background: Napoleon's window (a DirectX surface) only accepts real mouse input. Fix: the test runner brings the window to the front itself and sends a real click with Windows' own mouse calls.
- **The click went nowhere at first.** Napoleon has two windows. The first one found was a hidden `D3DProxyWindow`, and Windows also ignored the request to bring the game to the front, because a background program isn't allowed to steal focus. Fix: find the window by its class name `Napoleon`, and tap the Alt key just before asking for focus, which Windows accepts.
- **A leftover state file could fool the bridge.** `twllm_state.txt` from the last battle stays in the game folder. The bridge would have decided on it and written an order before the new battle started, and Lua ignores any order already there at deploy. Fix: the runner moves the old state file into the run folder before launching.
- **Logs couldn't be lined up.** The Lua log only had `HH:MM:SS`, with no date, and logged nothing per tick, so a silent freeze looked the same as a quiet battle. Fix: full date on every line and a `tick N state written` line every 3 s, which doubles as a heartbeat for freeze detection.
- **No `rpfm_cli`.** The RPFM install has no command-line tool, so packs can't be built by a script. Worked around it: test battles are loose files and need no pack (see DECISIONS).
