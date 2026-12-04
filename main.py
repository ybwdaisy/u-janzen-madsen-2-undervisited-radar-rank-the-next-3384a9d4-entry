#!/usr/bin/env python3
"""Undervisited Radar: rank the next Roblox breakout.

Reads one snapshot of game records and writes a ranked shortlist of at
most 10 game ids: the games under 25,000 total visits most likely to
pass 100,000 visits within the 30 days after the snapshot.

Input / output (formal path): the program scans /input for the single
*.in file, takes the case id from its file name, and writes the answer
to /output/<id>.out.  For local testing, argv[1] / argv[2] may give the
input and output paths instead.

Method
------
For every eligible game (visits < 25,000) we estimate the visits it will
gain over the next 30 days as

    gain ~= 30 * level * base(slope) * retention * week_factor

* level     -- median of the last 3 active (non-zero) days of
               daily_visits; a robust current daily rate that a single
               spike day cannot dominate.
* slope     -- log-linear slope of the last 5 active days.  The base
               multiplier is a fitted curve over that slope: flat games
               keep roughly their level (multiplier near 0.9), steady
               growers at 0.12-0.30/day compound to 2-3x their flat
               projection, and for games with a long history a slope
               above ~0.35/day is a spike peaking at the snapshot, so
               the multiplier collapses.  Young games (fewer than 8
               active days) keep the high multiplier because their ramp
               is a launch, not a spike.  A separate spike guard cuts
               games whose all-time peak dwarfs their median day and
               whose last day has already fallen well below that peak.
* retention -- the geometric mean of two fitted curves, one over the
               favorites/visits ratio and one over the average session
               length; both proxy a game's staying power, which scales
               how long its growth lasts.
* week_factor -- weeks differ platform-wide: in a viral week growth is
               faster everywhere, in a week where nothing breaks out it
               is slower and weaker.  The factor is interpolated from
               two drift statistics of the snapshot itself (second-half
               vs first-half daily visits, over all games and over the
               eligible games only), taking the larger of the two.

A game is picked when its predicted gain reaches 0.7 of the gap it
still needs (100,000 - visits); in a very weak week (week_factor below
0.62) the bar rises to 1.15, so a signal-free week yields an empty
list.  Picks are ordered by predicted gain / gap, ties broken by id,
capped at 10.  The program is fully deterministic and offline.
"""

import json
import math
import os
import statistics
import sys

# Fitted piecewise-linear curves (x, y), from the public practice
# snapshots.  See the module docstring for what each one means.
BASE_OLD = [(-0.05, 0.50), (0.0, 0.90), (0.03, 1.00), (0.07, 1.35),
            (0.12, 1.95), (0.20, 2.60), (0.30, 3.15), (0.35, 0.60),
            (0.60, 0.40)]
BASE_YOUNG = [(-0.05, 0.50), (0.0, 0.90), (0.03, 1.00), (0.07, 1.40),
              (0.12, 2.00), (0.20, 2.60), (0.35, 2.80), (0.60, 2.20)]
FAV_CURVE = [(0.0, 0.72), (0.03, 0.78), (0.05, 0.95), (0.07, 1.20),
             (0.09, 1.40), (0.13, 1.45)]
SESSION_CURVE = [(0.0, 0.78), (6.0, 0.82), (10.0, 0.95), (15.0, 1.10),
                 (20.0, 1.25), (28.0, 1.35)]
WEEK_ALL = [(0.95, 0.40), (1.06, 0.50), (1.12, 0.65), (1.21, 0.85),
            (1.30, 1.15), (1.45, 1.55), (1.70, 1.90)]
WEEK_ELIGIBLE = [(1.40, 0.42), (1.65, 0.58), (1.90, 0.85), (2.20, 1.10),
                 (2.50, 1.50), (2.80, 1.90)]

PICK_THRESHOLD = 0.7        # predicted gain / gap needed to list a game
WEAK_WEEK_FACTOR = 0.64     # below this week factor the week is suspect
WEAK_WEEK_THRESHOLD = 1.15  # stricter bar inside a suspect week
NEW_GAME_BASE = 2.2         # base multiplier for a 1-active-day game
MAX_PICKS = 10
TARGET = 100000
ELIGIBLE_BELOW = 25000


def interp(x, points):
    """Piecewise-linear interpolation, clamped at both ends."""
    if x <= points[0][0]:
        return points[0][1]
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        if x <= x1:
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return points[-1][1]


def log_slope(segment):
    """Least-squares slope of log(value) over the segment, per day."""
    n = len(segment)
    if n < 2:
        return 0.0
    xs = list(range(n))
    ys = [math.log(max(1, v)) for v in segment]
    mx = sum(xs) / n
    my = sum(ys) / n
    den = sum((x - mx) ** 2 for x in xs)
    if den == 0:
        return 0.0
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den


def drift(games, eligible_only):
    """Second-half / first-half daily visits over the given games."""
    first = second = 0
    for game in games:
        if eligible_only and game.get("visits", 0) >= ELIGIBLE_BELOW:
            continue
        daily = game.get("daily_visits") or []
        half = len(daily) // 2
        first += sum(daily[:half])
        second += sum(daily[half:])
    return second / first if first else 1.0


def week_factor(games):
    from_all = interp(drift(games, False), WEEK_ALL)
    from_eligible = interp(drift(games, True), WEEK_ELIGIBLE)
    return max(from_all, from_eligible)


def game_ratio(game, factor):
    """Predicted 30-day gain divided by the gain the game still needs."""
    visits = game.get("visits", 0)
    daily = game.get("daily_visits") or []
    active = [v for v in daily if v > 0]
    if not active:
        return 0.0
    level = statistics.median(active[-3:])
    favorites = game.get("favorites", 0)
    fav_rate = favorites / visits if visits else 0.0
    retention = math.sqrt(
        interp(fav_rate, FAV_CURVE)
        * interp(game.get("avg_session_min", 0.0), SESSION_CURVE)
    )
    if len(active) == 1:
        base = NEW_GAME_BASE
    else:
        slope = log_slope(active[-5:])
        base = interp(slope, BASE_OLD if len(active) >= 8 else BASE_YOUNG)
        if len(active) >= 8:
            peak = max(active)
            if peak > 3.0 * statistics.median(active) \
                    and active[-1] < 0.7 * peak:
                base *= 0.30  # one-day spike, already fading
    predicted = 30.0 * level * base * retention * factor
    return predicted / max(1, TARGET - visits)


def rank_games(games):
    factor = week_factor(games)
    threshold = PICK_THRESHOLD
    if factor < WEAK_WEEK_FACTOR:
        threshold = WEAK_WEEK_THRESHOLD
    scored = []
    for game in games:
        if game.get("visits", 0) >= ELIGIBLE_BELOW:
            continue
        ratio = game_ratio(game, factor)
        if ratio >= threshold:
            scored.append((ratio, game.get("id")))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [game_id for _, game_id in scored[:MAX_PICKS]]


def find_case():
    """Return (input_path, output_path) for the single /input case."""
    names = sorted(n for n in os.listdir("/input") if n.endswith(".in"))
    case_id = names[0][:-3]
    return os.path.join("/input", names[0]), \
        os.path.join("/output", case_id + ".out")


def main(argv):
    if len(argv) >= 3:
        in_path, out_path = argv[1], argv[2]
    else:
        in_path, out_path = find_case()
    with open(in_path, "r", encoding="utf-8") as handle:
        snapshot = json.load(handle)
    ranked = rank_games(snapshot.get("games", []))
    out_dir = os.path.dirname(out_path)
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as handle:
        handle.write(json.dumps({"ranked": ranked}) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
