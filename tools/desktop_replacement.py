"""Use one of the same inference's legal placements before a timed-out removal."""
from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
from math import isfinite
from time import perf_counter
from types import SimpleNamespace

from desktop_resolution import JointClock, ensure_clear

_live = ContextVar("fill_before_removal", default=None)


@contextmanager
def decision(live):
    token = _live.set(live)
    try:
        yield
    finally:
        _live.reset(token)


def _current(live, view):
    from desktop_recovery import _eligible
    s, own, hud = live.state, view["self"], live.observed["self"]
    actual = live.track.to_screen(include_overflow=True)["self"]
    return (_eligible(live) and live.clock.pc is live.guard.pc
            and not live.req.get("alliance13") and not live.req.get("finishLayoutOnly")
            and live.squad10 is None and live.reverse is None
            and live.model_state == view and s.round == s.clock_round == view["match"]["round"]
            and s.stage_id == view["match"]["stageId"] and view["config"]["modeId"] == s.mode_id
            and s.mode_id == live.reader.mode_id_hint == live.gd.mode_id
            and s.band_id == own["bandId"] and live.backend.turn == (s.game, s.round)
            and live.prep_deadline() is not None and not (s.dirty_areas or s.move_history
              or s.layout_step or s.layout_before or s.end_round is not None or s.dirty_rack_slot is not None)
            and not any(getattr(live, name, None) for name in ("facing_pending", "core_conflicts",
                        "_unconfirmed_card", "_shop_rescan", "_shop_refresh", "_shop_field_scan"))
            and not any(live.facts.get(k) for k in ("mimic", "levelPreview", "ending", "upgradePending"))
            and all(seat["canReady"] is True and type(seat["deployCount"]) is int
                    and type(seat["deployCap"]) is int and seat["deployCount"] == own["deployCount"]
                    and seat["deployCap"] == own["deployCap"]
                    and not any(seat["shop"].get(k) for k in ("rewardPhase","rewardPending","rewardOffer","levelPreview"))
                    for seat in (own,hud))
            and own["deployCount"] == live.track.deployed_chess_count()
            and all(own[k] == actual[k] for k in ("board","hand","temp")))


def prepare(sc, view, options):
    live = _live.get()
    if live is None:
        return None
    _live.set(None)
    try:
        own, s, backend = view["self"], live.state, live.backend
        if (not isinstance(live.clock, JointClock) or not live.a.multi or live.sc is not sc
                or live.squad10 is not None or live.req.get("alliance13") or live.req.get("finishLayoutOnly")
                or s.round in (live.gd.boss_round, live.gd.hidden_round) or own["deployField"] != "normal"
                or not 0 < own["deployCount"] < own["deployCap"] <= 12 or len(own["hand"]) != 10
                or not any(p and p.get("kind") == "chess" for p in own["hand"])
                or options.get("stats") != dict(backend.counts, steps=s.actions)
                or options.get("fielded") != sorted(backend.fielded)
                or options.get("benched") != sorted(backend.benched)
                or options.get("frozen") is not bool(s.freezes) or not _current(live,view)):
            return None
    except (KeyError, TypeError, AttributeError, ValueError):
        return None
    ensure_clear(live)
    live.guard.check()
    return SimpleNamespace(live=live, view=deepcopy(view), deadline=live.prep_deadline(),
                           seq=sc.seq+1, sc=sc, turn=backend.turn, counts=backend.counts.copy(),
                           benched=set(backend.benched), fielded=set(backend.fielded))


def _ranking(rows, action, probability, total, detail):
    if not isinstance(rows, list) or not rows or len(rows) != detail["fields"]:
        return False
    prev = -1
    seen = set()
    for row in rows:
        i, p, act = row["i"], row["p"], row["act"]
        if (type(i) is not int or not prev < i < total or i == detail["originalIndex"]
                or type(p) not in (float,int) or not 0 <= p <= detail["originalProbability"]
                or act["kind"] != "field" or type(act["uid"]) is not int or act["uid"] in seen):
            return False
        prev = i
        seen.add(act["uid"])
    selected = max(rows, key=lambda r:r["p"])
    return (sum(row["p"] for row in rows) + detail["originalProbability"] <= 1.000000001
            and selected == dict(i=detail["selectedIndex"], act=action, p=probability))


