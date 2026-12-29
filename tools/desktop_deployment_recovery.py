"""Continue one joint round after a provably unsent hand deployment.

Runs outside the failed live router. It cannot retry the deployment, update
the roster from a failed command, or authorize a second Ready attempt.
"""
from copy import deepcopy
from math import ceil, isfinite
import re
from time import perf_counter, sleep

from desktop_core_guard import _ready_proof
from desktop_move_guard import is_unsent
from desktop_recovery import _eligible, _frame, _MIN_READY, _remaining, ready_context
from desktop_resolution import ensure_clear


def _same_round(live, error, key):
    state=live.state
    if (not is_unsent(live,error) or not live.a.multi or live.clock is None or not _eligible(live)
            or (state.game,state.round)!=key or live.backend.turn!=key
            or live.req.get("modeId")!=state.mode_id or live.gd.mode_id!=state.mode_id
            or live.req.get("mode")!="joint" or live.facts.get("multi") is not True
            or state.round in (live.gd.boss_round,live.gd.hidden_round)
            or set(state.dirty_areas)!={"hand","board"} or state.end_round is not None
            or state.layout_step is not None or state.layout_before is not None
            or live.facts.get("holdingsApplied") is not True
            or any(live.facts.get(k) for k in ("mimic","upgradePending","levelPreview","ending"))
            or getattr(live.tasker.screen_recognizers,"pending_facing",None)
            or getattr(live.tasker.screen_recognizers,"desktop_unsent_ready",None) is not None
            or getattr(live.tasker.screen_recognizers,"desktop_move",None)
            or getattr(live,"facing_pending",False) or getattr(live,"_shop_rescan",None)
            or getattr(live,"_desktop_first_prep",None) or getattr(live,"pending_trial",None)
            or getattr(getattr(live,"trial",None),"active",False)
            or getattr(live,"_ready_attempt",None)==key):
        return False
    p=error.proof
    for view in (live.observed,live.model_state):
        own=view["self"]
        if (view["config"]["modeId"]!=state.mode_id or view["match"]["round"]!=state.round
                or view["match"]["stageId"]!=state.stage_id or own.get("canReady") is not True
                or own["deployCount"]!=p["count"] or own["deployCap"]!=p["cap"]
                or own.get("bandId") not in (None,state.band_id)
                or any(own["shop"].get(k) for k in ("rewardOffer","rewardPhase","rewardPending","levelPreview"))
                or any(own.get(k)!=live.observed["self"].get(k) for k in ("funds","lp"))):
            return False
    ensure_clear(live)
    return True


def _carry_deadline(live,error,key,guard):
    """Retain time spent in recognition and unwinding the passive deployment."""
    stamp=getattr(error,"_preflight_clock",None)
    if type(stamp) is not tuple or len(stamp)!=6:
        return False
    owner,issued,state,turn,first,end=stamp
    if owner is not live or issued is not error or state is not live.state or turn!=key:
        return False
    guard()
    current=live.prep_deadline()
    now=perf_counter()
    if (not all(type(v) in (int,float) and isfinite(v) for v in (first,end,current,now))
            or first>now or min(end,current)<=now or state is not live.state
            or not _same_round(live,error,key)):
        return False
    if end<current:
        live.start_prep_timer(key[1],first,end-first)
    # start_prep_timer may save a checkpoint. Require the original round
    # and read back the tighter clock before either recovery capture.
    guard()
    after=live.prep_deadline()
    return (state is live.state and type(after) in (int,float) and isfinite(after)
            and after<=min(current,end) and _same_round(live,error,key))


