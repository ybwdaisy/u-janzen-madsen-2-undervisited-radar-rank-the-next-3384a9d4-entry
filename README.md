# Undervisited Radar

An offline Python 3 program that reads one snapshot of Roblox game
records and writes a ranked shortlist of at most 10 game ids: the games
under 25,000 total visits it expects to pass 100,000 visits within the
30 days after the snapshot, likeliest first. An empty list is a valid
answer and is what the program returns for a week whose signals are too
weak for anything to break out.

## How to run

Formal path (as graded): the program scans `/input` for the single
`*.in` file, takes the case id from its file name, and writes
`{"ranked": [...]}` to `/output/<id>.out`.

```sh
python3 main.py            # reads /input/<id>.in, writes /output/<id>.out
```

For local testing, input and output paths can be given explicitly:

```sh
python3 main.py path/to/case.in path/to/answer.out
```

The program uses only the Python standard library, needs no network,
is fully deterministic, and runs each public example in well under the
2-second per-case cap.

## How it works

For every eligible game (total visits under 25,000) the program
estimates the visits it will gain over the next 30 days as

```
gain ~= 30 * level * base(slope) * retention * week_factor
```

- **level** — median of the last 3 active (non-zero) days of
  `daily_visits`, a robust current daily rate.
- **base(slope)** — a fitted multiplier over the log-linear slope of
  the last 5 active days. Flat games keep roughly their level; steady
  growers compound to 2–3× their flat projection; for games with a long
  history a slope above ~0.35/day is a spike peaking at the snapshot
  and is heavily discounted, as is a game whose all-time peak dwarfs
  its median day and is already fading. Young games keep the high
  multiplier — their ramp is a launch, not a spike.
- **retention** — fitted curves over the favorites/visits ratio and
  the average session length, the snapshot's noisy proxies for staying
  power, combined as a geometric mean.
- **week_factor** — weeks differ platform-wide (viral weeks grow
  faster everywhere; weeks where nothing breaks out are slower and
  weaker). The factor is interpolated from the snapshot's own drift:
  second-half vs first-half daily visits over all games and over the
  eligible games only.

A game is listed when its predicted gain reaches 0.7 of the gap it
still needs (100,000 − visits); in a very weak week the bar rises to
1.15, so a signal-free week produces an empty list. Picks are ordered
by predicted gain / gap and capped at 10.

The input format tolerates the shorter public example (7 daily counts,
no `creator` field) as well as the full 14-day records.
