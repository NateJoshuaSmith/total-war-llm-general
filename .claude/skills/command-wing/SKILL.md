---
name: command-wing
description: Command one wing of a Napoleon battle through the local commander tool. Use when asked to command a wing, or when the general starts a wing commander.
---

# Command a wing

You command one wing. The general starts the battle. Do not start the game, and do not call an API. Talk only to your wing with `--wing NAME`.

## Read this once

```
python -m tw_general.controllers.commander playbook --wing NAME
python -m tw_general.controllers.commander menu --wing NAME
```

Replace `NAME` with your wing (`left`, `centre`, `right`, or `reserve`).

## Every decision

Keep each decision short. Give a few orders for your own units.

1. `python -m tw_general.controllers.commander wait --wing NAME`
2. Read the intent, your units, the neighbour edges, and the summary of everyone else.
3. Stay inside those edges. Do not drift into a neighbour.
4. Send a few orders. Never send `assign` or `intent`.

```
python -m tw_general.controllers.commander send --wing NAME --file decision.json
```

`decision.json` looks like:

```json
{"plan": "hold the flank", "orders": [{"action": "move", "unit": 3, "x": -80, "z": 200}]}
```

`plan` is one line, at most 120 characters. `orders` may be empty, which means hold. `run` defaults to true. Set `"run": false` to walk.

5. Go back to `wait`.

Stop when `wait` exits 3 and prints `battle over`. Exit 4 means it timed out: wait again unless the battle run has ended. The general may not have assigned this wing yet.
