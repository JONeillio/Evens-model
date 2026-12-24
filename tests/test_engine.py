import math
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest

from engine import builder, fair, settle
from engine.catalog import LEG_DEFS, outcome, prob_from_matrix, label
from engine.goals_model import fit
from engine.legs import build_legs, sharp_probabilities
from engine.names import best_match
from engine.parse import add_payload


# ---------- fair prices ----------
@pytest.mark.parametrize("method", ["multiplicative", "power", "shin"])
def test_devig_sums_to_one(method):
    probs = fair.fair_probs([1.30, 5.5, 11.0], method)
    assert math.isclose(sum(probs), 1.0, abs_tol=1e-9)
    assert probs[0] > probs[1] > probs[2]


def test_double_chance_has_two_winners():
    true = {"1X": 0.81, "12": 0.74, "2X": 0.45}
    p = fair.fair_probs([1 / (v * 1.05) for v in true.values()], winners=2)
    assert abs(sum(p) - 2) < 1e-9 and all(abs(a - b) < 0.002 for a, b in zip(p, true.values()))


def test_power_shades_longshots_more():
    prices = [1.30, 5.5, 11.0]
    mult = fair.devig_multiplicative(prices)
    power = fair.devig_power(prices)
    assert power[0] > mult[0] and power[2] < mult[2]


def test_edge():
    assert math.isclose(fair.edge(2.0, 0.5), 0.0)
    assert fair.edge(2.1, 0.5) > 0


# ---------- catalogue / settlement ----------
@pytest.mark.parametrize("key,score,expected", [
    ("1x2:1", (2, 1), "won"), ("1x2:1", (1, 1), "lost"), ("1x2:X", (0, 0), "won"),
    ("dc:1X", (1, 1), "won"), ("dc:2X", (2, 0), "lost"), ("dc:12", (0, 0), "lost"),
    ("dnb:1", (1, 1), "void"), ("dnb:2", (0, 1), "won"),
    ("ou:1.5:over", (1, 1), "won"), ("ou:1.5:over", (1, 0), "lost"), ("ou:3.5:under", (2, 1), "won"),
    ("tt:1:0.5:over", (1, 0), "won"), ("ts:2:yes", (1, 0), "lost"),
    ("btts:no", (2, 0), "won"), ("btts:no", (1, 1), "lost"),
    ("ah:2:+1.5", (2, 1), "won"), ("ah:2:+1.5", (3, 1), "lost"), ("ah:1:+1.5", (0, 1), "won"),
])
def test_outcome(key, score, expected):
    assert outcome(key, *score) == expected


def test_prob_from_matrix_consistent():
    m = np.full((3, 3), 1 / 9)
    w, v = prob_from_matrix("1x2:1", m)
    assert math.isclose(w, 3 / 9)
    w, v = prob_from_matrix("dnb:1", m)
    assert math.isclose(w, 3 / 9) and math.isclose(v, 3 / 9)


def test_labels():
    assert label("dc:1X", "Leeds", "Hull") == "Leeds or draw"
    assert label("ou:1.5:over", "A", "B") == "Over 1.5 goals"


# ---------- names ----------
@pytest.mark.parametrize("name,expected", [
    ("Manchester United", "Man United"), ("Nottingham Forest", "Nott'm Forest"),
    ("Sheffield Wednesday", "Sheffield Weds"), ("Wolverhampton Wanderers", "Wolves"),
    ("Brighton & Hove Albion", "Brighton"), ("Queens Park Rangers", "QPR"),
    ("Heart of Midlothian", "Hearts"), ("Atletico Madrid", "Ath Madrid"),
    ("Borussia Monchengladbach", "M'gladbach"), ("Paris Saint-Germain", "Paris SG"),
    ("Tottenham Hotspur", "Tottenham"), ("Ipswich Town", "Ipswich"),
])
def test_name_matching(name, expected):
    candidates = ["Man United", "Man City", "Nott'm Forest", "Sheffield Weds", "Sheffield United", "Wolves",
                  "Brighton", "QPR", "Hearts", "Hibernian", "Ath Madrid", "Ath Bilbao", "Real Madrid",
                  "M'gladbach", "Dortmund", "Paris SG", "Tottenham", "Ipswich", "Notts County"]
    assert best_match(name, candidates) == expected


