# Architecture decisions

Newest first.

## 2026-12-18: A fresh, short context for every decision

The first gate battles ran the general as one long Claude Code conversation: every decision re-read the whole battle, and the run hit Nathan's usage limit after three battles. Nathan made this a rule: every commander, general or wing, decides through one `claude -p` call per decision (`commander auto`, #107) with a fresh, short prompt.

- **Sent each call:** our own system prompt (playbook + order menu, identical every call so prompt caching reuses it), a memory of at most ~600 characters (plan, last 2 decisions, last rejections), and the report, changes only (#108).
- **Not sent:** Claude Code's own system prompt and tools, settings, CLAUDE.md, MCP servers (`--system-prompt`, `--tools ""`, `--setting-sources ""`, `--strict-mcp-config`, `--no-session-persistence`, run from an empty folder). Measured: about 1,000 input tokens of fixed overhead, 0.6 s on Haiku.
- **Model:** Haiku by default, Sonnet as an option; tokens are logged per decision so the choice is made from battle results.
- **Pace:** one decision every 20 s or more; the Lua reflexes (square, face the enemy) do the fast work.
- Still Nathan's own plan through the Claude Code CLI: no paid API.

## 2026-12-18: Wing commanders for full-size battles

Nathan wants battles at Napoleon's full army size (20 units a side). One general reading the whole report every decision is too slow there: the report is about three times longer, and today's orders already arrive about 8.5 s after each report. So command gets three layers, like a real army:

- **General**: one live session, strongest model, every 30-60 s. Assigns units to wings (`assign`) and gives each wing its intent (`intent`). May still order any unit; his order wins.
- **Wing commanders**: 2-4 long-lived live sessions (background subagents of the general's session, a faster model allowed), every 5-10 s. Each loops `commander wait/send --wing NAME` on its own folder, sees its own units in detail and the rest summarised, and may only order units it owns.
- **Drill**: Lua reflexes every tick (#84), no waiting on anyone.

Files only and no paid API, as before. The bridge keeps one owner per unit, refuses orders from the wrong wing, merges all loops into one orders file, and logs every loop. A silent wing keeps its last orders, then hands its units back to the general. Turned down: a fresh subagent per decision (cold start every time, too slow) and wings that share units (two commanders steering one regiment). Tickets #88, #89, #90, measured on the 20-v-20 battle from #86 against a single general.

## 2026-12-18: Napoleon only

Nathan took Empire: Total War out of the plan for now. The old Phase 5 (port to Empire) is gone, so shipping is now Phase 5. Nothing is built for Empire. The Lua and Python sides still only talk through files, so a port stays possible if it comes back. Phase 4 aims at full-size Napoleon battles (20 units a side) instead.

## 2026-12-17: Phase 3 decisions

Asked of Nathan before any Phase 3 ticket. Items marked *provisional* are defaults he hasn't confirmed; they are settings, not code.

**No paid Claude API. A live Claude session is the general** (Nathan). Nathan is on the Claude Pro plan, which includes no API credits, and doesn't want API costs. So no part of the plan calls the Claude API: no API client, no API key, no spending caps. Instead a live session (Claude Code, the same kind that builds this project) commands the army. The bridge writes a decision request; the session runs `python -m tw_general.controllers.commander wait`, which prints the report, the order menu and the playbook, and answers with `commander send`, which validates the orders and hands them to the bridge. The session repeats that until the battle ends. Anyone with Claude Code can do the same by following the commander instructions in the repo. Turned down: the paid API with a spending cap (cost); a decider that calls the API through Claude Code's own login (not how that login is meant to be used).

Consequences:
- **The general is slow:** about 10-30 s per decision instead of 1-2 s. The bridge never waits for it. Between decisions, units keep their last orders. If the general is silent for too long (*provisional*: 60 s), the bridge hands our units back to the game's AI, and takes them back when the general answers again.
- **Slow the battle down while the general thinks**, if Napoleon allows it. CA's scripts use `battle:modify_battle_speed`; it is not yet confirmed in Napoleon, so a probe ticket comes first.
- **The general sees only text** (the report) and sends only menu orders as JSON. Python validates every order against the live unit list before Lua sees it, as before.
- A long battle fills a session's context and uses the user's plan allowance. Keep each request small (the report already aims for under 2,000 tokens).

**Several orders per tick: one file, many lines** (Nathan's pick). Built in #64; see "Several orders in one file" below.

**Lua's tick stays at 3 s.** The general answers at its own pace; each answer reaches the game within 3 s.

**Display at battle start: Plan only** (*provisional*). One line of the general's plan in the in-game advisor box. Every request and decision is always logged to the run folder. The hotkey and the Full mode (the general's whole reasoning on screen) come later.

## 2026-12-17: Several orders in one file

**Decision:** One orders file can carry a whole batch. One `seq` line, then up to 30 `o=` lines (`o=action=move;unit=3;x=60;z=0;run=1`), then `end`. A file with no `o=` lines is still one order, in the old format. A bad `o=` line is skipped and logged; the rest run, each in its own pcall. A file that mixes both formats is rejected. `last_seq` stays the one batch `seq`.

**Why:** The bridge used to keep only the first valid order, because a second write in the same tick replaced the first before Lua read it. Phase 3 has to command the whole army each tick. One file, many lines, keeps the format Lua already parses.

**Replaces:** "One order per tick, for now" below.

## 2026-12-17: Phase 2 ran as an unattended build-review loop

**Cursor runs from the CLI, started by Claude Code.** The Cursor app gave Claude Code no way to see whether a ticket was being worked on. The Cursor CLI (`agent.exe`, installed from x.ai's Grok Build installer, signed in with Nathan's Cursor account) runs in a Terminal panel tab Claude Code can read. Each ticket gets its own git worktree (`--worktree issue-N`), so Nathan's main folder stays on `main`.

**Claude Code merged Phase 2's PRs itself,** with Nathan's OK (2026-12-17), only when CI was green, its review said Approve, and the order's scenario passed 3 runs in a row in game. To make that safe, `main` is now branch-protected: a PR and the `python` and `lua` checks are required, admins included, and force-pushes are off. Cursor runs with `--always-approve`. Nathan extended this to Phase 3 (2026-12-17): Claude Code merges every Phase 3 PR on the same terms and reports to him when the phase gate is reached. The gate battle itself is run with him.

**Lua checks run locally on Lua 5.1 (WSL Ubuntu).** busted on Windows needs a C compiler, so Cursor had been testing with Lua 5.4. Two review rounds on #41 were lost to a 5.1-only difference. Ubuntu in WSL runs the same versions as CI.

## 2026-12-17: Automated in-game test loop

Five decisions made while building `test_run`, the command that runs a smoke test in the real game without Nathan.

**Test battles deploy as loose files, no pack build.** Options: build a `.pack` with `rpfm_cli`, write our own pack writer, or copy loose files. RPFM on this PC has no `rpfm_cli` (only the windowed app and `rpfm_server`), and our generated battles already load as loose files under `data\twllm_battles\`. Picked loose files: nothing to download, nothing inside the game's own packs is touched. Packs are only needed again for the Lodi override or for shipping (Phase 5).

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
