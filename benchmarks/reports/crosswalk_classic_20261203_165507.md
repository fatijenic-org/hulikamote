# Crosswalk finder report (20261203_165507)

Finder: engine/crosswalk_finder.py, method **classic**. Found = overlap with the true shape >= 50%.
Synthetic set: 300 pictures from the TEST videos (every 4th video of A:\huli-kamote\evaluation-testing-videos; the model never trains on them), seed 1, made in 1323 s.

## Synthetic (known answers)

| | crosswalks | found | missed | false alarms | recall | precision | mean overlap |
|---|---|---|---|---|---|---|---|
| all | 252 | 31 | 221 | 68 | 12% | 31% | 76% |
| big / near | 159 | 22 | 137 | 35 | 14% | 39% | 77% |
| blurred | 79 | 8 | 71 | 17 | 10% | 32% | 75% |
| clear | 118 | 18 | 100 | 33 | 15% | 35% | 77% |
| day | 183 | 23 | 160 | 39 | 13% | 37% | 72% |
| dry | 205 | 25 | 180 | 54 | 12% | 32% | 76% |
| filmed look | 194 | 21 | 173 | 50 | 11% | 30% | 75% |
| flat white | 58 | 10 | 48 | 13 | 17% | 43% | 77% |
| fresh paint | 126 | 20 | 106 | 29 | 16% | 41% | 75% |
| low view | 158 | 28 | 130 | 39 | 18% | 42% | 77% |
| night | 69 | 8 | 61 | 24 | 12% | 25% | 86% |
| no crosswalk painted | 0 | 0 | 0 | 5 | - | 0% | - |
| rain | 47 | 6 | 41 | 9 | 13% | 40% | 74% |
| sharp | 173 | 23 | 150 | 46 | 13% | 33% | 76% |
| small / far | 93 | 9 | 84 | 28 | 10% | 24% | 74% |
| steep view | 94 | 3 | 91 | 24 | 3% | 11% | 64% |
| vehicles on it | 134 | 13 | 121 | 30 | 10% | 30% | 74% |
| worn paint | 126 | 11 | 115 | 34 | 9% | 24% | 78% |

Pictures with NO painted crosswalk that still got a false alarm: 5 of 48. (A background picture may hold a REAL crosswalk; it then counts as a false alarm here.)

## Real frames

Not scored yet (no --real folder). The synthetic score only shows the finder finds crosswalks painted like
the overlays. Mark 20-50 real crosswalk frames and run again with --real to back the claim.

## What this does NOT show

- A crosswalk found in one picture is not yet a zone: detect mode also needs it found again in 2 of 5 looks.
- The vehicles here are flat blocks, not real cars; real traffic can hide more of the paint.
