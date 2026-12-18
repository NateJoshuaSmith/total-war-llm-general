# Phase 4 gate

The gate is: the commander beats the vanilla AI more often than it loses.

Each full battle (`test_run --full-battle`) adds a row to `eval/metrics.md`. Count only `vanilla` and `commander`. A win is Winner `ours`, a loss is `theirs`, and a draw is `none` (the time limit). A crash, or any other winner cell, is not counted. Draws are not wins and not losses.

`python -m tw_general.controllers.gate_report` reads that table and prints wins-losses-draws for each gate battle in `eval/battles/`. A file whose name starts with `probe_` is left out.

- **vanilla** never writes an order, so our side stays with the game's AI.
- **commander** is a live session.
- Napoleon has no AI planner. `"opponent": "ai"` only turns on position logging. Who the game's AI plays, each side's aggression, and who wins on the clock (`timeout_winner`, default 1) are the battle XML. test1–test4 still use today's defaults: the French are the player, our side is the AI and holds, and our side wins when time runs out. `probe_ai_both`, `probe_ai_french`, and `probe_ai_attacks` are the files to try before any of these battles change. `probe_ai_attacks` gives the clock to the French and sets Austrian aggression to 1, so a vanilla run shows whether the AI attacks when waiting would lose. Probe files are not in the win/loss count.

Battles, all on the flat map:

- **test1** — the small battle we already had (6 French, 7 Austrian). The unit list is unchanged.
- **test2** — the same size, with three French dragoon regiments.
- **test3** — the same size. The French have three guns and we have none, so standing and shooting cannot win it.
- **test4** — 20 units a side, Napoleon's largest army. Line, light foot, cavalry and guns. French light foot is revolutionary infantry, which is the lighter foot in the unit list we have already used. There is no Austrian cavalry regiment in that list, so the Austrian horse is the general's escort.

Run a battle once with `--decider vanilla --full-battle` and once with `--decider commander --full-battle`. The gate passes when, across these battles, commander wins are more than commander losses.

The full-battle row also records, for each decision, how long the request report was (characters) and how long the general took. A 40-unit battle is where those two numbers should grow.
