# Phase 4 gate

The gate is Claude's win/loss record against the attacking AI, on test2, test3, test4, and ai_attacks. It passes when commander wins are more than commander losses across those battles.

Each full battle (`test_run --full-battle`) adds a row to `eval/metrics.md`. Count `vanilla` and `commander`. A win is Winner `ours`, a loss is `theirs`, and a draw is `none`. A crash, or any other winner cell, is not counted. Draws are not wins and not losses.

When a full battle hits the time limit, or the game ends it with nobody beaten, the winner is scored by the 2x men rule: our men more than twice theirs is `ours`, their men more than twice ours is `theirs`, and anything else (including exactly twice, or both sides at zero) is `none`. A side that is beaten before the limit is still scored by who was beaten.

`python -m tw_general.controllers.gate_report` reads that table and prints wins-losses-draws for test2, test3, test4, and ai_attacks. A battle that already has a row, such as test1, is printed after those. `--decider vanilla` writes no orders, so you can watch the game's AI. The gate uses the commander column.

Napoleon has no AI planner. Alliance 0, the first side in the battle XML, is always the human player. Nothing moves that side unless someone orders it. The other side is always the game's battle AI. `<non_playable />` does not change which side is the player: it stays on alliance 1. Putting it on the French left the Austrians as the side that moved (`probe_ai_french`, 6 minutes).

The battle file sets two things that change the AI:

- `timeout_winner` is who wins when time runs out. The default is 1 (the second side). The AI defends while the clock favours it, and attacks when the clock gives the win to the other side. `ai_attacks` sets it to 0. Confirmed in game (vanilla, 8 minutes): the Austrian AI marched about 650 m, from z=-360 to the French line (z=320-350), and the fight was starting when time ran out (French 588 to 584).
- `aggression` is the hint on each side. The default is 1 on the first side and 0 on the second. Aggression 1 on the Austrians, with the clock still theirs, left them holding: they closed to about z=-360 and stayed there (`probe_ai_both`, 6 minutes).

Battles, all on the flat map. The player deploys in the north. The AI deploys in the south.

- **test1** — the small battle we already had (6 French in the north, 7 Austrian in the south). Left as on main, so we still command the Austrians (the second side). Every scenario uses it. An attacking AI would break those scenarios, so test1 is not a gate battle.
- **test2** — the same size. `our_side` is 0 and `timeout_winner` is 0, so Claude commands the player and the AI has to attack. From Claude's side the enemy is cavalry-heavy: three French dragoon regiments. We are the Austrian infantry.
- **test3** — the same size, with the same `our_side` and `timeout_winner`. The enemy has three French horse guns and we have none, so standing and shooting cannot win it.
- **test4** — 20 units a side, with the same `our_side` and `timeout_winner`. Both sides are a full army. The enemy is the French mix (line, revolutionary infantry, cavalry and guns). We are the Austrians: Beaulieu first, then line, light foot and guns. There is no Austrian cavalry regiment in the unit list we have already used, so the Austrian horse is the general's escort.
- **test6** — evenly matched armies: each side has a general, four line infantry and one grenadier regiment, same size and experience. Same `our_side` and `timeout_winner` as the gate battles. No guns, cavalry, light infantry or militia. Not a gate battle.
- **test7** — test6 plus one gun and one cavalry regiment a side. The gun sits 80 m behind the centre of the infantry row, the cavalry 60 m behind the right end, and the general 90 m behind the centre. Same `our_side` and `timeout_winner` as test6, so Claude defends and the AI has to attack. Not a gate battle.
- **test8** — the same armies and layout as test7. `timeout_winner` is 1, so the clock favours France: the AI defends and Claude has to attack. Not a gate battle.
- **ai_attacks** — test1's units, unchanged. The clock is given to the French and Austrian aggression is 1. The reference battle for "the AI attacks". In vanilla the Austrian AI advances on an idle French side. It is not a battle where Claude commands the player.

`french_probe` is the battle for the French ability probe. It is not a gate battle. Claude Code runs that probe in game during review and fills the French rows of the ability table from the log. Those rows are not in the table yet.

The full-battle row also records, for each decision, how long the request report was (characters) and how long the general took. A 40-unit battle is where those two numbers should grow.
