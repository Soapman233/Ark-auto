"""Offline projection of a pre-action Alliance fixture into the desktop decision space.

No rollouts, outcomes or labels are accepted as features. In particular a new
choice must never inherit a win, score or loss from the original trajectory.
"""
from copy import deepcopy
from math import isfinite


def fields(d, keys):
    return {k: deepcopy(d[k]) for k in keys.split() if k in d}


def cards(items):
    return [fields(p, "id kind price sold frozen") if p else None for p in items]


def project(fixture, style):
    """Consume a seat-local screen export and local counters before acting."""
    source = fixture["state"]
    config = fields(source["config"], "modeId difficulty lastRound bossRound hiddenRound")
    match = fields(source["match"], "round stageId bossId hiddenBossId drawnDisabledBonds disabledBonds spRound factions bondChoice sp")
    src = source["self"]
    own = fields(src, "playerId lp funds bandId canReady deployCap deployCount personalChoice nextEnemies "
                      "command commandDrafts pagerSeat deployField deployTiles bounties")
    kw = fixture["kw"]
    phase, rnd, left = kw["phase"], match["round"], fixture["left"]
    if (config["modeId"] != "mode_multi_abyss" or own["bandId"] != "band_bonus"
            or style["status"] != "rules" or phase not in ("econ", "offer")
            or type(rnd) is not int or not 2 <= rnd <= 15
            or type(left) not in (int, float) or not isfinite(left) or not 0 < left <= 215
            or type(fixture["biased"]) is not bool):
        raise ValueError("Expected a timed abyss Alliance decision")
    for area in ("board", "hand", "temp"):
        own[area] = [fields(p, "uid kind id items row col dir ownerUid boughtRound") if p else None
                     for p in src[area]]
        for p in own[area]:
            if p and "boughtRound" in p and (type(p["boughtRound"]) is not int or not 1 <= p["boughtRound"] <= rnd):
                raise ValueError("Invalid prior purchase round")
    own["bonds"] = [fields(b, "bondId count active tier layers") for b in src["bonds"] if b]
    raw = src["shop"]
    shop = fields(raw, "level maxLevel upgradePrice refreshPrice freeRefreshes rewardPhase frozen")
    own["shop"] = shop
    if phase == "offer":
        slots = cards(raw["rewardOffer"]["slots"])
        if not 1 <= len(slots) <= 6 or not any(slots) or not shop.get("rewardPhase"):
            raise ValueError("Invalid visible reward")
        shop.update(slots=[], rewardPending=True, rewardOffer={"slots": slots + [None] * (6-len(slots))})
    else:
        if raw.get("rewardOffer") or raw.get("rewardPhase"):
            raise ValueError("Covered shop cannot be used for economy")
        shop.update(slots=cards(raw["slots"]), rewardOffer=None)
    visible = {p["id"] for area in (own["board"], own["temp"], own["hand"], shop["slots"],
               (shop["rewardOffer"] or {}).get("slots", [])) for p in area if p}
    diy = {k: fields(v, "charId skillIndex uniEquipId") for k,v in src.get("diy", {}).items() if k in visible}
    if diy:
        own["diy"] = diy
    available = left - (26 if rnd in (config["bossRound"], config["hiddenRound"]) else 12)
    plan = dict(plan="alliance-13", style=fields(style, "id status commander core main"),
                available=available, biased=fixture["biased"], sold=list(fixture["sold"]))
    return dict(state=dict(config=config, match=match, self=own),
                phase=phase, stats=fields(kw["stats"], "refreshes buys sells steps"),
                fielded=sorted(set(kw["fielded"])), benched=sorted(set(kw["benched"])),
                frozen=kw["frozen"], jointCandidateGuard=phase=="econ",
                squad10=plan if available >= 5 and own["lp"] >= 8 else None)


def evaluate(sidecar, checkpoint, fixture, style, schema, model):
    """One dedicated desktop Node process per checkpoint. Return inputs, never a target."""
    from harness.sidecar import Sidecar
    request = project(fixture, style)
    # Obtain the hook's raw candidates before DesktopSidecar attaches live task state.
    result = Sidecar.request(sidecar, "alphaArk", path=str(checkpoint), **request)
    q = result.get("squadProposal")
    base = dict(action=result["action"], count=result["count"], score=None,
                alternative=None, modelInputs=None, wouldChange=False)
    if not q or "skip" in q:
        return dict(base, reason=(q or {}).get("skip", "unavailable"))
    features = dict(zip(schema, q["x"], strict=True))
    if model["schema"] != [n for n in schema if n != "gap"]:
        raise ValueError("Alliance input schema changed")
    inputs = [features[name] for name in model["schema"]]
    score = sum(w*x for w,x in zip(model["weights"], inputs, strict=True))
    if not isfinite(score):
        raise ValueError("Invalid score")
    base.update(alternative=q["action"], modelInputs=inputs, score=score,
                wouldChange=score > model["threshold"], name=q["name"], kind=q["kind"])
    return base
