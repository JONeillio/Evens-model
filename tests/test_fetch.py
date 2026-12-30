"""Which prices to ask for, when, and what happens to old ones (24 Dec 2026)."""
from datetime import datetime, timezone

from engine import fetch
from engine.legs import build_legs
from engine.parse import add_props, prop_defs

T = lambda s: datetime.fromisoformat(s).replace(tzinfo=timezone.utc)
CFG = {"reserve": 5, "max_calls_per_run": 60, "weekday_weights": {}, "date_weights": {"2026-12-26": 2}}
LG = {17: {"tier": 1}, 616: {"tier": 1}, 24: {"tier": 2}, 9: {"tier": 5}, 31: {"tier": 1}, 132: {"tier": 2}, 234: {"tier": 2}}


def test_only_the_latest_slot_is_due_and_only_once():
    st = {}
    assert fetch.due(st, T("2026-12-26T05:00")) is None
    assert fetch.due(st, T("2026-12-26T07:00")) == "morning"
    assert fetch.due(st, T("2026-12-26T12:30")) == "midday"      # morning was missed: go straight to midday
    fetch.mark_done(st, "midday", T("2026-12-26T12:30"))
    assert fetch.due(st, T("2026-12-26T14:00")) is None
    assert fetch.due(st, T("2026-12-26T17:00")) == "teatime"
    assert fetch.due(st, T("2026-12-27T07:00")) == "morning"


def test_allowance_never_overspends_the_month():
    left, spent = 63, 0
    for d in range(24, 32):
        used = 0
        for slot, _, _ in fetch.SLOTS:
            a = fetch.slot_allowance({"remaining": left}, T(f"2026-12-{d}T12:00"), CFG, slot, used)
            left, used, spent = left - a, used + a, spent + a
        assert used >= 4                                          # no blank days
    assert left >= 5 and spent >= 50


def test_groups_put_the_soonest_games_first_later_in_the_day():
    f = lambda t, ko: {"id": f"{t}{ko}", "t": t, "ko": ko, "h": "A", "a": "B"}
    cal = {"10": {"fixtures": [f(17, "2026-12-26T23:30:00Z"), f(9, "2026-12-26T18:00:00Z"), f(24, "2026-12-26T19:45:00Z")]}}
    now = T("2026-12-26T16:30")
    groups, missed = fetch.choose_groups(cal, now, "teatime", LG, 2, 2, size=2)
    assert groups == [[24, 9]] and missed == [17]
    groups, _ = fetch.choose_groups(cal, now, "morning", LG, 2, 2, size=2)
    assert groups[0][0] == 17


def test_pulled_lines_disappear_and_old_prices_expire():
    meta = {"tournamentId": 17, "startTime": "2026-12-27T15:00:00.000Z"}
    idx = {"F": {"meta": meta, "books": {"bet365": {"101": {"101": 1.5}, "106": {"106": 1.1}}}, "at": {"bet365": "2026-12-26T07:00:00Z"}}}
    fetch.merge(idx, {"F": {"meta": meta, "books": {"bet365": {"101": {"101": 1.4}}}}}, "bet365", [17], T("2026-12-26T12:00"))
    assert idx["F"]["books"]["bet365"] == {"101": {"101": 1.4}}
    assert fetch.drop_old(idx, T("2026-12-27T14:00"), 30) == 0 and idx["F"]["books"]
    assert fetch.drop_old(idx, T("2026-12-27T14:00"), 20) == 1 and not idx["F"]["books"]
    fetch.drop_old(idx, T("2026-12-27T15:01"), 30)
    assert "F" not in idx                                          # kicked off


