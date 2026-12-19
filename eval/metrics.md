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
| 2026-12-18 | test4 | commander | FAIL (Napoleon.exe exited (crash or closed)) | - | 2.5 | 2440 -> 2423 | 2256 -> 2251 | 6 | 9.042 / 21.094 | 2325 / 2330 | 7 | 0 | 0 | 0 | 0 |
| 2026-12-18 | test4 | commander | PASS | ours | 13.1 | 2440 -> 1195 | 2256 -> 502 | 25 | 9.043 / 24.107 | 2346 / 2547 | 87 | 0 | 0 | 0 | 0 |
| 2026-12-18 | test4 | commander | PASS | ours | 17.1 | 2440 -> 1160 | 2256 -> 546 | 36 | 9.045 / 18.115 | 2308 / 2590 | 139 | 0 | 0 | 0 | 0 |
| 2026-12-18 | test4 | commander | FAIL (Napoleon.exe exited (crash or closed)) | - | 2.2 | 2440 -> 2440 | 2256 -> 2256 | 3 | 12.091 / 63.039 | 2328 / 2332 | 20 | 0 | 0 | 0 | 3; centre 1 p50 6.051; left 3 p50 6.057; right 4 p50 6.049 |
| 2026-12-18 | test4 | commander | FAIL (Napoleon.exe exited (crash or closed)) | - | 1.0 | 2440 -> 2440 | 2256 -> 2256 | 2 | 6.06 / 8.572 | 2330 / 2331 | 20 | 0 | 0 | 0 | 3; left 2 p50 6.051; centre 1 p50 6.062; right 2 p50 6.071 |
| 2026-12-18 | test4 | commander | PASS | ours | 18.6 | 2440 -> 1486 | 2256 -> 167 | 35 | 9.076 / 24.176 | 2301 / 2445 | 212 | 0 | 0 | 0 | 3; left 45 p50 12.094; centre 1 p50 6.071; right 48 p50 6.052 |
| 2026-12-19 | test2 | commander | PASS | none | 20.0 | 816 -> 378 | 548 -> 85 | 60 | 6.03 / 12.067 | 985 / 1238 | 100 | 0 | 0 | 0 | 0 |
| 2026-12-19 | test3 | commander | PASS | none | 20.0 | 944 -> 515 | 476 -> 107 | 60 | 6.028 / 12.048 | 1006 / 1094 | 69 | 0 | 0 | 0 | 0 |
| 2026-12-19 | test4 | commander | PASS | none | 20.0 | 2440 -> 1183 | 2256 -> 581 | 60 | 9.041 / 12.058 | 2545 / 2917 | 113 | 0 | 0 | 0 | 0 |
| 2026-12-19 | ai_attacks | commander | PASS | none | 20.0 | 816 -> 816 | 588 -> 588 | 60 | 6.027 / 12.049 | 939 / 950 | 65 | 0 | 0 | 0 | 0 |
