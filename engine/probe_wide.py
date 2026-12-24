"""What is on, in every sport worth following? 1 request per sport plus 1 for market ids.
    python -m engine.probe_wide  -> data/discovery/wide.json, data/ref/markets_{22,23,24,26,27}.json"""
import json
from datetime import datetime, timedelta, timezone

from .oddspapi import OddsPapi
from .probe_sports import rows
from .run import DATA, ROOT, save_json

SPORTS = [10, 11, 14, 15, 22, 23, 26, 27]


def main():
    api, now, out, errs = OddsPapi(), datetime.now(timezone.utc), {}, {}
    f = lambda d: d.strftime("%Y-%m-%dT%H:%M:%SZ")
    keys = None
    for s in SPORTS:
        try:
            got = rows(api.fixtures(sportId=s, **{"from": f(now), "to": f(now + timedelta(days=3))}))
            keys = keys or (sorted(got[0]) if got else None)
            out[s] = [{"id": x["fixtureId"], "t": x.get("tournamentId"), "tn": x.get("tournamentName"), "cat": x.get("categoryName"), "ko": x.get("startTime"),
                       "h": x.get("participant1Name"), "a": x.get("participant2Name"), "o": x.get("hasOdds"), "s": x.get("statusId")} for x in got]
        except Exception as exc:
            errs[s] = str(exc)[:300]
    try:
        mk = rows(api.markets())
        for s in (22, 23, 24, 26, 27):
            save_json(ROOT / "data" / "ref" / f"markets_{s}.json", [m for m in mk if isinstance(m, dict) and m.get("sportId") == s], compact=True)
    except Exception as exc:
        errs["markets"] = str(exc)[:300]
    save_json(DATA / "discovery" / "wide.json", {"at": f(now), "keys": keys, "errors": errs, "calls": api.billable_calls, "sports": out}, compact=True)


if __name__ == "__main__":
    main()
