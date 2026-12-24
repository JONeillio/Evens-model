"""What has earned trust? Marks every kind of bet on finished games it hadn't seen.

    python -m engine.learn          reads data/training/prices.json, writes data/training/trust.json

For each finished game we know what Pinnacle and Bet365 charged a few hours before kick-off, and
what happened. The question for each kind of bet is simple: does our fair chance (Pinnacle with
its margin removed) predict better than Bet365's own price with its margin removed? If it doesn't,
a claimed edge is just a disagreement we'd lose.

  trusted   at least MIN_GAMES games, and better by a margin luck rarely gives (z >= 1.64)
  trial     better so far, not proven
  paper     no better than the bookie, or too few games: never shown as an edge

Everything is counted by game, not by bet: twenty lines on one match are one piece of evidence.
Closing prices give a second, faster test: a price that beats where Pinnacle finishes was a good
price whether or not the bet won.
"""
from __future__ import annotations

import json
import math
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from .catalog import LEG_DEFS, outcome
from .fair import fair_probs

ROOT = Path(__file__).resolve().parents[1]
TRAIN = ROOT / "data" / "training"
MIN_GAMES, Z_TRUSTED = 100, 1.64
LEVEL = {"trusted": 0.8, "trial": 0.4, "paper": 0.0}
PICK = (2, 3, 1)          # price used: 3 hours before, else 1, else 8 (positions in `at`)
CLOSE = 4
PRICE = (1.04, 2.3)
SPORT = {10: "Football", 14: "NFL", 11: "NBA", 15: "Ice hockey", 19: "Darts", 23: "Volleyball", 26: "Rugby", 27: "Cricket"}
# The same bet in a lesser league has to earn its own trust.
MAIN = {11: (132, "Other basketball"), 14: (31, "College football"), 15: (234, "Other ice hockey")}
KIND = {"1x2": "result", "dc": "result", "dnb": "result", "ou": "goals", "tt": "team goals", "ts": "team goals", "btts": "both score",
        "ah": "handicap", "ml": "winner", "sp": "handicap", "tot": "total points"}
SPORT_OF_PREFIX = {"nfl": 14, "nba": 11, "nhl": 15, "drt": 19, "vol": 23, "rug": 26, "cri": 27}


def group_of(key: str, league: int | None = None) -> str:
    """'nfl-sp:1:+3.5' -> 'NFL handicap'. Shared with the engine so live bets look up the same row."""
    k = key.split(":")[0]
    if k == "nfl-prop":
        return "NFL player yards"
    pre, _, rest = k.partition("-")
    if not rest:
        return f"Football {KIND.get(k, k)}"
    sport = SPORT_OF_PREFIX[pre]
    name = MAIN[sport][1] if sport in MAIN and league not in (None, MAIN[sport][0]) else SPORT[sport]
    return f"{name} {KIND.get(rest, rest)}"


def _fair(book: dict, d, i: int, method: str):
    m = book.get(d.market_id) or {}
    prices = [(m.get(s) or [None] * 5)[i] for s in d.siblings]
    if any(p is None for p in prices):
        return None
    f = fair_probs(prices, method, 2 if d.family == "double_chance" else 1)
    return dict(zip(d.siblings, f)).get(d.outcome_id) if f else None


def rows_for(gid: str, g: dict, method: str = "power") -> list[dict]:
    """Every bet on one finished game that both bookies priced at the same moment."""
    if not g.get("r") or not g.get("b"):
        return []
    pin, own = g["b"].get("pinnacle") or {}, g["b"].get("bet365") or {}
    out = []
    for d in LEG_DEFS:
        if d.market_id not in pin or d.market_id not in own:
            continue
        pre = d.key.split(":")[0]
        if (SPORT_OF_PREFIX.get(pre.split("-")[0], 10) if "-" in pre else 10) != g["sport"]:
            continue
        for i in PICK:
            p, q = _fair(pin, d, i, method), _fair(own, d, i, method)
            price = ((own[d.market_id].get(d.outcome_id)) or [None] * 5)[i]
            if p and q and price:
                break
        else:
            continue
        if not PRICE[0] <= price <= PRICE[1]:
            continue
        res = outcome(d.key, *g["r"])
        if res == "void":
            continue
        close = _fair(pin, d, CLOSE, method)
        # Two-way and three-way fair chances are both conditional on the bet standing.
        out.append({"g": gid, "ko": g["ko"], "group": group_of(d.key, g["t"]), "key": d.key, "price": price, "ours": p, "theirs": q,
                    "won": res == "won", "edge": price * p - 1, "clv": price * close - 1 if close else None})
    return out


def _ll(p: float, won: bool) -> float:
    p = min(0.995, max(0.005, p))
    return -math.log(p if won else 1 - p)


def by_game(rows, value) -> tuple[float, float, int]:
    """(mean per game, standard error, games)."""
    g = defaultdict(list)
    for r in rows:
        v = value(r)
        if v is not None:
            g[r["g"]].append(v)
    m = [sum(v) / len(v) for v in g.values()]
    n = len(m)
    if n < 2:
        return (m[0] if m else 0.0), float("inf"), n
    mu = sum(m) / n
    return mu, math.sqrt(sum((x - mu) ** 2 for x in m) / (n - 1) / n), n


def judge(rows) -> dict:
    skill, se, n = by_game(rows, lambda r: _ll(r["theirs"], r["won"]) - _ll(r["ours"], r["won"]))
    z = skill / se if se and math.isfinite(se) and se > 0 else 0.0
    status = "trusted" if n >= MIN_GAMES and z >= Z_TRUSTED else "trial" if n >= 30 and skill > 0 else "paper"
    good = [r for r in rows if r["edge"] > 0]
    ret = by_game(good, lambda r: (r["price"] if r["won"] else 0) - 1)
    clv = by_game(good, lambda r: r["clv"])
    f = lambda t: {"mean": round(t[0], 4), "se": round(t[1], 4) if math.isfinite(t[1]) else None, "games": t[2]}
    return {"status": status, "games": n, "bets": len(rows), "z": round(z, 2),
            "said": round(sum(r["ours"] for r in rows) / len(rows), 4), "came": round(sum(r["won"] for r in rows) / len(rows), 4),
            "edges": {"bets": len(good), "return": f(ret), "vs_close": f(clv)}}


def main():
    data = json.loads((TRAIN / "prices.json").read_text())
    rows = [r for gid, g in data["games"].items() for r in rows_for(gid, g)]
    groups = defaultdict(list)
    for r in rows:
        groups[r["group"]].append(r)
    table = {k: judge(v) for k, v in sorted(groups.items())}
    # Player yards need player results, which this file doesn't hold: judged by the live record instead.
    table.setdefault("NFL player yards", {"status": "paper", "games": 0, "note": "Bet365's player prices lost about 9% over seven weeks."})
    out = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"), "games": len({r["g"] for r in rows}),
           "bets": len(rows), "level": LEVEL, "groups": table}
    (TRAIN / "trust.json").write_text(json.dumps(out, indent=1))
    for k, v in table.items():
        print(f"{k:24} {v['status']:8} games={v['games']:4} z={v.get('z')} {v.get('edges')}")


if __name__ == "__main__":
    main()
