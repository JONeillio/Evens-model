"""One-off discovery for darts, Saudi football and ice hockey (24 Dec 2026). About 6 requests.

    python -m engine.probe_multisport  -> data/discovery/multisport_report.json,
                                          data/ref/markets_{12,15,19}.json,
                                          data/ref/history_fixtures.json

Also checks, at no cost to the quota: that /historical-odds on a FINISHED match is unmetered
(as OddsPapi documents), and which leagues ESPN's public scoreboard returns results for.
"""
from __future__ import annotations

import json
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

from .budget import usage_from_account
from .oddspapi import OddsPapi
from .probe_sports import book_depth, rows

ROOT = Path(__file__).resolve().parents[1]
REF, OUT = ROOT / "data" / "ref", ROOT / "data" / "discovery"
SAUDI, NHL, ALEAGUE = 955, 234, 136
ESPN = "https://site.api.espn.com/apis/site/v2/sports/{path}/scoreboard?dates={day}"


def dump(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")))


def main():
    api, now = OddsPapi(), datetime.now(timezone.utc)
    rep = {"ran_at": now.isoformat(), "steps": {}}

    def step(name, fn):
        try:
            out = fn()
            rep["steps"][name] = "ok"
            return out
        except Exception as exc:
            rep["steps"][name] = f"error: {str(exc)[:300]}"
            return None

    def used():
        return usage_from_account(api.account(), 250)

    rep["usage_start"] = step("usage", used)
    f = lambda d: d.strftime("%Y-%m-%dT%H:%M:%SZ")
    darts = rows(step("darts_fixtures", lambda: api.fixtures(sportId=19, **{"from": f(now), "to": f(now + timedelta(days=9))})) or [])
    rep["darts"] = [{k: x.get(k) for k in ("fixtureId", "tournamentId", "tournamentName", "startTime", "participant1Name",
                                           "participant2Name", "hasOdds", "statusId")} for x in darts][:60]
    tids = [t for t, _ in Counter(x.get("tournamentId") for x in darts if x.get("hasOdds")).most_common(2)]
    want = tids + [SAUDI, NHL, ALEAGUE]
    rep["asked"] = want
    for bk in ("pinnacle", "bet365"):
        res = step(f"odds_{bk}", lambda bk=bk: api.odds_by_tournaments(want[:5], bookmaker=bk))
        if res is None:
            continue
        by = {}
        for fx in rows(res):
            by.setdefault(str(fx.get("tournamentId")), []).append(fx)
        rep[f"depth_{bk}"] = {t: {"games": len(v), **(book_depth(v).get(bk) or {})} for t, v in by.items()}
        dump(OUT / f"multisport_{bk}.json", rows(res))
    mk = rows(step("markets", api.markets) or [])
    for sid in (12, 15, 19):
        dump(REF / f"markets_{sid}.json", [m for m in mk if isinstance(m, dict) and m.get("sportId") == sid])

    past = []
    for t in (17, 18):
        got = rows(step(f"past_{t}", lambda t=t: api.fixtures(tournamentId=t, **{"from": "2026-08-01T00:00:00Z", "to": f(now)})) or [])
        rep[f"past_{t}"] = len(got)
        past += [{k: x.get(k) for k in ("fixtureId", "tournamentId", "startTime", "participant1Name", "participant2Name", "statusId")} for x in got]
    dump(REF / "history_fixtures.json", past)

    # Is price history on a finished match really unmetered?
    mid = step("usage_mid", used)
    fid = next((x["fixtureId"] for x in past if x.get("statusId") not in (0, 1, None)), "id1000001772221502")
    h = step("historical", lambda: api.get("historical-odds", fixtureId=fid, bookmakers="pinnacle,bet365"))
    if h:
        dump(OUT / "historical_sample.json", h)
        rep["historical_books"] = {b: len(v.get("markets") or {}) for b, v in (h.get("bookmakers") or {}).items()}
    rep["usage_mid"], rep["usage_end"] = mid, step("usage_end", used)

    day = (now - timedelta(days=1)).strftime("%Y%m%d")
    rep["espn"] = {}
    for p in ("basketball/nba", "hockey/nhl", "soccer/ksa.1", "soccer/eng.2", "soccer/eng.3", "soccer/eng.4", "soccer/aus.1", "soccer/sco.1"):
        try:
            r = requests.get(ESPN.format(path=p, day=day), timeout=20)
            ev = r.json().get("events") or []
            rep["espn"][p] = {"status": r.status_code, "events": len(ev), "sample": [e.get("name") for e in ev[:2]]}
        except Exception as exc:
            rep["espn"][p] = type(exc).__name__
    rep["calls"] = [c.__dict__ for c in api.calls]
    dump(OUT / "multisport_report.json", rep)
    print(json.dumps({k: v for k, v in rep.items() if k != "darts"}, indent=1, default=str)[:5000])


if __name__ == "__main__":
    main()
