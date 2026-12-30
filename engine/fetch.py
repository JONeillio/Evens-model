"""What to ask OddsPapi for, and when (24 Dec 2026: every sport, Joseph's bookies only).

One odds request = one bookie's prices for every game in up to 5 competitions, whatever the
sport. Joseph bets with Bet365 (and Sky Bet, which this feed doesn't carry), so a group of 5
competitions costs 2 requests: Pinnacle to judge the price, Bet365 to take it. Competitions
Pinnacle doesn't cover (darts) get a third call to a reference bookie.

Three goes a day (SLOTS, UK time): the morning covers the next day and a half, the later two
re-check whatever is on next. GitHub starts scheduled jobs hours late, so the job is tried every
half hour and `due()` says whether a slot still needs doing.

data/calendar.json holds the coming fixtures per sport (1 request per sport every few days), so
the app can list games that have no price yet.
"""
from __future__ import annotations

import math
import re
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from . import budget

SLOTS = [("morning", 6, 20), ("midday", 11, 40), ("teatime", 16, 10)]   # from hh:mm UK
SHARE = {"morning": 0.5, "midday": 0.5, "teatime": 1.0}                   # of what's left today
LOOK = {"morning": 32, "midday": 10, "teatime": 14}                        # hours ahead


def _ts(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def iso(d: datetime) -> str:
    return d.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def due(state: dict, now: datetime, tz: str = "Europe/London") -> str | None:
    """The slot that should run now, or None. Only the latest slot counts: a missed morning
    isn't run at teatime."""
    local = now.astimezone(ZoneInfo(tz))
    done = (state.get("slots") or {}).get(local.date().isoformat(), [])
    latest = None
    for name, h, m in SLOTS:
        if (local.hour, local.minute) >= (h, m):
            latest = name
    return latest if latest and latest not in done else None


def mark_done(state: dict, slot: str, now: datetime, tz: str = "Europe/London") -> None:
    day = now.astimezone(ZoneInfo(tz)).date().isoformat()
    slots = state.setdefault("slots", {})
    slots.setdefault(day, [])
    if slot not in slots[day]:
        slots[day].append(slot)
    for k in sorted(slots)[:-4]:
        slots.pop(k)


def day_weight(d: date, cfg: dict) -> float:
    special = (cfg.get("date_weights") or {}).get(d.isoformat())
    return special if special is not None else cfg.get("weekday_weights", {}).get(budget.DAY_NAMES[d.weekday()], 1)


def slot_allowance(usage: dict, now: datetime, cfg: dict, slot: str, used_today: int, tz="Europe/London") -> int:
    """Requests this slot may spend. The month's remaining requests are shared over its remaining
    days by weight; today's share is then split between the slots still to come."""
    today = now.astimezone(ZoneInfo(tz)).date()
    spendable = max(0, usage["remaining"] - cfg["reserve"])
    total, d = 0.0, today
    while d.month == today.month:
        total += day_weight(d, cfg)
        d += timedelta(days=1)
    share = (spendable + used_today) * day_weight(today, cfg) / max(total, 1e-9)
    left = max(0.0, share - used_today)
    return int(min(cfg["max_calls_per_run"], spendable, math.floor(left * SHARE[slot] + 0.5)))


# ---------- calendar ----------
def stale_sports(cal: dict, now: datetime, sports: list[dict]) -> list[dict]:
    """Sports whose fixture list needs a fresh look, most out of date first."""
    out = []
    for s in sports:
        at = (cal.get(str(s["id"])) or {}).get("at")
        age = (now - _ts(at)).total_seconds() / 86400 if at else 99
        if age >= s["refresh_days"]:
            out.append((age, s))
    return [s for _, s in sorted(out, key=lambda x: -x[0])]


def lists_to_refresh(cal: dict, now: datetime, sports: list[dict], room: int) -> list[dict]:
    """The stale fixture lists this run should update. Football (first in settings) always goes
    first, even when only one request is left: without its list no football can be priced or
    shown (30 Dec 2026: a rationed month-end left it out of date for two days). Other sports
    only update while there is still enough left to price something afterwards."""
    if not sports:
        return []
    main, out = sports[0]["id"], []
    for s in sorted(stale_sports(cal, now, sports), key=lambda s: s["id"] != main):
        left = room - len(out)
        if left >= (1 if s["id"] == main else 3):
            out.append(s)
    return out


def flip_name(name: str) -> str:
    """'Littler, Luke' -> 'Luke Littler' (individual sports list the surname first)."""
    parts = [p.strip() for p in str(name or "").split(",")]
    return f"{parts[1]} {parts[0]}" if len(parts) == 2 and all(parts) else str(name or "")


def tidy(rows, sport: dict, leagues: dict) -> list[dict]:
    out = []
    for f in rows if isinstance(rows, list) else []:
        if f.get("tournamentId") not in leagues or f.get("statusId") not in (0, None) or not f.get("startTime"):
            continue
        h, a = f.get("participant1Name"), f.get("participant2Name")
        if not h or not a or (sport.get("people") and "," not in f"{h}{a}"):
            continue  # "QF Player 1": not decided yet
        h, a = (re.sub(r"\s*\([A-Z]{3}\)$", "", x) for x in (h, a))  # "Al Ahly SC (EGY)"
        if sport.get("people"):
            h, a = flip_name(h), flip_name(a)
        out.append({"id": f["fixtureId"], "t": f["tournamentId"], "ko": iso(_ts(f["startTime"])), "h": h, "a": a})
    return out


def upcoming(cal: dict, now: datetime, hours: float) -> list[dict]:
    end = now + timedelta(hours=hours)
    return sorted((f for s in cal.values() for f in s.get("fixtures", []) if now < _ts(f["ko"]) <= end), key=lambda f: f["ko"])


def choose_groups(cal: dict, now: datetime, slot: str, leagues: dict, room: int, books_per_group: int = 2, size: int = 5):
    """Competitions to price now, in groups of `size`. Morning: best competitions playing today first, then tomorrow's. Later:
    whatever kicks off soonest, because those prices matter next."""
    games: dict[int, list[dict]] = {}
    for f in upcoming(cal, now + timedelta(minutes=20), LOOK[slot]):
        if f["t"] in leagues:
            games.setdefault(f["t"], []).append(f)
    if slot == "morning":
        order = sorted(games, key=lambda t: (_ts(games[t][0]["ko"]) > now + timedelta(hours=18), leagues[t].get("tier", 9), -len(games[t])))
    else:
        order = sorted(games, key=lambda t: (_ts(games[t][0]["ko"]) > now + timedelta(hours=5), leagues[t].get("tier", 9), games[t][0]["ko"]))
    groups = [order[i:i + size] for i in range(0, len(order), size)]
    n = max(0, room // books_per_group)
    return groups[:n], [t for g in groups[n:] for t in g]


# ---------- merging into the last snapshot ----------
def merge(old: dict, fresh: dict, book: str, tournaments, now: datetime) -> None:
    """Replace one bookie's prices for the competitions just fetched (so lines the bookie has
    pulled disappear), and stamp when each match's prices were seen."""
    ts = set(tournaments)
    for e in old.values():
        if e["meta"].get("tournamentId") in ts:
            e["books"].pop(book, None)
            (e.get("props") or {}).pop(book, None)
            (e.get("at") or {}).pop(book, None)
    for fid, e in fresh.items():
        cur = old.setdefault(fid, {"meta": e["meta"], "books": {}})
        cur["meta"] = e["meta"]
        if e["books"].get(book):
            cur["books"][book] = e["books"][book]
        if (e.get("props") or {}).get(book):
            cur.setdefault("props", {})[book] = e["props"][book]
        cur.setdefault("at", {})[book] = iso(now)


def drop_old(index: dict, now: datetime, max_age_h: float, default_at: str | None = None) -> int:
    """Forget prices seen too long ago, and matches that have started."""
    n = 0
    for fid in list(index):
        e = index[fid]
        if not e["meta"].get("startTime") or _ts(e["meta"]["startTime"]) <= now:
            index.pop(fid)
            continue
        at = e.setdefault("at", {})
        for b in list(e["books"]) + list(e.get("props") or {}):
            seen = at.get(b) or default_at
            if seen:
                at[b] = seen
            if not seen or (now - _ts(seen)).total_seconds() > max_age_h * 3600:
                e["books"].pop(b, None)
                (e.get("props") or {}).pop(b, None)
                at.pop(b, None)
                n += 1
    return n


def main():
    """Prints the slot due now (or nothing). Standard library only, so the workflow can ask
    before installing anything."""
    import json
    from pathlib import Path
    try:
        state = json.loads((Path(__file__).resolve().parents[1] / "data" / "state.json").read_text())
    except (FileNotFoundError, ValueError):
        state = {}
    print(due(state, datetime.now(timezone.utc)) or "")


if __name__ == "__main__":
    main()