def test_name_no_false_match():
    assert best_match("Real Oviedo", ["Man United", "Arsenal", "Chelsea"]) is None


# ---------- goals model ----------
def test_model_recovers_strength_order():
    rng = np.random.default_rng(1)
    teams = [f"T{i}" for i in range(10)]
    strength = np.linspace(-0.5, 0.5, 10)
    rows, start = [], datetime(2025, 8, 1)
    for d in range(6):
        for i, h in enumerate(teams):
            for j, a in enumerate(teams):
                if i == j:
                    continue
                lam = math.exp(0.1 + strength[i] - strength[j] * 0.8 + 0.25)
                mu = math.exp(0.1 + strength[j] - strength[i] * 0.8)
                rows.append({"date": pd.Timestamp(start + timedelta(days=d * 30 + i)),
                             "home": h, "away": a, "hg": rng.poisson(lam), "ag": rng.poisson(mu)})
    ratings = fit(pd.DataFrame(rows), datetime(2026, 2, 1), half_life_days=365)
    assert ratings is not None
    assert ratings.attack[ratings.index("T9")] > ratings.attack[ratings.index("T0")]
    m = ratings.score_matrix("T9", "T0")
    assert math.isclose(m.sum(), 1.0, abs_tol=1e-9)
    assert prob_from_matrix("1x2:1", m)[0] > 0.6


# ---------- parse + legs ----------
def _payload(book, prices_by_market, fid="F1", start="2026-11-07T15:00:00.000Z"):
    markets = {mid: {"marketActive": True,
                     "outcomes": {oid: {"players": {"0": {"active": True, "price": p}}} for oid, p in outs.items()}}
               for mid, outs in prices_by_market.items()}
    return [{"fixtureId": fid, "tournamentId": 17, "startTime": start, "participant1Id": 1, "participant2Id": 2,
             "statusId": 0, "bookmakerOdds": {book: {"bookmakerIsActive": True, "markets": markets}}}]


def test_legs_from_sharp_and_soft():
    idx = {}
    add_payload(idx, _payload("pinnacle", {"101": {"101": 1.40, "102": 4.8, "103": 8.0},
                                            "108": {"108": 1.25, "109": 4.0}}))
    add_payload(idx, _payload("bet365", {"101": {"101": 1.44, "102": 4.5, "103": 7.5},
                                          "101902": {"101902": 1.10, "101903": 1.25, "101904": 2.8},
                                          "108": {"108": 1.22, "109": 3.75}}))
    fx = {"id": "F1", "home": "Home FC", "away": "Away FC"}
    settings = {"devig_method": "power", "legs": {"min_price": 1.02, "max_price": 1.6, "min_fair_prob": 0.55,
                                                  "markets": ["win", "double_chance", "over_1_5"]}}
    legs = {l["key"]: l for l in build_legs(fx, idx["F1"]["books"], "pinnacle", ["bet365"], settings)}
    assert "1x2:1" in legs and legs["1x2:1"]["source"] == "sharp"
    assert legs["dc:1X"]["source"] == "sharp-derived"
    assert legs["1x2:1"]["best_edge"] > 0          # 1.44 vs fair ~1.41
    assert legs["ou:1.5:over"]["best_edge"] < 0    # 1.22 vs fair ~1.27


def test_dnb_is_unconditional():
    sharp = {"101": {"101": 1.80, "102": 3.6, "103": 4.6}, "10214": {"10214": 1.30, "10215": 3.6}}
    out = sharp_probabilities(sharp, "power")
    pw, pv, src, _ = out["dnb:1"]
    assert 0.2 < pv < 0.35 and pw + pv < 1


# ---------- builder ----------
def _leg(fid, key, price, p, ko):
    return {"id": f"{fid}|{key}", "fixture_id": fid, "key": key, "p_win": p, "p_void": 0.0,
            "prices": {"bet365": price, "skybet": price - 0.01}, "source": "sharp", "model_p": None}


