"""Find a second opinion on darts prices (Pinnacle has none in this feed): 1 request per bookie
tried, at most 2. Folds what it finds into the last snapshot, so the next rebuild uses it.

    python -m engine.probe_reference
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

from . import fetch
from .oddspapi import OddsPapi
from .parse import add_payload
from .run import DATA, load_json, save_json


def main():
    api, now = OddsPapi(), datetime.now(timezone.utc)
    snap, rep = load_json(DATA / "snapshot.json", {"index": {}}), {}
    for bk in ("betfair-ex", "unibet"):
        fresh = {}
        try:
            add_payload(fresh, api.odds_by_tournaments([616], bookmaker=bk), books=[bk])
        except Exception as exc:
            rep[bk] = str(exc)[:200]
            continue
        n = sum(1 for e in fresh.values() if len((e["books"].get(bk) or {}).get("191") or {}) == 2)
        rep[bk] = {"games": len(fresh), "with a match-winner price": n, "sample": [e["books"][bk].get("191") for e in fresh.values() if e["books"].get(bk)][:4]}
        if n:
            fetch.merge(snap["index"], fresh, bk, [616], now)
            break
    save_json(DATA / "snapshot.json", snap, compact=True)
    save_json(DATA / "discovery" / "reference_report.json", rep)
    print(json.dumps(rep, indent=1))


if __name__ == "__main__":
    main()
