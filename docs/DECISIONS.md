# Architecture decisions

Newest first.

## 2026-12-17: Several orders in one file

**Decision:** One orders file can carry a whole batch. One `seq` line, then up to 30 `o=` lines (`o=action=move;unit=3;x=60;z=0;run=1`), then `end`. A file with no `o=` lines is still one order, in the old format. A bad `o=` line is skipped and logged; the rest run, each in its own pcall. A file that mixes both formats is rejected. `last_seq` stays the one batch `seq`.

**Why:** The bridge used to keep only the first valid order, because a second write in the same tick replaced the first before Lua read it. Phase 3 has to command the whole army each tick. One file, many lines, keeps the format Lua already parses.

**Replaces:** "One order per tick, for now" below.

## 2026-12-17: Phase 2 ran as an unattended build-review loop

**Cursor runs from the CLI, started by Claude Code.** The Cursor app gave Claude Code no way to see whether a ticket was being worked on. The Cursor CLI (`agent.exe`, installed from x.ai's Grok Build installer, signed in with Nathan's Cursor account) runs in a Terminal panel tab Claude Code can read. Each ticket gets its own git worktree (`--worktree issue-N`), so Nathan's main folder stays on `main`.

**Claude Code merged Phase 2's PRs itself,** with Nathan's OK (2026-12-17), only when CI was green, its review said Approve, and the order's scenario passed 3 runs in a row in game. To make that safe, `main` is now branch-protected: a PR and the `python` and `lua` checks are required, admins included, and force-pushes are off. Cursor runs with `--always-approve`. Beyond Phase 2, Nathan merges again unless he says otherwise.

**Lua checks run locally on Lua 5.1 (WSL Ubuntu).** busted on Windows needs a C compiler, so Cursor had been testing with Lua 5.4. Two review rounds on #41 were lost to a 5.1-only difference. Ubuntu in WSL runs the same versions as CI.

## 2026-12-17: Automated in-game test loop

Five decisions made while building `test_run`, the command that runs a smoke test in the real game without Nathan.

**Test battles deploy as loose files, no pack build.** Options: build a `.pack` with `rpfm_cli`, write our own pack writer, or copy loose files. RPFM on this PC has no `rpfm_cli` (only the windowed app and `rpfm_server`), and our generated battles already load as loose files under `data\twllm_battles\`. Picked loose files: nothing to download, nothing inside the game's own packs is touched. Packs are only needed again for the Lodi override or for shipping (Phase 6).

**Start Battle is pressed with a scripted mouse click.** Our battle boots into the deployment phase and waits for the player. CA's scripts have no call that ends deployment (`bm:setup_battle` only runs a callback after the player clicks), and the Lua UI script behind the button isn't reachable from the battle script. Background clicks through UI automation are refused because the game window only takes real mouse input. Picked: Python brings the game window to the front and clicks at a fixed fraction of its client area (the button's spot at 1920x1080). Cost: the game takes the screen during a run. Revisit if a resolution change moves the button.

**The bridge saves snapshots, not Lua.** The task asked for Lua to save each state. Lua 5.1 can't create a folder without `os.execute` (a console window every time), and the bridge already reads every state. Picked: the bridge copies each new state into `runs/<run>/snapshots/`. Same files, and the in-game side stays tiny.

**One order per tick, for now.** The orders file holds one order, and Lua reads it every 3 s, so two writes in one tick would lose the first. The bridge sends the first valid order and counts the rest as dropped. Replaced the same day by "Several orders in one file" above.

**A smoke test passes when the ordered unit moves 10 m.** Lua logging "applied" only proves the call didn't error (control calls return nil). Reading the unit's position from the state file proves the order worked.

## 2026-11-01: Custom battles are battle XMLs we generate

**Decision:** We don't hook the game's Custom Battle menu. Python generates a battle XML (map, armies, positions) that names our battle script, writes it to `data\twllm_battles\<name>\`, and sets `game_startup_mode battle <xml>;` in `user.script.txt` so the game boots straight into it.

**Why:** Custom battles have no battle script, and the only Lua that runs in them (`battle_scripted.lua` and the advice events) has no `empire_battle` and can't give orders. Probes 4 and 5 confirmed this. A generated XML gives us any map and army we want, with our script and the full battle API, and it worked in game first time. It also makes test battles repeatable for Phase 4.

**Replaces:** overriding Lodi as the only way in. Lodi still works and stays as a second test battle.

## 2026-10-31: Lua CI runs stock Lua 5.1 plus a luacheck `napoleon` std

**Decision:** The CI Lua job installs Lua 5.1 and runs `luacheck game/` and `busted tests/lua`. luacheck checks game files against a `napoleon` standard: Lua 5.1 without `math.huge`, plus the game globals the battle script is allowed to use.

**Why:** The game's Lua is missing parts of 5.1 (`math.huge` is nil) and its numbers are single precision. Both of those passed stock Lua on a developer machine and only failed in the game.

**Replaces:** nothing.

## 2026-10-31: Orders file is `key=value` lines ending in `end`

**Decision:** Python and Lua exchange orders through `twllm_orders.txt` in the game root: one `key=value` per line, last line `end`. Keys for Phase 0: `seq`, `unit`, `x`, `z`, `run`. Optional `action` is `move` (the default when it is missing) or `release`, which only needs `seq` and `unit`. Lua ignores unknown keys, so we can add keys later without breaking old scripts. Python writes it atomically (temp file + rename). The state file `twllm_state.txt` uses the same style.

**Why:** Lua 5.1 has no JSON library and the in-game side has to stay tiny. This format parses with `string.match` and `tonumber`, and the `end` line plus `seq` let Lua ignore half-written, stale and repeated files.

**Replaces:** nothing.

## 2026-10-31: Cursor builds and opens PRs, Claude Code reviews

**Decision:** Each ticket is a GitHub issue. Cursor takes one issue end to end: branch, code, checks, commit, push, open PR. Claude Code reviews the PR and posts a verdict. Nathan merges.

**Why:** The writer shouldn't review its own work, but every handoff between tools is a place to break. The earlier setup (a Cursor stop hook writing a marker file, a Claude Code listener polling for pushes, Nathan pushing by hand) had too many moving parts and only worked while a Claude Code session was open. Now the issue is the brief and the PR is the "done" signal, both of which live on GitHub.

**Replaces:** the Cursor stop hook (`.cursor/hooks.json`) and the push listener.

## 2026-10-31: Layered (n-tier) Python package

**Decision:** All Python lives in one package, `src/tw_general/`, split into layers:

| Layer | Does | May import |
| --- | --- | --- |
| `controllers/` | Entry points (tick loop, viewer routes). Thin: call a service, return. | services, models |
| `services/` | All decisions and logic | repositories, clients, models |
| `repositories/` | Reading and writing files (state, orders, logs) | models |
| `clients/` | Talking to external APIs (Claude) | models |
| `models/` | Pydantic data shapes | nothing in the project |

**Why:** Nathan asked for a controller/service structure. It also fits the testing plan: services take repositories and clients as constructor arguments, so every piece of logic can be tested with fakes, without the game or the Claude API. Keeping file I/O in one layer means a bridge change (Plan A to the log fallback, say) touches only `repositories/`.

**Rules:**
- Imports only go downward. `import-linter` checks this in CI, so a bad import fails the PR.
- No DI framework, abstract base classes or interfaces unless a second implementation actually exists. `main.py` wires things up by hand.
- The Lua side in `game/` stays flat. It is a few hundred lines and has to stay minimal.

**Replaces:** the earlier `bridge/`, `brain/`, `viewer/` top-level folders.
