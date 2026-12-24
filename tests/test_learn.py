import random

from engine import learn
from engine.training import compact, darts_winner


def _rows(n, ours_better, seed=1):
    rng, out = random.Random(seed), []
    for g in range(n):
        true = rng.uniform(0.55, 0.9)
        off = min(0.97, max(0.3, true + rng.choice([-1, 1]) * 0.12))
        a, b = (true, off) if ours_better else (off, true)
        won = rng.random() < true
        for _ in range(5):   # five bets on one game are one piece of evidence
            out.append({"g": g, "price": 0.95 / b, "ours": a, "theirs": b, "won": won, "edge": 0.95 / b * a - 1, "clv": 0.01})
    return out


def test_trust_has_to_be_earned():
    assert learn.judge(_rows(600, True))["status"] == "trusted"
    assert learn.judge(_rows(600, False))["status"] == "paper"
    few = learn.judge(_rows(25, True))
    assert few["status"] == "paper" and few["games"] == 25 and few["bets"] == 125


def test_every_bet_we_offer_belongs_to_a_group():
    from engine.catalog import LEG_DEFS
    names = {learn.group_of(d.key) for d in LEG_DEFS}
    assert {"Football goals", "NFL handicap", "NBA total points", "Ice hockey winner", "Darts winner"} <= names
    assert learn.group_of("nfl-prop:rec_yds:00-1:29.5:over") == "NFL player yards"


def test_rows_use_prices_from_the_same_moment():
    g = {"t": 17, "sport": 10, "ko": "2026-12-20T15:00:00Z", "r": [2, 0], "b": {
        "pinnacle": {"108": {"108": [1.3, 1.3, None, 1.25, 1.2], "109": [3.6, 3.6, None, 4.0, 4.6]}},
        "bet365": {"108": {"108": [1.25, 1.25, 1.25, 1.22, 1.18], "109": [3.75, 3.75, 3.75, 4.0, 4.5]}}}}
    r = [x for x in learn.rows_for("F", g) if x["key"] == "ou:1.5:over"][0]
    assert r["price"] == 1.22 and r["won"] and 0.75 < r["ours"] < 0.79     # 3h price missing at Pinnacle: both use 1h
    assert r["clv"] > 0.9 * (r["price"] * 0.79 - 1)


def test_price_history_is_boiled_down():
    s = lambda t, p, a=True: {"createdAt": f"2026-12-20T{t}:00.000Z", "price": p, "active": a}
    pay = {"bookmakers": {"bet365": {"markets": {"108": {"outcomes": {"108": {"players": {"0": [s("05:00", 1.3), s("13:00", 1.25), s("14:30", 1.2), s("14:59", 1.2, False)]}}}}}}}}
    assert compact(pay, "2026-12-20T15:00:00Z") == {"bet365": {"108": {"108": [None, 1.3, 1.3, 1.25, 1.2]}}}


def test_darts_winner_only_when_clear():
    assert darts_winner({"last": {"191": 1.02, "192": 15}}) == [1, 0]
    assert darts_winner({"last": {"191": 1.4, "192": 2.9}}) is None


def test_untested_bets_get_no_edge():
    from engine.trust import believed_edge
    assert believed_edge(0.05, "sharp", None, 0.0) == 0
    assert believed_edge(0.02, "sharp", None, 0.4) == 0.4 * 0.02
    assert believed_edge(-0.02, "sharp", None, 0.0) == -0.02


def test_espn_scores_fill_training_games():
    from engine.training import espn_results
    ev = {"id": "1", "competitions": [{"date": "2026-12-20T00:30Z", "status": {"type": {"state": "post", "name": "STATUS_FINAL"}}, "competitors": [
        {"homeAway": "home", "score": "120", "team": {"displayName": "Boston Celtics"}}, {"homeAway": "away", "score": "99", "team": {"displayName": "Miami Heat"}}]}]}
    data = {"games": {"x": {"t": 132, "sport": 11, "ko": "2026-12-20T00:30:00Z", "h": "Boston Celtics", "a": "Miami Heat", "r": None, "b": {}}}}
    asked = []
    assert espn_results(data, lambda url, params: asked.append(params["dates"]) or {"events": [ev]}) == {132: [1, 1]}
    assert data["games"]["x"]["r"] == [120, 99] and asked == ["20261219"]  # US date
