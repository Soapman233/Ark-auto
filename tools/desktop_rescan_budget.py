"""Time left before a recovery that needs board, hand and rack together."""

from math import isfinite


def full_window(live):
    """Return the scan allowance plus one Ready reserve. No clock mutations."""
    if live.clock is None:
        return dict(baseSec=0, scanSec=0, readySec=0, reserveSec=0)
    from desktop_joint import scan_window

    rnd = live.state.round
    boss = rnd in (live.gd.boss_round, live.gd.hidden_round)
    ready = live.clock.layout_reserve(0, boss=boss)
    # Full recovery re-verifies the HUD. Most archived mid-round shop reads
    # skip at least one area. Keep the 30 s floor and the larger platform
    # opening allowance, without reusing the price of partial refreshes.
    opening = scan_window(True, rnd, getattr(live.clock, "pc", False),
                          getattr(live.state, "mode_id", None), ())
    base = max(30, opening["baseSec"])
    estimate = getattr(live.clock, "recovery_reserve", None)
    # This estimate already includes Ready and learns only from complete
    # reads. Never clip a known slow session to the optional scan cap.
    learned = estimate(boss=boss) if estimate else 0
    if type(learned) not in (int, float) or not isfinite(learned):
        raise ValueError("无法核实完整重读时间")
    reserve = max(base + ready, learned)
    return dict(baseSec=base, scanSec=round(reserve - ready, 3),
                readySec=ready, reserveSec=reserve)


def full_budget(live):
    return full_window(live)["reserveSec"]
