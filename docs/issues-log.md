# Issues log

What broke, why, and how we fixed it. Newest first.

## 2026-12-17: building the automated test loop

- **Background click on Start Battle refused.** The screen-control tool can't click the game in the background: Napoleon's window (a DirectX surface) only accepts real mouse input. Fix: the test runner brings the window to the front itself and sends a real click with Windows' own mouse calls.
- **The click went nowhere at first.** Napoleon has two windows. The first one found was a hidden `D3DProxyWindow`, and Windows also ignored the request to bring the game to the front, because a background program isn't allowed to steal focus. Fix: find the window by its class name `Napoleon`, and tap the Alt key just before asking for focus, which Windows accepts.
- **A leftover state file could fool the bridge.** `twllm_state.txt` from the last battle stays in the game folder. The bridge would have decided on it and written an order before the new battle started, and Lua ignores any order already there at deploy. Fix: the runner moves the old state file into the run folder before launching.
- **Logs couldn't be lined up.** The Lua log only had `HH:MM:SS`, with no date, and logged nothing per tick, so a silent freeze looked the same as a quiet battle. Fix: full date on every line and a `tick N state written` line every 3 s, which doubles as a heartbeat for freeze detection.
- **No `rpfm_cli`.** The RPFM install has no command-line tool, so packs can't be built by a script. Worked around it: test battles are loose files and need no pack (see DECISIONS).
- **Still open:** `is_shattered` fails in our generated battle (`attempt to call field '?'`), so that column is always empty. It's logged once per battle and doesn't affect anything yet.
