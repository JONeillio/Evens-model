"""Training data: what Pinnacle and Bet365 charged on finished matches.

    python -m engine.training collect --limit 300    pull price history for finished matches we don't have yet

OddsPapi documents /historical-odds as free (it doesn't use the monthly quota), with a 5 second
gap between calls. It is only ever asked about FINISHED matches here. One match is about 16MB, so
each is boiled down to the prices at a few set times before kick-off.

data/training/prices.json   {"at": [24, 8, 3, 1, 0], "games": {fixture id: {t, sport, ko, h, a, r,
                             b: {bookie: {market id: {outcome id: [price at each time, or null]}}}}}}
`at` is hours before kick-off; 0 is the closing price. r is [home, away] score.
"""
from __future__ import annotations

import argparse
import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .catalog import MARKET_IDS

ROOT = Path(__file__).resolve().parents[1]
PRICES = ROOT / "data" / "training" / "prices.json"
QUEUE = ROOT / "data" / "ref" / "history_fixtures.json"
AT = [24, 8, 3, 1, 0]
BOOKS = "pinnacle,bet365"
GAP_S = 5.3


def _ts(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def load(path, default):
    try:
        return json.loads(Path(path).read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def price_at(series: list[dict], when: datetime):
    """The price on offer at `when`: the last change before it, if the market was open."""
    last = None
    for p in series:
        if _ts(p["createdAt"]) > when:
            break
        last = p
    if not last or last.get("active") is False or not isinstance(last.get("price"), (int, float)) or last["price"] <= 1:
        return None
    return round(float(last["price"]), 3)


def compact(payload: dict, kickoff: str, wanted=None) -> dict:
    ko, wanted = _ts(kickoff), set(wanted or MARKET_IDS)
    times = [ko - timedelta(hours=h) if h else ko - timedelta(minutes=2) for h in AT]
    out = {}
    for slug, book in (payload.get("bookmakers") or {}).items():
        store = {}
        for mid, m in (book.get("markets") or {}).items():
            if str(mid) not in wanted:
                continue
            row = {}
            for oid, o in (m.get("outcomes") or {}).items():
                series = sorted((o.get("players") or {}).get("0") or [], key=lambda p: p["createdAt"])
                prices = [price_at(series, t) for t in times]
                if any(prices):
                    row[str(oid)] = prices
            if row:
                store[str(mid)] = row
        if store:
            out[slug] = store
    return out


def save(data):
    PRICES.parent.mkdir(parents=True, exist_ok=True)
    PRICES.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")))


def collect(api, limit: int, minutes: float = 100, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    data = load(PRICES, {"at": AT, "games": {}})
    games, stop = data["games"], time.monotonic() + minutes * 60
    todo = [q for q in load(QUEUE, []) if q["id"] not in games and _ts(q["ko"]) < now - timedelta(hours=4)][:limit]
    log = {"wanted": len(todo), "got": 0, "empty": 0, "errors": []}
    for q in todo:
        if time.monotonic() > stop or len(log["errors"]) >= 8:
            break
        t0 = time.monotonic()
        try:
            books = compact(api.get("historical-odds", fixtureId=q["id"], bookmakers=BOOKS), q["ko"])
            games[q["id"]] = {**{k: q[k] for k in ("t", "sport", "ko", "h", "a")}, "r": q.get("r"), "b": books}
            log["got" if books else "empty"] += 1
        except Exception as exc:
            msg = str(exc)[:160]
            if "404" in msg:
                games[q["id"]] = {**{k: q[k] for k in ("t", "sport", "ko", "h", "a")}, "r": q.get("r"), "b": {}}
                log["empty"] += 1
            else:
                log["errors"].append(f"{q['id']}: {msg}")
        if (log["got"] + log["empty"]) % 20 == 0:
            save(data)
        time.sleep(max(0, GAP_S - (time.monotonic() - t0)))
    fill_results(data)
    save(data)
    return log


def fill_results(data) -> int:
    """Full-time scores for the English leagues from football-data.co.uk (free)."""
    from .footballdata import FootballData
    from .names import best_match
    fd, div, n = FootballData(ROOT / "data" / "cache" / "fd"), {17: "E0", 18: "E1", 24: "E2", 25: "E3"}, 0
    for g in data["games"].values():
        if g.get("r") or g["t"] not in div:
            continue
        d, ko = div[g["t"]], _ts(g["ko"])
        teams = fd.current_teams(d, ko.date())
        h, a = best_match(g["h"], teams), best_match(g["a"], teams)
        res = fd.find_result(d, h, a, ko) if h and a else None
        if res:
            g["r"], n = list(res), n + 1
    return n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=["collect"])
    ap.add_argument("--limit", type=int, default=60)
    ap.add_argument("--minutes", type=float, default=100)
    a = ap.parse_args()
    from .budget import usage_from_account
    from .oddspapi import OddsPapi
    api = OddsPapi()
    before = usage_from_account(api.account(), 250)
    log = collect(api, a.limit, a.minutes)
    log["quota_before"], log["quota_after"] = before["used"], usage_from_account(api.account(), 250)["used"]
    log["at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    (PRICES.parent / "collect_log.json").write_text(json.dumps(log, indent=1))
    print(json.dumps(log, indent=1))


if __name__ == "__main__":
    main()