def test_builder_constraints():
    ko = "2026-11-07T15:00:00Z"
    fixtures = {f"F{i}": {"id": f"F{i}", "kickoff": ko} for i in range(8)}
    fixtures["F7"]["kickoff"] = "2026-11-07T20:00:00Z"
    legs = []
    for i in range(8):
        legs.append(_leg(f"F{i}", "dc:1X", 1.16, 0.87, ko))
        legs.append(_leg(f"F{i}", "ou:0.5:over", 1.08, 0.93, ko))
    cfg = {"legs_options": [4, 5], "target_min": 1.85, "target_max": 2.3, "kickoff_spread_hours": 2.5,
           "leg_min_price": 1.04, "leg_max_price": 1.45, "leg_min_fair_prob": 0.68, "leg_min_edge": -0.05,
           "slip_min_ev": -0.2, "pool_size": 26, "top_per_window": 3}
    slips = builder.build_slips(legs, fixtures, ["bet365", "skybet"], cfg, "Europe/London")
    assert slips
    for s in slips:
        fids = [l.split("|")[0] for l in s["legs"]]
        assert len(fids) == len(set(fids))                 # one leg per match
        assert cfg["target_min"] <= s["odds"] <= cfg["target_max"]
        assert "F7" not in fids                            # 20:00 is outside the 15:00 window
        assert s["n_legs"] in (4, 5)


# ---------- budget ----------
def test_budget_allowance_and_choice():
    from engine.budget import allowance, choose
    cfg = {"reserve": 15, "max_calls_per_run": 16,
           "weekday_weights": {"Mon": 0.5, "Tue": 1, "Wed": 1, "Thu": 0.5, "Fri": 1, "Sat": 3, "Sun": 1.5}}
    sat = allowance({"remaining": 240}, datetime(2026, 11, 7, tzinfo=timezone.utc), cfg)
    mon = allowance({"remaining": 240}, datetime(2026, 11, 9, tzinfo=timezone.utc), cfg)
    assert sat["allowance"] > mon["allowance"] >= 3
    assert allowance({"remaining": 16}, datetime(2026, 11, 9, tzinfo=timezone.utc), cfg)["allowance"] <= 1
    assert choose(15, 6, ["bet365", "skybet"]) == (["bet365", "skybet"], 5)
    assert choose(4, 6, ["bet365", "skybet"]) == (["bet365"], 2)
    assert choose(1, 6, ["bet365"]) == ([], 0)


# ---------- settlement ----------
class FakeFD:
    def __init__(self, scores):
        self.scores = scores

    def find_result(self, div, home, away, kickoff):
        return self.scores.get((home, away))


def test_publish_and_settle():
    now = datetime(2026, 11, 7, 8, tzinfo=timezone.utc)
    fixtures = {f"F{i}": {"id": f"F{i}", "home": f"H{i}", "away": f"A{i}", "league": "L", "kickoff": "2026-11-07T15:00:00Z",
                          "fd": {"div": "E0", "home": f"H{i}", "away": f"A{i}"}} for i in range(4)}
    legs = {f"F{i}|1x2:1": {"id": f"F{i}|1x2:1", "fixture_id": f"F{i}", "key": "1x2:1", "label": "x",
                             "best_price": 1.2, "p_win": 0.8, "p_void": 0.0} for i in range(4)}
    slip = {"id": "s1", "start": "2026-11-07T15:00:00Z", "label": "Sat 15:00", "book": "bet365", "odds": 2.07,
            "hit_p": 0.41, "ev": -0.15, "legs": list(legs), "prices": {k: 1.2 for k in legs}}
    hist = settle.empty_history()
    settle.publish(hist, [slip], legs, fixtures, now)
    assert hist["slips"][0]["status"] == "pending"
    later = now + timedelta(days=1)
    settle.settle(hist, FakeFD({(f"H{i}", f"A{i}"): (2, 0) for i in range(4)}), later)
    assert hist["slips"][0]["status"] == "won"
    assert math.isclose(hist["slips"][0]["profit_per_10"], round(10 * (1.2 ** 4 - 1), 2))


