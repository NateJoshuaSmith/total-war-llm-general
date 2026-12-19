# Metrics

One row per batch of runs. Decision time is how long the decider took, measured by the bridge.

| Date | Runs | Decider | Passed | Run time | Decision p50 / p95 | Invalid orders | API cost / battle | Win rate vs vanilla AI |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2026-12-17 | 4 smoke tests, test1 | scripted (no API) | 4 / 4 | 43–44 s (script loads ~31–33 s after launch) | 0 ms / 0 ms | 0 / 4 (0%) | $0.00 | n/a (no full battles yet) |
| 2026-12-17 | 6 scenario runs (move_and_back x3, infantry_advance x3) + 1 smoke | scenario / scripted | 6 / 7 (first infantry_advance hit the relaunch bug, fixed) | 44-71 s | 0 ms / 0 ms | 0% | $0.00 | n/a |

## Full battles

One row per `test_run --full-battle`, added by the run itself. Report chars is how long that decision's request was. Decision s is how long the general took.

| Date | Battle | Decider | Result | Winner | Minutes | Men ours (start -> end) | Men theirs (start -> end) | Decisions | Decision s p50 / max | Report chars p50 / max | Orders sent | Rejected | Silence fallbacks | Bridge errors | Wings |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2026-12-18 | test1 | scripted | PASS | none | 25.0 | 816 -> 816 | 588 -> 588 | - | - / - | - / - | 1 | 0 | - | 0 | - |
| 2026-12-18 | test1 | commander | FAIL (Napoleon.exe exited (crash or closed)) | - | 5.1 | 816 -> 745 | 588 -> 513 | 9 | 9.036 / 12.049 | - / - | 28 | 0 | 0 | 0 | - |
| 2026-12-18 | test1 | commander | PASS | none | 8.4 | 816 -> 513 | 588 -> 419 | 22 | 8.535 / 9.037 | - / - | 64 | 0 | 0 | 0 | - |