def _verify_pair(live, error, key, guard, checks):
    start=perf_counter()
    previous=error.proof["noInput"]["seconds"]
    last=None
    for index in range(2):
        # Two separate captures even on fast hardware. Never poll until a
        # desired answer appears. A frozen capture is a terminal rejection.
        if index:
            pause=.18-(perf_counter()-start)
            if pause>0:
                if live.stop_event is None:
                    sleep(pause)
                elif live.stop_event.wait(pause):
                    return None
        if not _same_round(live,error,key) or _remaining(live,guard)<=_MIN_READY:
            return None
        at=round((perf_counter()-start)*1000)
        if index and not 150<=at-checks[0]["atMs"]<=4000:
            return None
        last=_frame(live,guard,unsent=True)
        if not last or not _same_round(live,error,key):
            return None
        board=ready_context(live,last)
        snap=live._observation
        seconds,digest=snap.get("prepSeconds"),snap.get("frame")
        elapsed=perf_counter()-start
        if (board["deployed"]!=error.proof["count"] or board["cap"]!=error.proof["cap"]
                or type(seconds) is not int or not _MIN_READY<seconds<=previous
                or not 0<=elapsed<=5 or error.proof["noInput"]["seconds"]-seconds>min(6,ceil(elapsed)+2)
                or not isinstance(digest,str) or not re.fullmatch("[0-9a-f]{64}",digest)
                or index and (checks[0]["frame"]==digest or
                              any(checks[0][k]!=v for k,v in board.items()))):
            return None
        checks.append(dict(board,atMs=at,frame=digest,seconds=seconds))
        previous=seconds
    return last


def recover(live,error,guard):
    if not is_unsent(live,error):
        return False
    state=live.state
    key=(state.game,state.round)
    committed=False
    checks=[]
    try:
        if getattr(live,"_desktop_recovery",None)==key or not _same_round(live,error,key):
            return False
        live._desktop_recovery=key
        if not _carry_deadline(live,error,key,guard) or _remaining(live,guard)<=_MIN_READY+1:
            return False
        view=_verify_pair(live,error,key,guard,checks)
        if not view or _remaining(live,guard)<=_MIN_READY:
            return False
        state.check_prep_time("unsent deployment")
        report=dict(game=key[0],reason="deployment_not_sent",cause=error.reason,
                    command=deepcopy(live.command),commandId=live.row["commandId"],
                    moveProof=deepcopy(error.proof),checks=checks,verifiedBoard=ready_context(live,view),
                    inputReplayed=False,continuation="ready")
        # The original device_action has already persisted hand and board as
        # dirty. Never clear these marks. Force a fresh read next round.
        live.clock.clear_pending()
        live._refresh_base=live._inventory_verified=live._collapsed=None
        live.reader.preparation_frame=(None,None)
        live._shop_open=False
        live.save()
        guard()
        if not _same_round(live,error,key):
            return False
        left=_remaining(live,guard)
        if left<=_MIN_READY or left>checks[-1]["seconds"]+.1:
            return False
        session=live.tasker.screen_recognizers
        session.desktop_unsent_ready=dict(checks[-1])
        try:
            receipt=live.ready_battle(view)
        finally:
            session.desktop_unsent_ready=None
        if ((state.game,state.round)!=key or getattr(live,"_ready_attempt",None)!=key
                or not _ready_proof(receipt,dict(mode=state.mode_id,round=key[1]))):
            raise RuntimeError("保留已部署阵容后没有本回合的就绪回执，不再尝试")
        proof=receipt["readyProof"]
        seconds=proof.get("hudSeconds")
        if (proof.get("modeId")!=state.mode_id or not isinstance(seconds,list) or len(seconds)!=2
                or not all(type(v) is int for v in seconds)
                or not 3<seconds[1]<=seconds[0]<=checks[-1]["seconds"]
                or type(proof.get("clickBudgetMs")) is not int or proof["clickBudgetMs"]<=3000):
            raise RuntimeError("保留阵容就绪的模式或计时回执无效，已停止接管")
        report["ready"]=receipt
        live.log(dict(screen="preparation",decision="prep recovery",round=key[1],
                      timeLeftSec=round(left,3),result=report))
        committed=True
        live.facts["screen"]="battle"
        guard()
        live.io_battle()
        return True
    finally:
        # Even when Ready has a separate failure record, preserve the original
        # rejected deployment and both HUD reads. Never report a move receipt.
        if not committed:
            live.log(dict(decision="deployment unverified",round=key[1],command=live.command,
                          moveProof=error.proof,recoveryChecks=checks,recoveryCause=error.reason,
                          readyRequested=getattr(live,"_ready_attempt",None)==key))
