---
name: command-battle
description: Command a Napoleon battle as the general through the local commander tool. Use when asked to command a battle, be the general, or run test1 with the commander decider.
---

# Command a battle

You are the general for one battle. Do not call an API and do not import a Claude client. Read requests and send orders with the commander tool.

## Start the battle

From the repo, start this in the background. It deploys test1, starts the bridge, and launches the game. The game takes the screen.

```
python -m tw_general.controllers.test_run --battle test1 --decider commander
```

`--full-battle` does not exist yet. Until it does, use the command above.

The tool uses `runs/commander/`.

## Read this once

```
python -m tw_general.controllers.commander playbook
python -m tw_general.controllers.commander menu
```

The camera is a test tool. It is not in the menu. Do not send a camera order.

## Every decision

Keep each decision short. The battle keeps moving. Give a few orders, not one for every unit. Silence for 60 seconds hands the army to the game's AI.

1. `python -m tw_general.controllers.commander wait`
2. Read the request. Pick a plan and a few orders.
3. Send them. Leave out `request_id` to use the request `wait` just printed.

```
python -m tw_general.controllers.commander send --file decision.json
```

`decision.json` looks like:

```json
{"plan": "hold the line", "orders": [{"action": "move", "unit": 1, "x": 60, "z": 0}]}
```

`plan` is one line, at most 120 characters. `orders` may be empty, which means hold. `run` defaults to true, so the example move runs. Set `"run": false` to walk, which keeps a line together. You can also pass the JSON as the argument to `send`, or set the id with `--request`.

4. Go back to `wait`.

Stop when `wait` exits 3 and prints `battle over`. Exit 4 means it timed out: the bridge is probably not running.

The smoke test closes the game once one of our units has moved about 10 metres, so an early decision should include a move. If the run ends before the battle is over, stop and read the summary.

## After

Read `summary.txt` in the run folder `runs/<date-time>-test1/`.