# ---------- pools ----------
def test_pools_shape_and_filters():
    from engine.pools import build_pools
    fixtures = {f"F{i}": {"id": f"F{i}", "home": f"H{i}", "away": f"A{i}", "league": "L",
                          "kickoff": "2026-11-07T15:00:00Z"} for i in range(3)}
    fixtures["F2"]["kickoff"] = "2026-11-07T20:00:00Z"
    legs = []
    for i in range(3):
        legs.append({"id": f"F{i}|dc:1X", "fixture_id": f"F{i}", "key": "dc:1X", "label": "x", "market": "Double chance",
                     "p_win": 0.85, "p_void": 0.0, "source": "sharp", "prices": {"bet365": 1.15, "betfred": 1.9}})
    settings = {"timezone": "Europe/London", "slips": {"kickoff_spread_hours": 2.5},
                "pools": {"min_price": 1.02, "max_price": 1.5, "min_fair_prob": 0.6, "min_fixtures": 2}}
    w = build_pools(legs, fixtures, ["bet365", "betfred"], settings)
    assert [x["id"] for x in w] == ["2026-11-07T15:00:00Z"]          # 20:00 alone has too few matches
    assert [b["bookie"] for b in w[0]["bookies"]] == ["bet365"]       # betfred price 1.9 is out of range
    leg = w[0]["bookies"][0]["fixtures"][0]["legs"][0]
    assert set(leg) >= {"leg_id", "label", "market_type", "price", "fair_p", "edge", "fair_source"}
    assert abs(leg["edge"] - (1.15 * 0.85 - 1)) < 1e-4


# ---------- round 2: slip shape and reel codes ----------
def test_band_fit_shape():
    assert builder.band_fit(1.20) == 1.0 and builder.band_fit(1.17) == 1.0 and builder.band_fit(1.33) == 1.0
    assert math.isclose(builder.band_fit(1.11), 0.3) and math.isclose(builder.band_fit(1.42), 0.3)
    assert builder.band_fit(1.44) == 0.1 and builder.band_fit(1.04) == 0.1
    assert 0.3 < builder.band_fit(1.37) < 1.0


def test_short_codes_and_clashes():
    from engine.names import assign_short_codes, short_code
    assert short_code("Manchester United FC") == "MUN" and short_code("Samsunspor") == "SAM"
    fx = {"a": {"home": "Bristol City", "away": "Hull City", "kickoff": "2026-11-07T15:00:00Z"},
          "b": {"home": "Bristol Rovers", "away": "Barnet", "kickoff": "2026-11-07T15:00:00Z"},
          "c": {"home": "Barnsley", "away": "Bradford City", "kickoff": "2026-11-07T15:00:00Z"}}
    assign_short_codes(fx)
    assert fx["a"]["home_short"] == "BRC" and fx["b"]["home_short"] == "BRR"
    assert fx["b"]["away_short"] != fx["c"]["home_short"]  # Barnet v Barnsley both BAR -> told apart


# ---------- round 5: the record must not get stuck, and edges are believed with care ----------
def test_one_stuck_slip_does_not_block_the_rest():
    """A slip with a leg that never gets a result used to swap the scores lookup for a list,
    so every later slip and every tracked leg went unsettled (21 of 26 slips on 9 Nov 2026)."""
    now = datetime(2026, 11, 7, 8, tzinfo=timezone.utc)
    fixtures = {f"F{i}": {"id": f"F{i}", "home": f"H{i}", "away": f"A{i}", "league": "L",
                          "kickoff": "2026-11-07T15:00:00Z", "fd": None} for i in range(6)}
    legs = {f"F{i}|1x2:1": {"id": f"F{i}|1x2:1", "fixture_id": f"F{i}", "key": "1x2:1", "label": "x", "source": "sharp",
                             "best_price": 1.2, "p_win": 0.8, "p_void": 0.0} for i in range(6)}
    ids = list(legs)
    # One published slip per kick-off time, so give each its own.
    mk = lambda sid, lids, hh: {"id": sid, "start": f"2026-11-07T{hh}:00:00Z", "label": "Sat", "book": "bet365", "odds": 1.44,
                                "hit_p": 0.64, "ev": -0.08, "legs": lids, "prices": {k: 1.2 for k in lids}}
    hist = settle.empty_history()
    settle.publish(hist, [mk("stuck", ids[0:2], 12), mk("fine", ids[2:4], 13), mk("lost", ids[4:6], 14)], legs, fixtures, now)
    settle.track_legs(hist, legs.values(), fixtures, now)
    results = {"F1": (1, 0), "F2": (2, 0), "F3": (1, 0), "F4": (0, 1), "F5": (3, 1)}   # no score for F0
    settle.settle(hist, None, now + timedelta(days=1), results=results)
    status = {s["slip_id"]: s["status"] for s in hist["slips"]}
    assert status == {"stuck": "pending", "fine": "won", "lost": "lost"}
    assert sum(b["n"] for b in hist["calibration"].values()) == 5      # every leg with a score is counted
    assert set(hist["legs_pending"]) == {"F0|1x2:1"}
    ev = hist["evidence"]
    assert ev["source"]["sharp"]["n"] == 5 and ev["source"]["sharp"]["wins"] == 4
    assert ev["market"]["1x2"]["n"] == 5
    assert ev["edge"]["poor"]["n"] == 5                                 # 0.8 x 1.2 - 1 = -4%
    assert math.isclose(ev["edge"]["poor"]["return_sum"], 4 * 0.2 - 1, abs_tol=1e-6)
    assert settle.public_history(hist, "x")["evidence"] == ev