def valid_record(row, device):
    """Reconcile one fallback against the recorded hand, target and budget."""
    from desktop_shop_field import field_candidate
    try:
        result, own = row["alphaArk"], row["state"]["self"]
        detail, action = result["fillBeforeRemoval"], result["action"]
        original, window = detail["original"], detail["window"]
        uid, pos = action["uid"], action["to"]
        issued = row["command"]
        if issued == {"name":"ready"} and row.get("decisionSource") == "clock":
            issued = row["proposedCommand"]
        seconds, move = detail["leftSec"], detail["moveSec"]
        alt = dict(detail, action=action, probability=result["probability"])
        field_candidate(SimpleNamespace(benched=set(),fielded=set()),own,
                        dict(result,probability=detail["originalProbability"]),alt)
        return (row["decision"] == "prep" and row["round"] == row["state"]["match"]["round"]
                and result["ok"] is True and row.get("commandId") and own["deployField"] == "normal"
                and type(seconds) in (int,float) and isfinite(seconds)
                and type(move) in (int,float) and move >= (17.2 if device=="pc" else 16.5)
                and move + 1 <= seconds <= window["reserveSec"] and 0 < row["timeLeftSec"] <= seconds+.006
                and window["count"] == own["deployCount"] < own["deployCap"] == window["cap"]
                and window["source"] == original["kind"] in ("bench","sell") and window["spare"] is True
                and type(original["uid"]) is int and original["uid"] == window["uid"]
                and any(p and p["kind"] == "chess" and p["uid"] == original["uid"] for p in own["board"])
                and sum(bool(p and p["kind"] == "chess" and p["uid"] == uid) for p in own["hand"]) == 1
                and not any(p and (p["row"],p["col"]) == (pos["row"],pos["col"]) for p in own["board"])
                and issued == dict(name="move",uid=uid,to=pos,dir="RIGHT")
                and _ranking(detail["index"],action,result["probability"],result["count"],detail))
    except (KeyError, TypeError, AttributeError, RuntimeError, ValueError, OverflowError):
        return False


def choose(plan, view, result):
    from harness.adapters.alpha import decode
    from desktop_shop_field import field_candidate, field_source
    alt = result.pop("fieldBackup")
    if not plan or not isinstance(alt, dict):
        raise RuntimeError("备选补位缺少整备记录")
    live = plan.live
    live.guard.check()
    ensure_clear(live)
    backend, original = live.backend, result["action"]
    if (live.sc is not plan.sc or plan.seq != plan.sc.seq or result.get("id") != plan.seq
            or result.get("ok") is not True or plan.view != view or not _current(live,view)
            or plan.turn != backend.turn or plan.counts != backend.counts
            or backend.fielded != plan.fielded or backend.benched != plan.benched
            or original.get("kind") not in ("bench","sell") or live.squad10 is not None
            or any(k in result for k in ("squad10","openingGuard","candidateGuard","shopField"))):
        raise RuntimeError("补位候选与原始决策不符")
    deadline, _ = live._joint_ready_bounds()
    if deadline != plan.deadline:
        raise RuntimeError("补位时限已变化")
    own = view["self"]
    seconds = deadline - perf_counter()
    def preview(action):
        _, cmd = decode(action, own)
        clock = deepcopy(live.clock)
        limit = clock.reserve(cmd, seconds, rnd=live.state.round, boss=False, view=view, track=live.track)
        return limit, clock.last_replacement
    limit, window = preview(original)
    if not window or not window["spare"] or seconds > limit:
        return result
    candidate = field_candidate(plan, own, result, alt)
    if not _ranking(alt.get("index"),candidate,alt["probability"],result["count"],
                    dict(alt,originalProbability=result["probability"])):
        raise RuntimeError("备选补位与本次部署候选排序不一致")
    field_source(live, own, candidate["uid"], candidate["to"])
    cost, _ = preview(candidate)
    live.guard.check()
    left = deadline - perf_counter()
    if not cost + 1 < left <= limit or live.prep_deadline() != deadline:
        return result
    detail = dict(original=original, originalProbability=result["probability"], leftSec=round(left, 4),
                  originalIndex=alt["originalIndex"], selectedIndex=alt["selectedIndex"], fields=alt["fields"],
                  moveSec=cost, window=window, index=alt["index"])
    return dict(result, action=candidate, probability=alt["probability"], fillBeforeRemoval=detail)
