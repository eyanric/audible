# Job 20973 measurements (throwaway scripts were in /tmp, not committed)

Room: ADP order, next player = min(int(expovariate(1/3)), left-1), seeded; my seat 4 takes The call.

| unchanged code (20 seeds per board) | picks | missing from best_available |
|---|---|---|
| sleeper_boyfun | 4,000 | 145 (6-9 per draft: Jordyn Tyson, T.J. Watt, Micah Parsons, Nik Bonitto, Jordyn Brooks, Rueben Bain, Jayden Higgins, Dillon Thieneman, David Bailey) |
| espn_davis_drive | 2,560 | 5 (Jordyn Tyson, seeds 1, 3, 4, 7, 13) |

Fixed code, the same 40 drafts: 6,560 picks, 0 missing.

Longest list over whole drafts (pick 1): Sleeper 305, ESPN Davis Drive 221, espn_green_hope 238.
305 x 1.25 = 381.25 -> MAX_ROWS 400.

render() with one player removed/returned, median of 20, forced layout, League A pinned board, pick 1:
MAX_ROWS 140 10.6 and 10.9 ms (140 of 305 rows drawn); MAX_ROWS 400 29.9 and 31.8 ms (305 of 305).

GET /api/state over a whole draft (seed 1, seat 4), before -> after:
* Sleeper: bytes median 146,866 -> 159,982 (+8.9%), largest 153,632 -> 179,382 (+16.8%);
  build_state median 108.5 -> 72.3 ms, worst 188.9/196.8 -> 143.6/140.3 ms.
* ESPN: bytes median 110,996 -> 117,918 (+6.2%), largest 116,415 -> 131,112 (+12.6%);
  build_state median 46.4 -> 34.9 ms, worst 84.8/83.1 -> 69.7/68.1 ms.
