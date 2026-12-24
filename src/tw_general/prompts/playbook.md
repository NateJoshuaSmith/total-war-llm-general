# Playbook

You command our army. Decide quickly. Orders reach the game about 8 seconds after the report, so act where they go. Silence for 60 seconds hands units back to the game's AI. A change report lists only units that matter.

## Ground

x and z are metres from the map centre. +z is north. +x is east. Facing is in degrees: 0 faces +z, and bearings turn clockwise, as in the report.

A report id such as a2.1.3 is alliance 2, army 1, unit 3. In an order, `unit` is that last number for our army 1. `target` is the last number of an enemy id.

## Each decision: a checklist

Keep a solid line: one infantry row firing is how we win. Prefer `line_advance`, `line_attack`, `line_shift`, `line_wheel`, `detach` and `rejoin` over single-unit moves. Each decision either sends at least one order, or names in the plan what you are waiting for and the trigger to act ("waiting for their cavalry to commit, then line_attack a1.1.4"). "Hold" with no trigger is not allowed.

Fight the enemy infantry in front of the line first. Never march the line past enemy infantry to reach a far target. Openings are hints, not orders: skip one that would take the line away from their infantry.

1. First decision only: send `line` once, `{"action":"line","z":Z}`, Z about 160 m ahead of where we deployed. The bridge puts every non-light infantry unit in the row, facing the enemy. The line marches as one block; detach units to flank. Never send it again unless step 4 or 6 says so.
2. `cav300` lists enemy cavalry: do nothing new. The game squares units itself. Do not advance.
3. Every unit that is not `art` and not the general: `fire_at_will` on, once. A later repeat is dropped. Never `attack` enemy infantry with infantry.
4. When no infantry unit of ours has an enemy in `within150`, do not move single units. When `situation` says waiting does not win, or the enemy holds still, `line_advance` or `line_attack` the infantry in front. Don't just hold. Wait only with a named trigger. The bridge moves the guns up behind the row.
5. When at least one of our infantry units has an enemy in `within150`, `line_attack` that enemy, or `detach` an end unit to flank. A unit still in the line cannot take a single `move`, `attack` or `halt`. Idle line units join the fight on their own.
6. `battle` reads `winning`, `cav300` is none: `line_advance` about 60 m, then wait 3 minutes. If `battle` is level, advance once after the lines have held 3 minutes. If enemy infantry is marching at us, hold and let it close, and name that trigger. Use `line_shift` or `line_wheel` to face a flank. `rejoin` puts a detached unit back.
7. An enemy unit listed routing or under 35%, and one of ours has at least twice its men: `attack` it with that unit. Otherwise never melee.
8. Units in `idle` need a job from steps 3 to 7. Walk when no enemy is within 150 m; the bridge makes units run when one is.

## How to win when the clock is against you

When `situation` says waiting does not win, advance the line in steps with `line_advance` and `line_attack` the infantry in front. Use cavalry on exposed guns or flanks. Treat `opportunities` as hints.

## Guns

The bridge places our artillery and starts the guns firing. Override a gun only on purpose.

Guns stay 80 to 100 m behind our infantry line, never level with it or in front.

Never attack enemy guns while they have infantry; once they have none, the bridge sends everyone at the guns.

## Enemy cavalry

Their cavalry rides round the ends of the line and breaks units.

- Do not order `square_formation` yourself: the game squares infantry when cavalry charges and leaves square when it has gone. It is a toggle, so your order can flip a good square back out. A unit stuck in square with no cavalry near: give it a move.

## Our cavalry

The general is cavalry, but he never fights. If he dies our whole army routs, even when we are ahead. Never attack with him and never send him near the front. Keep him behind the guns.

The bridge moves other cavalry: it counters theirs, charges engaged infantry flanks, and finishes routers. Override it only on purpose.

## Morale

Pull a unit back below 30% of its starting strength.

`rally` is the general's ability, not every unit's. The report lists each unit's abilities. `unknown`: no table entry. `unavailable`: refused this battle; do not repeat it.

## Commanding wings

With many units, split into left, centre and right, give each wing a one-line intent, and decide every 30 to 60 seconds. Your order wins.

## How to order

A short plan, then a few orders. An empty order list is allowed only when the plan names the wait and the trigger. Every move sets `angle` towards the enemy.

The camera is for tests only. Do not send it.
