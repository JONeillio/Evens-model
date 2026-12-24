"""How much of a claimed edge to believe.

A leg's "edge" is our fair chance times the bookie's price, minus 1. The first
weekend's results (7-9 Nov 2026, 2,148 settled legs) showed claimed edges above
zero did not turn up at face value: 22 legs claiming +13% on average returned
about +2%, and 42 claiming +1% to +5% returned about -5%. A big claimed edge is
more often a stale price or news we don't have than a gift.

So before ranking or showing a slip, a positive edge is shrunk:
  believed = trust(source) x (edge up to `soft_cap` + `beyond_cap` x the rest)
Edges at or below zero are left alone (a bad price is never flattered).
`trust` depends on where the fair chance came from: Pinnacle with the margin
taken out is the most reliable, our own model alone the least.

Since 24 Dec 2026 each kind of bet ("Football goals", "NHL winner") must also earn its trust:
engine/learn.py checks whether our chance beats Bet365's own price on finished games. A kind of
bet that hasn't been checked, or fails, gets level 0: its claimed edge counts for nothing.

The app mirrors this in docs/app.js (believed()); the numbers live in
config/settings.json `trust` and are published in latest.json so the two agree.
"""
from __future__ import annotations

DEFAULT = {
    "sharp": 0.8, "sharp-derived": 0.7, "exchange": 0.6, "sharp+model": 0.5, "consensus": 0.4,
    "market+model": 0.4, "model": 0.0, "own": 0.0, "other": 0.25,
    "soft_cap": 0.03, "beyond_cap": 0.25,
}


def believed_edge(edge: float, source: str | None, cfg: dict | None = None, level: float | None = None) -> float:
    cfg = {**DEFAULT, **(cfg or {})}
    if edge <= 0:
        return edge
    t = cfg.get(source or "other", cfg["other"])
    if level is not None:  # what this kind of bet has earned (engine/learn.py): never raises the source's trust
        t = min(t, level)
    cap = cfg["soft_cap"]
    return t * (min(edge, cap) + cfg["beyond_cap"] * max(0.0, edge - cap))


def believed(price: float, p_win: float, p_void: float, source: str | None, cfg: dict | None = None, level: float | None = None):
    """(value, p_win) after trust: value = price x p_win + p_void, the leg's factor in a slip's EV."""
    value = price * p_win + p_void
    eh = believed_edge(value - 1, source, cfg, level)
    return 1 + eh, p_win - (value - 1 - eh) / price
