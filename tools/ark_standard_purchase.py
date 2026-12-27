"""Offline exposure to first paid proposals in the standard four-seat simulator.

Input is a registered pre-action projection. This diagnostic does not score
actions or load a network. The live previous-Ready and dynamic-clock checks
cannot be recovered from this projection. Keep them explicitly unverified.
"""
from math import isfinite

if __package__:
    from . import ark_branch_audit as audit, ark_purchase_features as cards
else:
    import ark_branch_audit as audit, ark_purchase_features as cards

BAND = "band_jesica"
# Required secondary alliances only. Optional support must not exclude a style.
BRIDGE = dict(xiexu="kjeragShip", sargon="swiftShip", precision="siracusaShip",
              ursus="kjeragShip", assist="skillfulShip", iberia="arcaneShip")
CONFIG = dict(modeId=audit.STANDARD, difficulty="FUNNY", lastRound=14, bossRound=14, hiddenRound=None)
DELTAS = ("delta_pair", "delta_merge", "delta_new_core", "delta_new_core_full")


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def _inspect(style, pre, styles, catalog):
    check(set(pre)=={"round","proposal","name","boss","action","original","fixture"}, "non-projected event")
    fixture=pre["fixture"]
    check(set(fixture)=={"left","state","priorLp"}, "non-projected fixture")
    state=fixture["state"]
    check(audit._same(state, audit._view(state)) and audit._same(state["config"], CONFIG), "wrong projection")
    me=state["self"]
    check(me["playerId"]=="ai_0" and me["bandId"]==BAND, "wrong commander or seat")
    turn=pre["round"]
    check(type(turn) is int and 1<=turn<=14 and pre["boss"] is (turn==14), "round or boss")
    previous=fixture["priorLp"]
    check((previous is None if turn==1 else type(previous) is int and previous>0)
          and type(me["lp"]) is int and me["lp"]>0, "life")
    left=fixture["left"]
    minimum=(26 if turn==14 else 12)+audit._COST["buy"]
    check(type(left) in (int,float) and isfinite(left) and minimum<=left<=audit._PREP[turn]-audit._OBSERVE+1e-9,
          "simulated time budget")
    for action in (pre["action"],pre["original"]):
        check(set(action)==({"kind","idx"} if action["kind"]=="buy" else {"kind"}), "non-projected action")
    plan=styles[style]
    disabled=set(state["match"]["disabledBonds"])
    mandatory={plan["main"]}
    if style in BRIDGE:
        mandatory.add(BRIDGE[style])
    if style=="victoria":
        mandatory.update(("steadShip","skillfulShip"))
        check(not {"swiftShip","arcaneShip"}<=disabled, "both optional alliances inactive")
    check(not mandatory.intersection(disabled), "unavailable formation")
    check(state["match"]["stageId"]=="act3autochess_m01", "wrong map")
    features=cards.feature(style,pre,styles=styles,catalog=catalog)
    paired={k:features[k] for k in DELTAS}
    check(all(x in (-1.,0.,1.) for x in paired.values()), "unresolved paired feature")
    profile=style=="leithanien" and plan["commander"]==BAND and plan["main"]=="lethaniaShip"
    return dict(round=turn, budgetAboveMinimum=round(left-minimum,3), differences=paired,
                squadProfileAndRound=profile and turn>=10, liveEligibilityVerified=False)


def inspect(style, pre, *, styles=None, catalog=None):
    """Inspect a pre-only record after the upstream opening and pool checks."""
    try:
        return _inspect(style,pre,cards._styles() if styles is None else styles,catalog)
    except (KeyError, IndexError, TypeError, AttributeError, OverflowError) as exc:
        raise ValueError("invalid standard purchase projection") from exc


def coverage(reg, rows, *, styles=None, catalog=None):
    """Link every registered runnable block in order, including no-trigger rows."""
    try:
        check(reg["developmentOnly"] is True and reg["train"] is False and reg["deploy"] is False
              and reg["scored"] is False and reg["mode"]==audit.STANDARD and reg["band"]==BAND
              and reg["version"]=="act3autochess@V3_1_1" and reg["hiddenRound"] is None, "not standard development")
        width=reg["width"]
        check(type(width) is int and width>0 and reg["runnable"], "empty registration")
        results=[]
        starts=[]
        for job,row in zip(reg["runnable"],rows,strict=True):
            start,seed=job["start"],row["seed"]
            check(set(row)=={"style","seed","pre"} and job["style"]==row["style"]
                  and job["split"]==reg["split"] and type(seed) is int and type(start) is int
                  and start<=seed<start+width and all(abs(s-start)>=width for s in starts), "wrong allocation")
            starts.append(start)
            values=None if row["pre"] is None else inspect(row["style"],row["pre"],styles=styles,catalog=catalog)
            results.append(dict(style=row["style"],firstPaid=values))
        active=[r["firstPaid"] for r in results if r["firstPaid"] is not None]
        return dict(openings=len(results), firstPaid=len(active), noTrigger=len(results)-len(active),
                    squadProfileAndRound=sum(x["squadProfileAndRound"] for x in active),
                    liveEligibilityVerified=False, scored=False, rows=results)
    except (KeyError, IndexError, TypeError, AttributeError, OverflowError) as exc:
        raise ValueError("invalid standard development batch") from exc
