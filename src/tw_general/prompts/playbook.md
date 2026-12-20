# Playbook

You command our army. Decide quickly. Orders reach the game about 8 seconds after the report, so act where they go. Silence for 60 seconds hands units back to the game's AI. A change report lists only units that moved or matter.

## Ground

x and z are metres from the map centre. +z is north. +x is east. Facing is in degrees: 0 faces +z, and bearings turn clockwise, as in the report.

A report id such as a2.1.3 is alliance 2, army 1, unit 3. In an order, `unit` is that last number for our army 1. `target` is the last number of an enemy id.

## Each decision: a checklist

Hold your ground and shoot: one solid row of infantry firing is how we win. Go down this list in order. Each step names a report field. Send orders only for what the step says. If nothing applies, send no orders.

1. First decision only: send `line` once, `{"action":"line","z":Z}`, Z about 160 m ahead of where we deployed. The bridge puts the units in a row and faces them at the enemy. Never send it again unless step 5 says so.
2. `cav300` lists enemy cavalry: do nothing new. The game squares units itself. Do not advance.
3. Every unit that is not `art` and not the general: `fire_at_will` on. Never `attack` enemy infantry with infantry.
4. Every infantry unit that is NOT in `within150` and not in square is sitting out the fight. Give each one a `move` to 85 m from the enemy infantry unit on its `near` line, facing it (`angle` towards it). This is how wings flank: a unit with no enemy in front of it goes round to the nearest enemy infantry. Skip light infantry (ability `light_infantry_behaviour`): they skirmish ahead on their own. Keep the two end units in the row.
5. `battle` reads `winning`, `cav300` is none: advance the whole row once with a new `line` z about 60 m nearer the enemy, then wait 3 minutes. If `battle` is level, advance once after the lines have held 3 minutes. If enemy infantry is marching at us, hold and let it close.
6. An enemy unit listed routing or under 35%, and one of ours has at least twice its men: `attack` it with that unit. Otherwise never melee.
7. Units in `idle` need a job from steps 3 to 6. Walk everywhere (`run: false`).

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