def test_darts_names_and_undecided_ties():
    rows = [{"fixtureId": "a", "tournamentId": 616, "statusId": 0, "startTime": "2026-12-27T22:15:00.000Z",
             "participant1Name": "Littler, Luke", "participant2Name": "Williams, Scott"},
            {"fixtureId": "b", "tournamentId": 616, "statusId": 0, "startTime": "2027-01-01T12:30:00.000Z",
             "participant1Name": "QF Player 1", "participant2Name": "QF Player 2"}]
    out = fetch.tidy(rows, {"people": True}, LG)
    assert [(x["h"], x["a"], x["ko"]) for x in out] == [("Luke Littler", "Scott Williams", "2026-12-27T22:15:00Z")]


def _books(*names):
    return {n: {"191": {"191": 1.2, "192": 4.5}} for n in names}


def test_a_price_nobody_else_quotes_is_unchecked_and_shows_no_edge():
    fx = {"id": "D", "home": "A", "away": "B"}
    s = {"devig_method": "power", "my_books": ["bet365"], "legs": {"markets": ["darts_winner"], "min_price": 1.02, "max_price": 1.6, "min_fair_prob": 0.55}}
    leg = build_legs(fx, _books("bet365"), "pinnacle", ["bet365"], s)[0]
    assert leg["source"] == "own" and leg["best_edge"] < 0
    b = {**_books("bet365"), "betfair-ex": {"191": {"191": 1.15, "192": 7.0}}}
    assert build_legs(fx, b, "pinnacle", ["bet365", "betfair-ex"], s)[0]["source"] == "exchange"
    # Another bookie's price alone is never offered.
    assert build_legs(fx, _books("paddypower"), "pinnacle", ["paddypower"], s) == []


def test_withdrawn_player_lines_are_ignored():
    mid, (stat, line, over, _) = next(iter(prop_defs().items()))
    pl = lambda active: {"bookmakerOdds": {"bet365": {"markets": {mid: {"marketActive": True, "outcomes": {over: {"players": {
        "7": {"price": 1.2, "active": active, "playerName": "X, Y", "changedAt": "2026-12-24T10:00:00Z"}}}}}}}}, "fixtureId": "F"}
    now = T("2026-12-24T12:00")
    assert add_props({}, pl(False), now=now) == 0 and add_props({}, pl(True), now=now) == 1


def test_lesser_leagues_earn_their_own_trust_and_settle_only_with_a_feed():
    from engine.learn import group_of
    from engine.scores import SETTLES
    assert group_of("nba-tot:200.5:over", 132) == "NBA total points"
    assert group_of("nba-tot:160.5:over", 1566) == "Other basketball total points"
    assert group_of("nfl-sp:1:+3.5", 27625) == "College football handicap"
    assert group_of("rug-ml:1", 424) == "Rugby winner"
    assert 27625 in SETTLES and 1566 not in SETTLES


def test_simulated_and_youth_games_are_never_followed():
    import json, re
    from pathlib import Path
    names = [l["name"] for l in json.loads((Path(__file__).parents[1] / "config/settings.json").read_text())["leagues"]]
    assert not [n for n in names if re.search(r"SRL|simulated|esport|U1\d|U2\d|reserve", n, re.I)]


def test_football_list_updates_first_even_when_requests_are_scarce():
    sports = [{"id": 10, "refresh_days": 2.5}, {"id": 11, "refresh_days": 3}, {"id": 19, "refresh_days": 2.5}]
    now = T("2026-12-30T08:00")
    # basketball and darts are more out of date than football, but football still goes first
    cal = {"10": {"at": "2026-12-27T08:00:00Z"}, "11": {"at": "2026-12-20T08:00:00Z"}, "19": {"at": "2026-12-20T08:00:00Z"}}
    ids = lambda room: [s["id"] for s in fetch.lists_to_refresh(cal, now, sports, room)]
    assert ids(0) == []
    assert ids(1) == ids(2) == ids(3) == [10]
    assert ids(4)[0] == 10 and len(ids(4)) == 2                   # 2 left to price a group
    cal["10"]["at"] = "2026-12-30T06:00:00Z"                      # fresh list: don't pay again
    assert ids(2) == [] and 10 not in ids(9)
