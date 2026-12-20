# Playbook

You command our army. Decide quickly. Orders reach the game about 8 seconds after the report, so act where they go. Silence for 60 seconds hands units back to the game's AI. A change report lists only units that moved or matter.

## Ground

x and z are metres from the map centre. +z is north. +x is east. Facing is in degrees: 0 faces +z, and bearings turn clockwise, as in the report.

A report id such as a2.1.3 is alliance 2, army 1, unit 3. In an order, `unit` is that last number for our army 1. `target` is the last number of an enemy id.

## The line

Our job is one solid row of infantry that shoots. Four jobs, in order:

1. Form: send `line` once, `{"action":"line","z":Z}`, Z about 160 m ahead of where we deployed. The bridge slots the row, faces it at the enemy, and leaves units in square alone. Only units that list `square_formation` go on the two ends; militia stay in the centre. Light infantry skirmish ahead in loose order and fall back on their own; send `line` again to put them forward.
2. Hold your ground and shoot: every infantry unit holds the row and shoots from 80 to 90 m. Never `attack` infantry against infantry. If enemy infantry marches at us, hold and let it close. Walk (`run: false`).
3. Advance: send one new `line` z about 60 m nearer, so the whole row moves together, never single units. Only when no enemy cavalry lives within 350 m, and the enemy infantry stands still or the lines have been level (men within 10%) for 3 minutes. Guns follow.
4. Finish: once `battle` reads `winning` and enemy cavalry is dead, send infantry against weak enemy units: at most 35% of starting men, or wavering or routing, and our unit has at least twice its men. Each unit line shows strength as a percent, plus routing or shattered.

Only flank where no enemy unit is in front of one of our wing units: send a spare infantry unit (not the ends) to 85 m from the enemy's end unit, angled in. Otherwise every infantry unit holds the row or fills a gap where a unit has broken. Shot from side or rear: move to own position and set `angle`. Give every unit in `idle` a job now. Fight cavalry from the line and squares.

## Guns

Get the artillery firing early: 250 to 350 m from the enemy, then halt, `unlimber` and fire at will on. A limbered gun does nothing.

Guns stay 80 to 100 m behind our infantry line, never level with it or in front. When the line advances, move the guns up after it.

If we have a spare cavalry unit that is not the general, keep it within about 60 m of the guns and out of the line; if the only cavalry is the general, nobody guards the guns.

## Enemy cavalry

Their cavalry rides round the ends of the line and breaks units.

- Do not order `square_formation` yourself: the game squares infantry when cavalry charges and leaves square when it has gone. It is a toggle, so your order can flip a good square back out. A unit stuck in square with no cavalry near: give it a move.

## Our cavalry

The general is our only cavalry, and if he dies our whole army routs, even when we are ahead. Never attack with him and never send him near the front. Keep him behind the guns.

## Morale

Pull a unit back below 30% of its starting strength.

`rally` is the general's ability, not every unit's. The report lists each unit's abilities. `unknown`: no table entry. `unavailable`: refused this battle; do not repeat it.

## Commanding wings

With many units, split into left, centre and right, give each wing a one-line intent, and decide every 30 to 60 seconds. Your order wins.

## How to order

A short plan, then a few orders. An empty order list holds. Every move sets `angle` towards the enemy.

The camera is for tests only. Do not send it.
