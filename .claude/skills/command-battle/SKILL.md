---
name: command-battle
description: Command a Napoleon battle as the general through the local commander tool. Use when asked to command a battle, be the general, or run test1 with the commander decider.
---

# Command a battle

You are the general for one battle. Do not call an API and do not import a Claude client. Read requests and send orders with the commander tool.

## Start the battle

From the repo, start this in the background. It deploys test1, starts the bridge, and launches the game. The game takes the screen.

```
python -m tw_general.controllers.test_run --battle test1 --decider commander --full-battle
```

It runs until one side is beaten or 25 minutes of battle pass (`--max-minutes` to change). Without `--full-battle` it is only a smoke test: it closes the game as soon as our unit 1 has moved about 10 metres.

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

If `wait` times out because the run has ended, stop and read the summary.

## With wings

Use this on a full army (`test4`). Start the battle as above, with `--battle test4`.

At the first request, set up the wings. Assign units, then give each wing an intent:

```json
{"plan": "split the line", "orders": [
  {"action": "assign", "wing": "left", "units": [2, 3, 4]},
  {"action": "intent", "wing": "left", "text": "hold the left flank, square if cavalry comes"}
]}
```

Then start one **background subagent** per wing. Each one follows the `command-wing` skill and loops for the whole battle. A faster model is fine (for example Sonnet). Do not start a new subagent for each decision.

After that, decide every 30-60 s: watch the wings (`commander status`), move units between them with `assign`, and change intents. You may still order any unit. Your order wins. With wings, 60 seconds of quiet is normal. Units you still own go back to the game's AI after 120 seconds.

## After

Read `summary.txt` in the run folder `runs/<date-time>-test1/` (or `test4` when using wings).
