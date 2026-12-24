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
    todo = [q for q in load(QUEUE, []) if q["id"] not in games and _ts(q["ko"]) < now - timedelta(hours=5)]
    # Newest results first within the backlog's own order: yesterday's games close the loop on live bets.
    fresh = [q for q in todo if _ts(q["ko"]) > now - timedelta(days=4)]
    todo = (fresh + [q for q in todo if q not in fresh])[:limit]
    log = {"wanted": len(todo), "got": 0, "empty": 0, "errors": []}
    for q in todo:
        if time.monotonic() > stop or len(log["errors"]) >= 8:
            break
        t0 = time.monotonic()
        try:
            raw = api.get("historical-odds", fixtureId=q["id"], bookmakers=BOOKS)
            books = compact(raw, q["ko"])
            games[q["id"]] = {**{k: q[k] for k in ("t", "sport", "ko", "h", "a")}, "r": q.get("r"), "b": books}
            if q["sport"] == 19:
                m = ((((raw.get("bookmakers") or {}).get("bet365") or {}).get("markets") or {}).get("191") or {}).get("outcomes") or {}
                games[q["id"]]["last"] = {o: (sorted(v["players"]["0"], key=lambda p: p["createdAt"]) or [{}])[-1].get("price")
                                          for o, v in m.items() if (v.get("players") or {}).get("0")}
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


def darts_winner(g: dict):
    """Darts has no free results feed. The feed's last Bet365 price is taken moments before the
    match ends if it stayed open in play; a 1.05-or-shorter favourite is taken as the winner.
    Anything less clear stays unsettled."""
    last = g.get("last") or {}
    if last.get("191") and last["191"] <= 1.05 and not (last.get("192") and last["192"] < 8):
        return [1, 0]
    if last.get("192") and last["192"] <= 1.05 and not (last.get("191") and last["191"] < 8):
        return [0, 1]
    return None


def espn_results(data, fetch=None) -> dict:
    """Finished scores from ESPN's public scoreboard, a fortnight at a time per league (NBA, NHL and
    the smaller football leagues have no other free source). Returns {league id: [asked, found]}."""
    import requests
    from .scores import ESPN, ESPN_PATH, US_LEAGUES, match_fixture, parse_espn
    fetch = fetch or (lambda url, params: requests.get(url, params=params, timeout=30).json())
    want, log = {}, {}
    for g in data["games"].values():
        if not g.get("r") and g["t"] in ESPN_PATH:
            want.setdefault(g["t"], []).append(g)
    for t, gs in want.items():
        gs.sort(key=lambda g: g["ko"])
        found, i = 0, 0
        while i < len(gs):
            start = _ts(gs[i]["ko"])
            batch = [g for g in gs[i:] if _ts(g["ko"]) <= start + timedelta(days=13)]
            i += len(batch)
            days = f"{start - timedelta(days=1):%Y%m%d}-{_ts(batch[-1]['ko']):%Y%m%d}"
            try:
                feed = parse_espn(fetch(ESPN.format(path=ESPN_PATH[t]), {"dates": days, "limit": 400}), t in US_LEAGUES)
            except Exception:
                continue
            for g in batch:
                m = match_fixture({"home": g["h"], "away": g["a"], "kickoff": g["ko"]}, feed)
                if m and m["s"] == "FT" and m["h"] is not None:
                    g["r"], found = [m["h"], m["a"]], found + 1
        log[t] = [len(gs), found]
    data["espn"] = log
    return log


def fill_results(data) -> int:
    """Scores: our own live-score feeds first, then football-data.co.uk for the English leagues."""
    from .footballdata import FootballData
    from .names import best_match
    from .scores import final_results
    ours = final_results(load(ROOT / "data" / "scores_state.json", {}))
    for gid, g in data["games"].items():
        if not g.get("r") and gid in ours:
            g["r"] = list(ours[gid])
        elif not g.get("r") and g["sport"] == 19:
            g["r"] = darts_winner(g)
    espn_results(data)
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
