# CLAUDE.md — Total War LLM General

## What this project is

A mod where Claude commands one side of a battle in Napoleon: Total War. (Empire: Total War is out of the plan for now, Nathan 2026-12-18.) On the gate battles Claude commands the player's side and fights the game's AI. Its prompts and plans can be shown on screen with a toggle.

Full roadmap with diagrams (private link, Nathan's): https://claude.ai/artifact/2TSEGW6kKLx91zaepzjVSF

## Roles

- **Nathan**: product owner. Runs the game and in-game tests on his Windows PC, makes product calls, merges PRs (Claude Code merges Phase 2 and Phase 3 PRs itself with his OK, see below).
- **Cursor**: builder. Runs as the Cursor CLI (`C:\Users\Nathan\.grok\bin\agent.exe`), started by Claude Code in a Terminal panel tab, one issue at a time, in its own git worktree. It writes the code on a feature branch, runs the checks, commits, pushes, and opens the PR. Its workflow is in `.cursor/rules/workflow.mdc`.
- **Claude Code (you)**: senior engineer and reviewer. You:
  - Turn roadmap phases into small GitHub issues with clear acceptance criteria. The issue is Cursor's whole brief, so write it as one.
  - Review every Cursor PR when Nathan asks (see Review workflow). You never write the code you review.
  - Own architecture decisions and record them in `docs/DECISIONS.md`
  - Keep this file, `docs/SPEC.md`, and the test/CI setup accurate
  - Write small fixes and test scaffolding when asked, but leave feature work to Cursor
  - Push back when a change doesn't match the spec, skips tests, or adds risk. Explain why and suggest the fix.

## Architecture (one tick, every ~3 s)

```
Lua battle script (in game)          Python bridge (on Nathan's PC)              Live Claude session (the general)
reads units on a repeating timer --> state file --> bridge writes a decision request -->  `commander wait` prints report + playbook
UnitController executes orders  <--  orders file <-- validator drops bad orders  <--  `commander send` (plan + unit orders, JSON)
                                                 \-> decision log (every request and decision)
```

- **No paid Claude API (Nathan, 2026-12-17).** The general is a live Claude session (Claude Code, like the one that builds this project), using the user's own Claude plan. It talks to the bridge through a small command-line tool and files, like everything else here. Never add a paid API client.

- Lua and Python only talk through files. Either side can be swapped without touching the other.
- Claude never sends free-form commands. It picks from a fixed order menu, and Python validates every order against a schema and the live unit list before Lua sees it.
- Instant reflexes (e.g. form square when cavalry charges) run in Lua without waiting for the general.
- If the general is slow or silent, units keep their last orders, and after a longer silence they go back to the game's AI. The battle must never stall or crash because of us.

## Battle scripting API (from CA's Battle Script Documentation)

The docs are Shogun 2 era, so every function must be confirmed in Napoleon during Phase 0.

- Root: `battle = empire_battle:new()`, `battle:alliances():item(n):armies():item(1):units()`
- Unit reads: `position()`, `bearing()`, `number_of_men_alive()`, `initial_number_of_men()`, `is_routing()`, `is_shattered()`, `ammo_left()`, `is_cavalry()`, `is_infantry()`, `is_artillery()`, `is_idle()`, `unit_in_range(u)`, `unit_distance(u)`
- Control: `army:create_unit_controller()`, `add_units`, `take_control`, `release_control`, `goto_location`, `goto_location_angle_width`, `attack_unit(target, primary, fast)`, `attack_location`, `change_formation`, `fire_at_will(bool)`, `skirmish(bool)`, `halt`, `withdraw`
- AI planner (fallback when we're too slow): `alliance:create_ai_unit_planner()`, `defend_position(vec, radius)`, `attack_unit(u)`
- Timing: `register_repeating_timer(name, ms)`, `register_battle_phase_handler(name)` (start the loop on the `Deployed` phase)
- Output: `battle:print()` writes to lua.log; `show_advisor_message(key, text)` / `close_advisor()` for the in-game display
- Reloading: `system.ClearRequiredFiles()` clears cached required files, which enables the log-and-reload bridge fallback
- Positions: `battle_vector(x, y, z)`; x/z are meters from map center, y is height

## Bridge plans

1. **Plan A**: Lua writes a state file and reads an orders file with `io.open`.
2. **Plan A fallback**: Lua prints state to lua.log (Python tails it); Python rewrites a small `orders.lua` that the script reloads each tick.
3. **Plan B**: memory reading via a helper process (WALI-style). Last resort.

## Phase 0 findings (confirmed in game, 2026-10-31, issue #6)

- Install: `D:\SteamLibrary\steamapps\common\Napoleon Total War` (Steam). Config: `%APPDATA%\The Creative Assembly\Napoleon\scripts\`.
- **Lua 5.1. `io`, `os`, `require`, `loadstring`, `debug` all work.** Battle Lua can write and read files (relative paths land in the game root). **Plan A is viable.**
- `system.ClearRequiredFiles` exists, so the reload fallback is available too.
- `data\battle_scripted.lua` is a loose file that runs on every battle load, custom battles included. But `empire_battle` is **nil** there, so no unit access from it.
- The battle API only exists inside a battle's own script: a battle XML's `<battle_script>` tag points to a `.battle_script` next to the XML, e.g. `napoleon_historical_battles\lodi\lodi_battle.battle_script` in `data.pack` (lowercase in the pack index; not `battles\...`). Those scripts confirm `empire_battle:new()`, `alliances()`, `create_unit_controller()`, `add_units`, `take_control()`, `release_control()`, `attack_unit(u, bool, bool)`, `goto_location_angle_width(pos, angle, width, run)`, `register_repeating_timer("fn_name", ms)`, `register_battle_phase_handler("fn_name")` with `event:get_name()` (`"Deployment"`, `"Deployed"`), and `battle_vector:new()` + `:set(x, y, z)` / `:get_x()`.
- **Mod packs:** build with RPFM (Game Selected = **Napoleon**, or it writes PFH5, which Napoleon can't read). Enable with `mod <name>.pack;` in `user.script.txt`, which **must be UTF-16 LE with BOM** like `preferences.script.txt`. New, uniquely named files in our pack load fine (`require "data.twllm_ping"` worked).
- **A Mod pack can replace a `data.pack` file at the exact same path.** `twllm_probe.pack` (type Mod, in `user.script.txt`) with `napoleon_historical_battles\lodi\lodi_battle.battle_script` replaced Lodi's script. Earlier "can't override" results used the wrong path (`battles\lodi\...`). Our script replaces Lodi's entirely, so the scripted Austrian moves stop and uncontrolled units fall back to the game's battle AI.
- **Probe 2 in Lodi (the battle API works):** `empire_battle:new()` ok; 2 alliances, 15 + 20 units read with `position()` (`get_x/y/z`), `bearing()`, `number_of_men_alive()`, `initial_number_of_men()`, `is_cavalry/infantry/artillery()`, `is_routing()`, `ammo_left()`. **`is_idle()` doesn't exist** in Napoleon. `register_battle_phase_handler` fires `Startup`, `Deployment`, `Deployed`. `register_repeating_timer("fn", 3000)` ticks every 3 s. `create_unit_controller()` + `add_units` + `take_control()` + `goto_location(vec, false)` ran without error and enemy unit 1 then moved about 63 m toward the target in 30 s. These calls return nil, so check results by reading positions.
- **Unit control confirmed (probe 3, `game/napoleon/phase0_probe3.battle_script`):** after `take_control()` the Austrian general stopped following the AI. Ordered to (536, 363), away from the French (the spot Lodi's own script uses), he headed there while an untouched unit next to him marched the other way. He went at walking pace (`goto_location(vec, false)`) and slowed to a crawl after about 50 m, probably blocked by terrain or units. An order to a spot he can't reach (200 m due north) fails silently: he just stands still. So orders need reachable targets and a "no progress" check.
- Battle registry: `db\battles_tables\battles` (key e.g. `NHB_Lodi`, type `napoleon_historic`, XML path, screenshot, intro movie, year). A brand-new battle would also need `battle_sequences` and `battles_to_battle_sky_types_junctions` rows plus `battles_localised_name_<key>` / `battles_description_<key>` loc text. Not needed while overriding Lodi works.
- RPFM can't save a pack while Napoleon is running ("Access is denied", os error 5). Quit the game first.
- **Napoleon's Lua is not stock 5.1.** `math.huge` is nil (use `n - n ~= 0` to reject NaN/inf). Confirmed present: `math.floor`, `string.gmatch/match/gsub/format`, `table.concat`, `os.date`, `io.open`. Only use functions confirmed in game; the battle script logs a `lua libs:` line at load.
- **Lua numbers are single-precision floats** (about 7 significant digits). A 13-digit `seq` rounds to steps of 131072, so compare IDs as text, never as numbers. Map coordinates are fine.
- **Phase 0 gate passed (2026-10-31, #12, #15, #17):** `send_order` wrote `twllm_orders.txt`, and the Lodi script picked each order up within 3 s. The general ran toward the church, then a second order 33 s later turned him around and walked him back. A leftover order at deploy was ignored. An earlier run had ignored the second order because of the float rounding above; #17 fixed that by comparing `seq` as text.
- **`release_control()` works (2026-11-01, #20/#23):** after `--release` the general stopped heading for the church and the game's AI moved him elsewhere. A later move order took control again (new controller) and he headed back toward the church, though his path went around the town first, so judge progress over a longer window than one tick.
- **Never call `vfs.exists` or `package.loaders[i]` directly.** Both crashed the game natively, where pcall can't catch it.
- **Custom battles come from our own battle XML (2026-11-01).** The advice/trigger events fire in custom battles but run in a separate Lua state with no `empire_battle`, and their `effect` table can't give orders, so there's no hook into the game's own Custom Battle menu. Instead, `game_startup_mode battle data/<path>.xml;` in `user.script.txt` boots the game straight into any battle XML. A loose XML in `data\twllm_battles\test1\` (map `nap_mp_grassy_flatlands`, 6 French vs 7 Austrian units, `<battle_script>` = a copy of our Lodi script) loaded with no pack edit, and `send_order` moved Beaulieu from (-1.5, -366) to (-1.6, -8.7). The game moves units a little at deploy, so read real positions from the state file. XML `<position x y>` is game x/z. Probe: `game/napoleon/phase0_probe4_hooks.lua`.
- Controlled units fire on their own once an enemy is in range (attack test, #42), unless fire at will is off.

## Phase 2 findings (confirmed in game, 2026-12-17)

Every order has a scenario in `eval/scenarios/` that passed 3 runs in a row: `move_then_halt`, `attack_unit`, `fire_at_will`, `facing_and_width`, `abilities`, `camera`.

- **`halt()` only pauses a unit.** It resumes its last `goto_location` about 15 s later. Our halt also sends `goto_location` to the unit's own position (#49), so it stays put. A running general overshoots about 8 m, and his horsemen keep shuffling a few metres while standing.
- **Attack:** `attack_unit(target, true, run)` marches the unit in; it opens fire at about 90 m. At 100 m nobody fires.
- **Ammo is the unit's total rounds,** so it falls when men die (about 10 rounds per man in test1). "Did it fire?" checks compare rounds per living man.
- **Fire at will off** holds fire even while the unit is being shot. Skirmish and melee apply without errors (not visible in the state file).
- **Facing:** `goto_location_angle_width` takes degrees, 0 = towards +z, clockwise: the same as `bearing` in the state file. Width is passed as CA's scripts do but is not yet confirmed by eye.
- **`square_formation` is a toggle:** ordering it again takes the unit out of square. `unlimber` looks right in screenshots (Nathan to confirm).
- **Camera:** `battle:camera():move_to(target, camera_position, seconds)` works from our script and doesn't affect control.

## Phase 3 findings (confirmed in game, 2026-12-18)

- **Battle speed:** `battle:modify_battle_speed(n)` works (#66, PR #75). At 0.5 a walking unit kept 0.30-0.44 of its normal pace (3/3 runs), and 1 restores it. **The repeating timer runs on game time**, so at speed s Lua reads the orders file every 3/s real seconds (6 s at 0.5). **Speed 0 pauses the battle and our timer with it, and nothing can unpause it**: the battle freezes for good. Allowed range is 0.1 to 1.
- **Advisor box:** `battle:show_advisor_message(key, "")` works only with a key the game knows (`"CreativeAssembly.HB_Lodi_Intro_1"` showed Lodi's intro). **Our own text crashes Napoleon natively**: `("", text)` crashed 3/3, and a made-up key with our text crashed too; `pcall` can't catch it. No other battle-script call in `data.pack` puts text on screen. So the plan goes into the orders file and the Lua log (`plan: <text>`), not the advisor (#69, PR #78). Showing it on screen needs our own text in a mod pack: #80.
- **Commander loop:** a live session commanded test1 through `commander wait` / `send` (#67/#68, PRs #76/#77). A decision is applied on the next Lua tick after `send` (about 3 s), and the next request carries its result.
- **Nobody attacks on their own.** A 25-minute full battle with the scripted decider ended with no losses on either side (#70, PR #79): the game's AI holds our Austrians in place and the French player side stands idle. The general has to take the fight to them for a battle to end.
- The smoke test (`unit_moved` on our unit 1) ends a run as soon as unit 1 is 10 m from where it deployed, even if it was told to halt, so use `--full-battle` for commander runs.
- The battle phases logged are `Startup`, `Deployment`, `Deployed`, and **`Complete` when the player quits the battle** (seen in the gate run). `VictoryCountdown` hasn't been seen yet. `test_run --full-battle` ends on either.
- **Alt-tabbing out of the game during a battle can crash it.** Gate attempt 1 crashed (access violation inside Napoleon.exe, `0x00216b2f`) while Nathan switched windows; our script had done nothing new for 48 s. During a run, nobody touches the game window.
- **Not every unit has every ability.** `rally` on our infantry unit 3 failed in game (`perform_special_ability ... does not support this special ability`); pcall caught it and the battle went on. The menu and validator should only offer abilities a unit has (Phase 4).
- **Cavalry beat the live general.** In the gate battle the general's orders reached the game about 8.5 s after each report, too slow to form square against a charge: French cavalry broke three regiments in turn. Square on approaching cavalry belongs in a Lua reflex (Phase 4).
- **Phase 3 gate passed (2026-12-18, #71):** a live Claude session commanded test1 through `commander wait`/`send` for 8.4 minutes of battle: 22 decisions, all logged, no rejected orders, no silence fallback, no Lua or bridge errors. It ended when Nathan quit (`Complete`). Men: ours 816 -> 513, theirs 588 -> 419. Nathan counted it as the gate. Fixtures: `tests/fixtures/replay/commander_full/` (ticks 150-160) and `tests/fixtures/commander_gate_run/` (decision log and summary).

## Phase 4 findings (confirmed in game, 2026-12-18)

- **Alliance 0 is always the human player.** That is the first side in the battle XML. `<non_playable />` does not change it: the tag stays on alliance 1, and nothing moves the player's units unless someone orders them. Putting the tag on the French left the Austrians as the side that moved.
- **The other side is always the game's battle AI.** It defends while the clock favours it, and attacks when `timeout_winning_alliance_index` gives the win to the other side. On `ai_attacks` (vanilla, 8 minutes) the Austrian AI marched about 650 m, from z=-360 to the French line, and the fight was starting when time ran out.
- **Gate battles command the player.** test2, test3 and test4 set `our_side` to 0 and `timeout_winner` to 0, so Claude commands the player's side and the AI has to attack. The armies are arranged from Claude's side: test2's enemy is cavalry-heavy, test3's enemy has the guns, and test4's enemy is the French mix. test1 and `ai_attacks` stay as on main. French ability rows are filled from `french_probe` during review; they are not in the table yet.

## Test loop: running the game without Nathan (2026-12-17, PR #39)

- **One command runs a smoke test in the real game:** `.venv/Scripts/python -m tw_general.controllers.test_run --battle test1`. With Steam open and Napoleon closed, it deploys the battle, starts the bridge, sets the startup line, launches the game, clicks Start Battle, waits until the bridge's order moves our unit 1 at least 10 m, then kills the game, removes the startup line, and writes PASS/FAIL. It takes about 45 s, about 33 s of which is the game loading. It passed 4/4. Use it to check any change in the real game.
- **Output:** `runs/<date-time>-<battle>/` (git-ignored): `summary.txt`, `result.json`, `lua_log.txt`, `bridge_log.txt`, `metrics.json`, `snapshots/`. Read `summary.txt` first, then the two logs side by side (both have full timestamps). Steps, timeouts and failure rules are in `docs/SPEC.md`, "Test loop".
- **The bridge** (`controllers/bridge.py`, `services/bridge_service.py`) is the tick loop Phase 3 builds on. Its decider is a stand-in (`ScriptedDecider`, no API). The live-session general goes in as another decider with the same `decide(state, report) -> Decision` shape.
- **Start Battle needs a real click.** No script call ends deployment, and background UI clicks are refused (the game window only takes real mouse input). `clients/game_client.py` taps Alt, brings the `Napoleon`-class window to the front (not `D3DProxyWindow`), and clicks at (0.5, 0.178) of the client area. That position was measured at 1920x1080. The game takes the screen during a run.
- **No packs in the loop.** RPFM on this PC has no `rpfm_cli`. Test battles are loose files, so `controllers/deploy.py` just copies them, backing up anything it replaces to `<game>\twllm_backups\`.
- **Before each run,** an old `twllm_state.txt` is moved into the run folder. Otherwise the bridge would act on the last battle and write an order that Lua then treats as the deploy baseline and ignores.
- **Scenarios (#46):** `test_run --scenario NAME` plays `eval/scenarios/NAME.json`: orders, waits, marks, screenshots and checks against the state file. Format in `docs/SPEC.md`, "Scenarios". Each Phase 2 order gets a scenario; Phase 2's gate is all of them passing in game.
- **Replay tests:** copy a run's `snapshots/*.txt` into `tests/fixtures/replay/<name>/` and `tests/integration/test_replay.py` picks them up.
- **Lua checks run locally** on Lua 5.1 in WSL Ubuntu, the same as CI: `wsl -d Ubuntu -e bash -c 'cd /mnt/c/<repo path> && busted tests/lua && luacheck game/'`. On Lua 5.1, busted gives each spec file its own environment, so globals a spec sets for the battle script must go on `_G`.
- Follow-ups and known problems: `docs/issues-log.md`. Metrics per batch of runs: `eval/metrics.md`.

## Phases and gates

We move on when the gate passes, not on a date.

| Phase | Work | Gate |
| --- | --- | --- |
| 0 Bridge spike | Lua reads units, files go in and out | A Python file makes one unit move in battle |
| 1 Read the battlefield | Full state every tick, parsed in Python | Report matches what's on screen |
| 2 Remote control | Hand-written orders, no AI | Every order in the menu works |
| 3 Claude takes command | A live Claude session commands through files, validator, decision log | Claude finishes a full battle without a crash |
| 4 Make it good | Playbook, Lua reflexes, test battles | Beats vanilla AI more often than it loses |
| 5 Ship it | Public repo, README, demo video | Anyone can install it from the README |

**Current status:** Phase 0 gate passed (2026-10-31, #17). Phase 1 gate passed (2026-12-17, Nathan checked the report against the screen at tick 21 of test1). **Phase 2 gate passed (2026-12-17):** every order in the menu (move, release, halt, attack, fire at will, skirmish, melee, facing and width, special abilities) has an in-game scenario that passed 3 runs in a row. Claude Code ran Phase 2 unattended with Nathan's OK: it started each Cursor ticket, reviewed it, tested it in game and merged it. Open for Nathan: confirm the unlimber screenshot; line width isn't confirmed by eye. **Phase 3 built (2026-12-18):** a live Claude session is the general, with no paid API. Merged: several orders per file (#64, PR #72), order checks (#65, PR #74), battle speed (#66, PR #75), commander decider (#67, PR #76), commander tool, playbook and skill (#68, PR #77), plan in the orders file and Lua log (#69, PR #78; on-screen display is #80), full battles in `test_run` (#70, PR #79). Claude Code merged them with Nathan's OK. **Phase 3 gate passed (2026-12-18, #71):** a live session commanded test1 for 8.4 minutes of battle with no crash (see Phase 3 findings). **Phase 4 built, gate treated as passed (2026-12-19):** on top of the earlier work (playbook, reflexes, #115-#117, `commander auto`), this round added the `line` order (#141, PR #142), skirmishers 8 m ahead of the line with Light Infantry Mode on at the start (#154, #155), auto-engage that stands off at musket range (#150, #151), square release that ignores routing, shattered and remnant cavalry (#157), and no gun-guard logic (#160). Win rule agreed with Nathan: end with more than 2x the French men, or the French routed. test5 (2 enemy cavalry, Haiku, 20-minute cap): 3 wins, 2 losses, and 1 game crash while ahead on the final code (men 816->554 vs 808->85, 816->635 vs 808->22, 816->544 vs 808->174 wins; 816->57 and 816->0 losses). Gate battles: test2 816->468 vs 548->21 and test3 944->683 vs 476->96 count as wins; test4 2440->1172 vs 2256->1025 is close and does not. `ai_attacks` is not a valid test: it puts the commander on the AI's side while the player side stands idle, so there is no fight. Fix is `our_side` 0 in its battle file (not done).

## Phase 4 findings (2026-12-19)

- **Per-decision general works and is cheap.** `commander auto --model haiku`: about 6.8 s per decision, replies about 550 characters, about 1,700 cached input tokens, 0.001 USD notional. Reported output tokens are ~1,000 per call even though the reply is short, so most of that is hidden model reasoning the CLI can't cap. A 20-minute battle takes about 61 decisions. `auto` stops by itself after 3 quiet waits.
- **A fix that adds code to `twllm_parse_orders` can break the game.** PR #118 added ~6 lines to that function and orders then failed (`bad argument #2 to format, got function` in the move handler) or the script stopped ticking. Declarations and a new parser function alone were fine; moving the parsing out did not help. Cause not found. The battle script's big functions seem fragile in Napoleon's Lua: test every Lua change with `move_then_halt` first.
- **Leaving square needs a second tick.** A unit coming out of square ignores a move given on the same tick. #116 holds the order for the next tick. A walking unit covers about 28 m in 30 s.
- **Early crashes are not our click.** All three crashed gate runs died 1-2 minutes into the battle, inside `Napoleon.exe` (0x002549ac twice, 0x00216b2f once); cause unknown (`docs/issues-log.md`). The four final-code gate battles did not crash.
- **The 20-minute cap hides wins.** Our side led on men in every gate battle, but nobody is beaten in 20 minutes, so the result is a draw.
- **Loss pattern (test5):** the AI masses 4 infantry units on our centre, our line degrades into a loose blob facing several ways, and flank or rear attacks rout units one by one. Candidate fix, not built: re-form the line facing the enemy on a timer instead of once.
- **Stuck in square came from our own change:** square release counted any cavalry with men left (remnants, routing). Now only live, non-shattered cavalry with 25+ men counts (#157). Re-sending `line` every decision also re-walked squared units; `line` and the validator now skip them (#145).

## Decisions made

- Napoleon only. Empire is out of the plan for now (Nathan, 2026-12-18); the bridge still keeps the game side separate, so a port stays possible later.
- Python 3.12 outside the game, Lua inside. Files are the only interface.
- Prompt display has three modes on one hotkey: **Off**, **Plan only**, **Full** (local web viewer). Every prompt and reply is always logged to a file, whatever the mode. The in-game advisor can't show our own text without a mod pack (Phase 3 findings), so Plan only means the Lua log for now; #80 is the on-screen version.
- Tactics come from a short written playbook (`src/tw_general/prompts/playbook.md`) plus real unit stats from the game's data tables, improved from battle logs. No fine-tuning.

## Phase 3 decisions (2026-12-17, details in `docs/DECISIONS.md`)

- **Several orders per tick:** one orders file, one `seq` per batch, one `o=` line per order (`o=action=move;unit=3;x=60;z=0;run=1`). A file without `o=` lines is still one order in the old format.
- **No paid API.** A live Claude session commands the army through the `commander` tool (wait for a request, send orders). Nathan is on Claude Pro, which has no API credits, and doesn't want API costs. Nothing in the plan calls the Claude API.
- **Fresh, short context for every decision (rule, Nathan 2026-12-18).** Every commander (general and each wing) decides through one short `claude -p` call per decision (`commander auto`, #107), never one long conversation that re-reads the battle. Each call sends only our own system prompt (playbook + order menu, the same every call so it is cached), a memory of at most ~600 characters (plan, last 2 decisions, last rejections), and the report (changes only, #108). No Claude Code tools, settings, CLAUDE.md or MCP servers in the call. Cheapest model that wins: Haiku by default, Sonnet as the option. Log tokens per decision. A long-running general session is only for starting runs and reading summaries.
- **Slow general.** A live session takes about 10-30 s per decision, so the bridge never blocks on it: units keep their last orders, and the battle slows down or pauses while the general thinks if Napoleon allows it (to be probed).

## Open decisions (ask Nathan)

- Display at battle start: proposed Plan only (today: the plan is logged, not shown on screen; see #80).
- How long the general may stay silent before our units go back to the game's AI (proposed 60 s).

## Repo layout

The Python side is layered (n-tier). See `docs/DECISIONS.md` for why.

```
src/tw_general/
  controllers/        Entry points, kept thin: bridge tick loop, viewer HTTP/websocket routes
  services/           All logic: report builder, prompt builder, order validator, decision requests, tick orchestration
  repositories/       File I/O: read state file, write orders file, write prompt/reply log
  clients/            Outside processes: the game window, the bridge process
  models/             Pydantic models: battle state, unit, order, plan
  prompts/            playbook.md and prompt templates
  main.py             Wires the layers together and starts the loop
game/napoleon/        Lua battle script + pack build notes (flat, not layered)
eval/                 Test battle list + results log
tests/unit/           pytest, one folder per layer (services/, repositories/, ...)
tests/integration/    Fake game + mocked Claude client, full tick
tests/fixtures/       Recorded state files from real battles
tests/lua/            busted specs for pure Lua functions
scripts/              deploy.ps1 (copy built .pack into the game's data folder)
docs/SPEC.md          What each piece must do
docs/DECISIONS.md     Architecture decisions, newest first
.github/workflows/    CI
.cursor/rules/        Cursor's workflow rules (issue → branch → checks → PR)
```

## Conventions

- Python: type hints, Pydantic models for state and orders, `ruff` for lint and format.
- Layers only import downward: controllers → services → repositories/clients → models. Models import nothing from the project. `import-linter` enforces this in CI.
- Services get their repositories and clients passed in (constructor arguments), so tests can hand them fakes. No DI framework.
- Lua: keep the in-game side tiny. Wrap every tick in `pcall` so a script error never kills the battle. Log every tick with `battle:print`. Set `luacheck` to the game's Lua version once Phase 0 confirms it.
- Never commit game files, `.pack` files, `.env`, or API keys.
- No code calls the paid Claude API (see Phase 3 decisions).
- One ticket per PR, small diffs. Branches: `feat/<issue>-short-name`, `fix/...`.

## Review workflow

1. You write the ticket as a GitHub issue: goal, files/area, acceptance criteria (the exact checks that must pass), and what's out of scope.
2. You start Cursor in a Terminal tab: `agent.exe --worktree issue-N --worktree-ref origin/main --always-approve "do issue #N ..."` (Nathan can still start one himself). Cursor follows `.cursor/rules/workflow.mdc`: branch, build, run checks, commit, push, open the PR with `Closes #N`.
3. When the PR is open, you review it. You run (in a temporary worktree, never by switching Nathan's main folder):
   ```
   gh pr view N
   gh pr diff N
   gh pr checks N
   gh pr checkout N && ruff check . && ruff format --check . && lint-imports && pytest && luacheck game/ && busted tests/lua
   ```
4. Post the review with `gh pr review N --comment -b "..."`. Start the comment with a verdict line: **Approve**, **Approve with nits**, or **Changes requested**, and include the check results. Use `--comment` rather than `--approve`, since everything runs under Nathan's GitHub account and GitHub won't let an account approve its own PR.
5. On **Changes requested**, start Cursor again in its worktree (`agent.exe --cwd <worktree> ...`) to fix it on the same branch, then review again. Also run the order's scenario in game (`test_run --scenario NAME`, 3 runs).
6. Nathan merges once CI is green and the verdict is Approve (in Phases 2 and 3, Claude Code merges with his OK, after the in-game test passes). Never merge on Changes requested.

Your own doc changes (this file, `docs/`, `.cursor/rules/`): edit them, then give Nathan the git commands to branch, commit, and push. Nathan has given standing permission for you to open the PR once he has pushed.

**PR descriptions and review comments are for Nathan**, who is new to modding and git. Use the same shape as Cursor's ("PR descriptions" in `.cursor/rules/workflow.mdc`): one or two plain-English sentences on what now works, 3–5 short bullets with no file names or code names, then one line of check results. Keep the technical detail in the issue, the docs, or the review's own sections. If a Cursor PR description is too dense, say so in the review.

**Review checklist:**

- Does it do what the issue asked, and only that?
- Does it match `docs/SPEC.md` and the current phase gate?
- Are there tests for new logic, and do they run without the game or a live session?
- Can a bad decision from the general, a missing file, or a slow general crash the game or stall the loop?
- Are orders validated before they reach Lua?
- Is the Lua side still minimal and wrapped in `pcall`?
- Any secrets, game files, or `.pack` files in the diff?
- Is every decision request and decision still logged?
- Is anything clever that should be simple?

## Testing strategy

The game can't run in CI, so we test everything around it and record real game output as fixtures.

| Layer | What it covers | Tool | In CI |
| --- | --- | --- | --- |
| Python unit | Order schema, state parser, report builder (flanks, distances), order validator, commander requests, display modes | pytest | Yes |
| Prompt snapshots | Prompt built from a fixture state matches the saved snapshot | pytest | Yes |
| Bridge integration | A fake game writes recorded state files, the bridge runs with a mocked Claude client, the orders file is checked | pytest + temp dirs | Yes |
| Lua | Lint, plus pure functions (serialization, order parsing) tested against a stubbed `battle` object | luacheck, busted | Yes |
| Live general | A live session commands a full battle via `commander` | `test_run` + a Claude session | No |
| In-game | Test battles on Nathan's PC, results logged in `eval/` | Manual checklist | No |

From Phase 1 on, save real state files from battles into `tests/fixtures/`. That's how we test against the real game without the game.

## CI/CD plan

- **`ci.yml`**, on every PR and push to `main`, `ubuntu-latest`:
  - Python job: install deps, `ruff check`, `ruff format --check`, `pytest` with coverage
  - Lua job: set up Lua + LuaRocks, `luacheck game/`, `busted tests/lua`
- **`release.yml`**, on tags `v*`: zip the Lua scripts and Python bridge and publish a GitHub Release. Build the `.pack` in CI if RPFM's command-line tool works headless; otherwise Nathan builds it locally and attaches it.
- **Local deploy**: `scripts/deploy.ps1` copies the built pack into Napoleon's `data` folder. Never in CI.
- **Branch protection on `main`**: require a PR and passing `ci.yml` checks. Don't require approvals, since it's a single GitHub account.

## First tickets

1. Python skeleton + CI: layered package, `pyproject.toml` (ruff, pytest, import-linter), `requirements.txt`, placeholder tests, `ci.yml` passing on the empty project. Do this first so every later PR is checked.
2. Phase 0 manual checklist for Nathan: install RPFM, open Napoleon's packs, find the historical battle scripts, get a hello-world line into lua.log, test `io.open`, test reloading with `system.ClearRequiredFiles()`. Do this before more scaffolding: if `io` is blocked, the plan changes.
3. Phase 0 spike: a minimal Lua script that prints unit count and positions on a repeating timer, plus a Python script that reads them and sends one move order back.
4. Lua CI job (luacheck + busted), pinned to the Lua version Phase 0 finds.
5. `docs/SPEC.md` for Phase 0 and Phase 1.

Done: `.cursor/rules/workflow.mdc`.