def test_trust_shrinks_only_positive_edges():
    from engine.trust import believed, believed_edge
    assert believed_edge(-0.04, "model") == -0.04                       # a bad price is never flattered
    assert math.isclose(believed_edge(0.02, "sharp"), 0.016)            # 0.8 x 2%
    assert believed_edge(0.15, "model") == 0                             # the goals model can't create an edge
    assert math.isclose(believed_edge(0.15, "consensus"), 0.4 * (0.03 + 0.25 * 0.12))
    assert believed_edge(0.15, "model") < believed_edge(0.04, "sharp")  # a modest Pinnacle edge beats a big model one
    value, p = believed(1.25, 0.84, 0.0, "model")                       # claims +5%
    assert math.isclose(value, 1 + believed_edge(0.05, "model")) and math.isclose(1.25 * p, value)
    assert believed(1.2, 0.8, 0.0, "sharp") == (1.2 * 0.8, 0.8)


def test_builder_ranks_by_believed_edge():
    """Two ways to make the same slip shape: Pinnacle-backed legs at +2%, or model-only legs claiming +6%.
    Raw EV prefers the model's; after trust the Pinnacle-backed slip ranks first."""
    ko = "2026-11-07T15:00:00Z"
    fixtures = {f"F{i}": {"id": f"F{i}", "kickoff": ko} for i in range(8)}
    legs = []
    for i in range(4):
        legs.append({**_leg(f"F{i}", "dc:1X", 1.2, 1.02 / 1.2, ko), "source": "sharp"})
    for i in range(4, 8):
        legs.append({**_leg(f"F{i}", "ou:4.5:under", 1.2, 1.06 / 1.2, ko), "source": "model"})
    cfg = {"legs_options": [4], "target_min": 1.85, "target_max": 2.3, "kickoff_spread_hours": 2.5,
           "leg_min_price": 1.04, "leg_max_price": 1.45, "leg_min_fair_prob": 0.68, "leg_min_edge": -0.05,
           "slip_min_ev": -0.2, "pool_size": 26, "top_per_window": 1}
    best = builder.build_slips(legs, fixtures, ["bet365"], cfg, "Europe/London")[0]
    assert all(l.endswith("dc:1X") for l in best["legs"])
    assert best["ev_trust"] < best["ev"]
    assert math.isclose(best["ev_trust"], (1 + 0.8 * 0.02) ** 4 - 1, abs_tol=1e-4)


def test_fetch_days_follow_the_weights():
    from engine.budget import fetch_days
    assert fetch_days({"weekday_weights": {"Mon": 0, "Tue": 1, "Wed": 0, "Thu": 1, "Fri": 1.15, "Sat": 1.9, "Sun": 1.9}}) == ["Tue", "Thu", "Fri", "Sat", "Sun"]
    assert len(fetch_days({})) == 7      # no weights set = every day
