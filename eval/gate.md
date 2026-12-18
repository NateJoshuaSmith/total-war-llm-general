# Phase 4 gate

The gate is Claude's win/loss record against the attacking AI, on test2, test3, test4, and ai_attacks. It passes when commander wins are more than commander losses across those battles.

Each full battle (`test_run --full-battle`) adds a row to `eval/metrics.md`. Count `vanilla` and `commander`. A win is Winner `ours`, a loss is `theirs`, and a draw is `none` (the time limit). A crash, or any other winner cell, is not counted. Draws are not wins and not losses.

`python -m tw_general.controllers.gate_report` reads that table and prints wins-losses-draws for test2, test3, test4, and ai_attacks. A battle that already has a row, such as test1, is printed after those. `--decider vanilla` writes no orders, so you can watch the game's AI. The gate uses the commander column.

Napoleon has no AI planner. Alliance 0 (the French) is always the player. The battle file sets two things that change the AI:

- `timeout_winner` is who wins when time runs out. The default is 1 (the Austrians). The AI holds when the clock is on its side. `ai_attacks` sets it to 0. Confirmed in game (vanilla, 8 minutes): the Austrian AI marched from z=-360 to the French line (z=320-350) and the fight was starting when time ran out (French 588 to 584).
- `aggression` is the hint on each side. The default is 1 on the French and 0 on the Austrians. Aggression 1 on the Austrians, with the clock still theirs, left them holding: they closed to about z=-360 and stayed there (`probe_ai_both`, 6 minutes).

`<non_playable />` stays on alliance 1, as in the file that already works. Putting it on the French left the Austrians as the side that moved (`probe_ai_french`, 6 minutes).

Battles, all on the flat map:

- **test1** — the small battle we already had (6 French, 7 Austrian). Left as on main. Every scenario uses it. An attacking AI would break those scenarios, so test1 is not a gate battle.
- **test2** — the same size, with three French dragoon regiments. The units stay as they are. The next ticket swaps the sides, so Claude commands the French against the Austrian AI.
- **test3** — the same size. The French have three guns and the Austrians have none, so standing and shooting cannot win it. The units stay as they are. The next ticket swaps the sides.
- **test4** — 20 units a side, Napoleon's largest army. Line, light foot, cavalry and guns. The units stay as they are. The next ticket swaps the sides. French light foot is revolutionary infantry, which is the lighter foot in the unit list we have already used. There is no Austrian cavalry regiment in that list, so the Austrian horse is the general's escort.
- **ai_attacks** — test1's units, the clock given to the French, Austrian aggression 1. The reference battle for "the AI attacks". In vanilla the Austrian AI advances on an idle French side.

The full-battle row also records, for each decision, how long the request report was (characters) and how long the general took. A 40-unit battle is where those two numbers should grow.
