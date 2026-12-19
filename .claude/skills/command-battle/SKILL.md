---
name: command-battle
description: Command a Napoleon battle as the general through the local commander tool. Use when asked to command a battle, be the general, or run test1 with the commander decider.
---

# Command a battle

You start the general. You do not decide each tick yourself. Do not call an API and do not import a Claude client. `commander auto` makes one short Claude call per decision.

Nathan must install the Claude Code CLI once and log in with his Claude plan. In PowerShell:

```
irm https://claude.ai/install.ps1 | iex
```

Then open a new terminal, run `claude`, and finish the browser login. If `claude` is not on PATH, set `TWLLM_CLAUDE_CMD` to the full path of the CLI. If that variable is unset, auto also looks for `%USERPROFILE%\.local\bin\claude.exe`.

## Start the battle

From the repo, start this in the background. It deploys test1, starts the bridge, and launches the game. The game takes the screen.

```
python -m tw_general.controllers.test_run --battle test1 --decider commander --full-battle
```

It runs until one side is beaten or 25 minutes of battle pass (`--max-minutes` to change). Without `--full-battle` it is only a smoke test: it closes the game as soon as our unit 1 has moved about 10 metres.

The tool uses `runs/commander/`.

## Run the general

Start this in the background and leave it running:

```
python -m tw_general.controllers.commander auto
```

It waits for each request, asks Claude once, and sends the JSON decision. A bad reply sends nothing; the bridge already handles a quiet commander. It stops when the battle is over, or after 3 waits with no new request if the run has ended.

`--every 20` is the default gap between decisions. `--model haiku` is the default model. Pass `--model sonnet` to use Sonnet.

The camera is a test tool. Auto will not be asked to send a camera order.

## With wings

Use this on a full army (`test4`). Start the battle as above, with `--battle test4`.

Start the general with `commander auto` as above. After wings exist, start one `commander auto --wing NAME` per wing (`left`, `centre`, `right`, or `reserve`). Each wing loop uses that wing's folder and the wing playbook.

```
python -m tw_general.controllers.commander auto --wing left
```

The general still assigns units and sets intents. A wing never sends `assign` or `intent`.

## After

Read `summary.txt` in the run folder `runs/<date-time>-test1/` (or `test4` when using wings). Also read `runs/commander/auto.jsonl` for the model, seconds, and tokens of each decision.

## Hand commanding

`wait` and `send` still work if you need to decide yourself. Read `playbook` and `menu` once, then loop `wait` and `send` until `wait` exits 3. Prefer `auto` unless Nathan asks you to command by hand.

```
python -m tw_general.controllers.commander send --file decision.json
```

`decision.json` looks like:

```json
{"plan": "hold the line", "orders": [{"action": "move", "unit": 1, "x": 60, "z": 0}]}
```

`plan` is one line, at most 120 characters. `orders` may be empty, which means hold. `run` defaults to true, so the example move runs. Set `"run": false` to walk, which keeps a line together.
