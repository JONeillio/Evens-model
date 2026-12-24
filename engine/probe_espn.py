"""Does ESPN's scoreboard give us what settlement needs? Free, no OddsPapi requests.
    python -m engine.probe_espn  -> data/discovery/espn_report.json"""
import json
from datetime import datetime, timedelta, timezone

import requests

from .run import DATA, save_json
from .scores import ESPN, ESPN_PATH, US_LEAGUES, parse_espn


def main():
    now, rep = datetime.now(timezone.utc), {}
    a, b = now - timedelta(days=5), now
    for t, path in ESPN_PATH.items():
        row = rep[path] = {}
        for name, params in (("range", {"dates": f"{a:%Y%m%d}-{b:%Y%m%d}", "limit": 300}), ("range, no limit", {"dates": f"{a:%Y%m%d}-{b:%Y%m%d}"}),
                             ("one day", {"dates": f"{now - timedelta(days=4):%Y%m%d}"})):
            try:
                r = requests.get(ESPN.format(path=path), params=params, timeout=20)
                body = r.json() if r.ok else {}
                got = parse_espn(body, t in US_LEAGUES)
                row[name] = {"http": r.status_code, "events": len(body.get("events") or []), "parsed": len(got), "final": sum(m["s"] == "FT" for m in got),
                             "sample": got[0] if got else r.text[:200]}
            except Exception as exc:
                row[name] = f"{type(exc).__name__}: {str(exc)[:150]}"
    save_json(DATA / "discovery" / "espn_report.json", rep)


if __name__ == "__main__":
    main()
