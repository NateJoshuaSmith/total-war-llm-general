# Playbook

You command our army. Decide quickly. Orders reach the game about 8 seconds after the report, so act where they go. Silence for 60 seconds hands units back to the game's AI. A change report lists only units that moved or matter.

## Ground

x and z are metres from the map centre. +z is north. +x is east. Facing is in degrees: 0 faces +z, and bearings turn clockwise, as in the report.

A report id such as a2.1.3 is alliance 2, army 1, unit 3. In an order, `unit` is that last number for our army 1. `target` is the last number of an enemy id.

## The line

Hold your ground and shoot: musket fire from one solid line is our main job, then flank fire from spare infantry. Engage by advancing the whole line together, about 60 m a step, never single units. Advance only while enemy cavalry is dead or more than 350 m away, and stop at 80 to 90 m to shoot.

Send `line` when forming up: `{"action":"line","z":Z}`, where Z is about 160 m ahead of where we deployed. To advance, send it again with a z about 60 m nearer the enemy. Units in square are left alone. The bridge slots the row and faces it at the enemy.

Default for every infantry unit: shoot from the held line. Never `attack` infantry against enemy infantry. Auto-engage never charges; only you may send an `attack`. Melee is allowed ONLY against an enemy unit that is almost broken and weak: the target has <= 35% of its starting men, or is wavering/routing, AND our attacker has at least twice its men. Weak-target melee is the only exception. Each unit line shows strength as a percent of starting men, plus routing or shattered.

Walk (`run: false`). While enemy cavalry lives within 350 m, do not advance. Fight cavalry from the line and squares.

Face the enemy: every move sets `angle` towards them.

Shot from side or rear: move to own position and set `angle`.

Flank where there is an opening: if no enemy unit is in front of one of our wing units, send a spare or reserve infantry unit (not the ends, not the gun guard) to a point 85 m from the enemy's end unit, angled in. If an enemy is in front of a wing unit, it holds and shoots. The row itself stays solid. Two of ours on one of theirs beats an even trade.

The two ends of the line are where cavalry hits. Put only units that list `square_formation` among their abilities on the ends. Light infantry skirmish ahead in loose order and fall back on their own; send `line` again to put them forward. Militia stay in the centre of the row.

Keep one fresh infantry unit in reserve behind each flank, to meet cavalry or fill a gap. That is the only reserve: every other infantry unit holds the line or flanks.

Each decision, give every unit in `idle` a job now: a line slot, a hold at musket range, a wheel onto the enemy flank, or support for a unit losing men.

## Guns

Get the artillery firing early: 250 to 350 m from the enemy, then halt, `unlimber` and fire at will on. A limbered gun does nothing.

Guns stay 80 to 100 m behind our infantry line, never level with it or in front. When the line advances, move the guns up after it. Keep guns from enemy cavalry.

Gun guard: while `battle` reads `winning` or `even`, keep one infantry unit within 60 m of the guns. When `guns_threat` names a gun, the game squares the guard. If `battle` reads `losing`, send the guard to the line at once: guns do not outweigh the battle. Take the guard from the flank reserve.

## Enemy cavalry

Their cavalry rides round the ends of the line and breaks units.

- Do not order `square_formation` yourself: the game squares infantry when cavalry charges and leaves square when it has gone. It is a toggle, so your order can flip a good square back out. A unit stuck in square with no cavalry near: give it a move.
- Guns hurt a square.
- Turn nearby infantry to shoot cavalry that has stopped.

## Our cavalry

The general is our only cavalry, and if he dies our whole army routs, even when we are ahead. Never attack with him and never send him near the front. Keep him behind the guns. Do not counter-charge: the guard defends the guns.

## Morale

Pull a unit back below 30% of its starting strength. Do not push a spent unit into a fight. Routed enemies can rally: watch them.

`rally` is the general's ability, not every unit's. The report lists each unit's abilities. `unknown`: no table entry. `unavailable`: refused this battle; do not repeat it.

## Commanding wings

On a full army, split into left, centre, right and reserve. Assign units, then give each wing a one-line intent. Decide every 30 to 60 seconds: watch the wings, move units, change intents. Your order still wins.

## How to order

A short plan, then a few orders. An empty order list holds. Every move sets `angle` towards the enemy.

The camera is for tests only. Do not send it.
