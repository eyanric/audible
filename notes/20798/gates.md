# 20798 gates

G1 (before the fix, untouched code): F1a, F1b, F2a, F2b, F3 FAIL (also f1c and f2c); f2d (week-17 card
expired on the first week-18 pass) passes there, because the old claim_week returned 18 and fell
through to `_expire_stale`; it guards the fix (injection 5).
G1 (after): tests/autopilot/test_autopilot_season_end.py 10 passed.
G2: week 17 with no STOP still writes the lineup (test_f2a_week_17_still_writes_the_lineup) and files both
claims (existing tests, unchanged); tests/autopilot 336 passed.
G3: a probe (not committed) ran a STOP-from-the-start lineup pass over two leagues and a STOP-from-the-start
filing + pass of the service, dumping console, relay, notified.json, log and card text: byte-identical
before and after the change.
G4 (each reverted afterwards):
1 no re-read in run.py          -> test_f1a fails
2 no re-read in the claim loop  -> test_f1b, test_f1c fail
3 no week guard in claim_week   -> test_f2b fails
4 no week guard in _run_league  -> test_f2a_lineup_writes_nothing_in_week_18 fails
5 no _expire_stale when over    -> test_f2d fails
6 card-wide process time        -> test_f3 (later-dated claim) fails
