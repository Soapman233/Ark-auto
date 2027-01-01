"""Bind the first drag from a joint hand to an empty ordinary tile to the current screen.

ArkHarness updates its tracker from the returned receipt. The synchronous
deployment call must finish these checks before that update is permitted.
"""
from functools import wraps
import json
from math import isfinite
import re
from time import perf_counter
import desktop_bench_review as review
from desktop_obstruction import obstruction
from desktop_sale_evidence import _cached

BEFORE = "desktopBeforeDeployment"
AFTER = "desktopAfterDeployment"
AFTER_NODE = "Board.DesktopAfter"
_PASSIVE = ["Board.Deploy","Scene.Navigate","Scene.BoardAccess","Board.Begin",""]
_FOLDED = [*_PASSIVE[:3],"Scene.FoldShop",*_PASSIVE[3:]]
_STAMP = object()


class DeploymentNotSent(RuntimeError):
    """A timed-out, verified preflight. Never a receipt or permission to retry."""


class _ReviewStopped(RuntimeError):
    """A bounded review explicitly refused a drag."""


class _WindowClosed(RuntimeError):
    """Valid clocks no longer leave enough time to start this drag."""


def valid_no_input(proof, command):
    """Validate serialized evidence. Recovery also requires the live binding below."""
    try:
        p, e = proof, proof["noInput"]
        if (set(p) != {"round","modeId","sourceIndex","uid","id","stage","row","col","dir",
                      "count","cap","guarded","gesture","noInput"}
                or p["guarded"] is not False or p["gesture"] is not False
                or not all(type(p[k]) is int for k in ("round","sourceIndex","uid","row","col","count","cap"))
                or not (0 < p["round"] <= 15 and 0 < p["count"] < p["cap"] and 0 <= p["sourceIndex"] < 10
                        and p["uid"] > 0 and min(p["row"],p["col"]) >= 0)
                or not re.fullmatch(r"act3autochess_m[0-9]+",p["stage"])
                or not re.fullmatch(r"chess_char_\w+",p["id"])
                or p["modeId"] not in ("mode_multi_funny","mode_multi_normal","mode_multi_hard","mode_multi_abyss")
                or p["dir"] not in ("UP","DOWN","LEFT","RIGHT")
                or type(e["game"]) is not int or e["game"] < 0
                or set(e)!={"round","count","cap","stage","modeId","uid","game","seconds","commandId","reason","nodes"}
                or type(e["seconds"]) is not int or not 0 < e["seconds"] <= 215
                or not re.fullmatch("[0-9a-f]{32}",e["commandId"])
                or e["nodes"] not in (_PASSIVE,_FOLDED)
                or e["reason"] not in ("source_unresolved","target_unresolved","source_duplicate","source_budget",
                                       "native_budget")
                or (e["reason"] in ("source_duplicate","source_budget")
                    and not review.eligible(p["modeId"],p["id"],p["round"]))):
            return False
        expected = dict(name="move",uid=p["uid"],dir=p["dir"],to=dict(area="board",row=p["row"],col=p["col"]))
        return (command == expected and type(command["uid"]) is int
                and all(type(command["to"][k]) is int for k in ("row","col"))
                and all(type(e[k]) is type(p[k]) and e[k]==p[k]
                        for k in ("round","count","cap","stage","modeId","uid")))
    except (KeyError,TypeError,ValueError):
        return False


def _snapshot(p,command):
    return json.dumps([p,command],sort_keys=True,allow_nan=False)


def is_unsent(live,error):
    """A log, copied exception, replaced row or a changed roster cannot authorize recovery."""
    if type(error) is not DeploymentNotSent or getattr(error,"_stamp",None) is not _STAMP:
        return False
    try:
        p, cmd, row = error.proof,live.command,live.row
        if (error._binding[0] is not error or error._binding[1] is not p
                or error._binding[2] is not error._preflight_clock or error._preflight_clock[2] is not live.state
                or error._owner is not live or row is not error._row or cmd is not error._command
                or row.get("moveProof") is not p or row["command"] is not cmd or "result" in row
                or not valid_no_input(p,cmd) or _snapshot(p,cmd) != error._snapshot):
            return False
        e, st = p["noInput"],live.state
        loc = live.track._loc_by_uid(p["uid"])
        own = live.model_state["self"]
        slot = own["hand"][p["sourceIndex"]]
        return bool(error.reason==e["reason"] and row["commandId"]==e["commandId"]
                    and row["round"]==st.round==st.clock_round==st.holdings_round==p["round"]
                    and st.game==e["game"] and st.stage_id==p["stage"] and st.mode_id==p["modeId"]
                    and live.facts["command"]=="move" and live.track.deployed_chess_count()==own["deployCount"]==p["count"]
                    and own["deployCap"]==p["cap"] and live.track.board.get("%s,%s"%(p["row"],p["col"])) is None
                    and loc and loc["area"]=="hand" and loc["idx"]==p["sourceIndex"]
                    and loc["piece"] is error._piece and loc["piece"].kind=="chess"
                    and loc["piece"].uid==slot["uid"]==p["uid"] and loc["piece"].id==slot["id"]==p["id"])
    except (TypeError,ValueError,KeyError,IndexError,AttributeError):
        return False


def _passive_trace(job,pc):
    # In this Maa build a timed-out recognition terminates the task with
    # one blank node. Missing details are not evidence of a missed gesture.
    try:
        nodes = job.nodes
        names = [n.name for n in nodes]
        if (job.succeeded is not False or names not in (_PASSIVE,_FOLDED)
                or nodes[-1].completed is not False or nodes[-1].action is not None
                or nodes[-1].recognition is not None):
            return None
        last_node,last_action = 0,0
        for n in nodes:
            if type(n.node_id) is not int or n.node_id<=last_node:
                return None
            last_node=n.node_id
            if not n.name:
                break
            a = n.action
            fold = n.name=="Scene.FoldShop"
            if (n.completed is not True or not a or a.success is not True or a.name!=n.name
                    or type(a.action_id) is not int or a.action_id<=last_action
                    or getattr(a.action,"value",None)!=("Click" if fold else "DoNothing")):
                return None
            last_action=a.action_id
            if fold and getattr(a.result,"point",None)!=[1200 if pc else 1180,675]:
                return None
        return names
    except (AttributeError,TypeError,IndexError):
        return None


def _mode(live):
    mode = live.state.mode_id
    requested = (getattr(live, "req", None) or {}).get("modeId")
    if (not isinstance(mode, str) or not mode.startswith("mode_multi_")
            or requested not in (None, "", mode)
            or live.model_state["config"]["modeId"] != mode or live.reader.mode_id_hint != mode
            or getattr(live.gd, "mode_id", mode) != mode):
        raise RuntimeError("部署指令与当前多人模式不一致")
    return mode


def _request(live, *, during=False):
    cmd = live.command
    to = cmd.get("to") or {}
    if to.get("area") != "board" or live.state.round in (live.gd.boss_round, live.gd.hidden_round):
        return None
    loc = live.track._loc_by_uid(cmd["uid"])
    if not loc or loc["area"] != "hand" or loc["piece"].kind != "chess":
        return None
    piece, idx = loc["piece"], loc["idx"]
    tile = to["row"], to["col"]
    key = "%s,%s" % tile
    if live.track.board.get(key) is not None:
        return None
    st, rnd = live.state, live.state.round
    view = live.model_state
    own, match = view["self"], view["match"]
    slot = own["hand"][idx] or {}
    count, cap = own["deployCount"], own["deployCap"]
    if (type(rnd) is not int or st.prep_round != rnd or st.clock_round != rnd or st.reconnecting
            or match["round"] != rnd or match["stageId"] != st.stage_id
            or own.get("deployField") != "normal" or key not in own["deployTiles"]
            or any((p["row"],p["col"]) == tile for p in own["board"])
            or type(count) is not int or type(cap) is not int or not 0 <= count < cap
            or count != live.track.deployed_chess_count()
            or (slot.get("uid"), slot.get("id")) != (piece.uid, piece.id)
            or st.pending_action != (dict(action="layout", round=rnd, areas=["hand","board"]) if during else None)
            or st.end_round is not None or st.dirty_areas
            or live.facts.get("command") != cmd["name"] or cmd.get("dir") not in ("UP","DOWN","LEFT","RIGHT")):
        raise RuntimeError("部署前的回合、手牌、场上人数或目标格不一致")
    return dict(round=rnd, modeId=_mode(live), sourceIndex=idx, uid=piece.uid, id=piece.id, stage=st.stage_id,
                row=tile[0], col=tile[1], dir=cmd["dir"], count=count, cap=cap,
                guarded=False, gesture=False)


def _geometry(live, p, options, deploy):
    board = live.board_calibration(p["stage"])
    slot = live.reader.slots["hand"]["centersByView"]["normal"][p["sourceIndex"]]
    dest = deploy.tile_point(board, p["row"], p["col"])
    if (board["stageId"] != p["stage"] or board.get("deployField", "normal") != "normal"
            or options["Board.PickHand"]["target"] != list(slot)
            or options["Board.MoveToTile"]["target"] != list(dest)
            or options["Board.ChooseFacing"] != dict(deploy.facing_override(p["dir"]), next=[])
            or options["Board.PlacementWithoutSwipe"]["enabled"] is not False):
        raise RuntimeError("部署手势与阵容指令不一致")
    from desktop_drag_geometry import validate
    validate(live, p, options, deploy)


def _score(value):
    return value if type(value) in (int, float) and 0 <= value <= 1 else None


def _card(value):
    return value if type(value) is str and re.fullmatch(r"chess_char_\w+", value) else None


def _previous_withdrawal(live, p, command_id):
    """Adjacency only. The hand slot is from the receipt, never the requested index."""
    try:
        prev, state = live._shop_withdraw, live.state
        if (prev is None or prev.track is not live.track or prev.actions != state.actions
                or prev.turn != (state.game, state.round, state.mode_id, state.stage_id, state.band_id)
                or prev.epoch != getattr(live, "_desktop_ready_epoch", 0)
                or prev.command != getattr(live, "_last_withdraw_id", None)
                or not re.fullmatch("[0-9a-f]{32}", prev.command) or prev.command == command_id
                or prev.uid == p["uid"] or prev.uid not in live.backend.benched
                or prev.ledger != live.track.to_screen(include_overflow=True)["self"]
                or live.track.hand[prev.index].uid != prev.uid):
            return None
        return dict(commandId=prev.command, uid=prev.uid, handSlot=prev.index)
    except Exception:
        return None


def _begin_evidence(live, p):
    """Keep diagnostics outside moveProof, whose exact shape also guards recovery."""
    try:
        row, state = live.row, live.state
        row.pop("moveEvidence", None)
        if (row["command"] is not live.command or row["round"] != p["round"]
                or not re.fullmatch("[0-9a-f]{32}", row["commandId"])
                or type(state.game) is not int or state.game < 0 or not _card(p["id"])):
            return None
        data = {k:p[k] for k in ("round","modeId","stage","uid","id","sourceIndex","row","col","dir")}
        data.update(version=1, game=state.game, commandId=row["commandId"], preflight=[], postflight=[],
                    previousWithdrawal=_previous_withdrawal(live,p,row["commandId"]))
        for key in ("timeLeftSec","reserveSec"):
            value = row.get(key)
            data[key] = value if type(value) in (int,float) and isfinite(value) else None
        return state, row, live.command, p, data
    except Exception:
        return None


def _evidence(live, p):
    try:
        state, row, cmd, proof, data = live._move_observer
        if (state is live.state and row is live.row and cmd is live.command is row["command"]
                and p is proof is row["moveProof"] and data["commandId"] == row["commandId"]
                and data["game"] == state.game and data["round"] == row["round"] == state.round
                and data["stage"] == state.stage_id and data["modeId"] == state.mode_id
                and all(data[k] == p[k] for k in ("round","modeId","stage","uid","id","sourceIndex","row","col","dir"))
                and cmd["name"] == "move" and cmd["uid"] == data["uid"] and cmd["dir"] == data["dir"]
                and cmd["to"] == dict(area="board", row=data["row"], col=data["col"])):
            return data
    except Exception:
        pass
    return None


def _sample(live, p, before):
    data = _evidence(live, p)
    if data is None:
        return None
    # Only retain the two most recent attempts. Never combine a partial poll
    # with another image, even when both gave the same clock reading.
    phase = data["preflight" if before else "postflight"]
    sample = dict(read=phase[-1]["read"]+1 if phase else 1, round=None, roundScore=None,
                  hudSec=None, timerScore=None, remaining=None, remainingScore=None,
                  source=None, sourceId=None, sourceScore=None, hintScore=None,
                  target=None, targetId=None, targetScore=None, targetEmptyScore=None,
                  targetTierScore=None)
    phase.append(sample)
    del phase[:-2]
    return sample


def observe_move_log(live, row):
    """Link a deferred no-input outcome without emitting a deployment receipt."""
    live._last_withdraw_id = None
    try:
        kind = row.get("decision")
        if kind == "prep":
            if (row["command"]["name"] == "move" and row["command"]["to"]["area"] == "hand"
                    and row["result"]["submitted"] is True
                    and row["removalClock"]["node"] == "Withdraw.Click"
                    and row["round"] == row["removalClock"]["round"] == live.state.round):
                live._last_withdraw_id = row["commandId"]
            return
        if kind not in ("prep recovery","deployment unverified") or "moveEvidence" in row:
            return
        # The recovery report deep-copies the proof. Match the exact original
        # no-input command, not just a UID (which can recur in another game).
        src = live.row
        data, p = src["moveEvidence"], src["moveProof"]
        target = row["result"] if kind == "prep recovery" else row
        if (kind == "prep recovery" and (target["reason"] != "deployment_not_sent"
                or target["commandId"] != data["commandId"] or target["game"] != data["game"])):
            return
        if (data["commandId"] == src["commandId"] == p["noInput"]["commandId"]
                and data["round"] == row["round"] == live.state.round
                and data["game"] == p["noInput"]["game"] == live.state.game
                and target["command"] == src["command"] and target["moveProof"] == p
                and valid_no_input(p, src["command"])):
            # A top-level commandId plus result makes Live.log emit a receipt.
            row["moveEvidence"] = data
            if kind == "deployment unverified" and "result" not in row:
                row["commandId"] = data["commandId"]
    except Exception:
        return


def _tile(live, image, p, sample=None):
    from harness.screen.board import field
    from harness.screen.deploy import tile_point
    model = field.recognizer()
    if model is None:
        return None
    tile = p["row"], p["col"]
    point = tile_point(live.board_calibration(p["stage"]), *tile, view_name="normal")
    rows = field.field_rows(model, image, p["stage"], {tile: point}, {}, include_empty=True, all_points=True)
    if len(rows) != 1 or (rows[0]["row"],rows[0]["col"]) != tile:
        return None
    row = rows[0]
    if sample is not None:
        sample.update(targetEmptyScore=_score(row.get("p_empty")),
                      targetScore=_score(row.get("confidence")),
                      targetTierScore=_score(row.get("tier_confidence")))
    if row.get("p_empty",0) >= field.FIELD_CONFIDENCE:
        return "empty"
    if field.confident_operator(row):
        return (field.field_identity(live.reader, row) or {}).get("id")
    return None


def _read(live, frame, p, before, *, allow_hint=False, missed=None, hud=None):
    from harness.screen.read import integer
    from desktop_recovery import _joint_mode
    from desktop_bench import source_slot
    sample = _sample(live, p, before)

    def target():
        if sample is None:
            return _tile(live, frame.image, p)
        value = _tile(live, frame.image, p, sample)
        sample.update(target="empty" if value == "empty" else "occupied" if _card(value) else "unresolved",
                      targetId=_card(value))
        return value

    # BoardVisible implies PrepHud and Rest.Text. On this HUD, Obstruction
    # already matches DirectionPicker (Rest.Text and FacingCancelIcon).
    if not frame.hit("Scene.BoardVisible") or frame.hit("Recovery.Notice"):
        return None
    round_text = frame.text("Round.Number")
    rnd = integer(round_text, r"回合([0-9]+)")
    if sample is not None and type(rnd) is int:
        sample.update(round=rnd, roundScore=_cached(frame, "Round.Number", round_text))
    if rnd is None:
        return None
    if rnd != p["round"] or rnd != live.state.round:
        raise RuntimeError("部署画面回合已变化")
    # BoardVisible only checks the shop toggle and the prep HUD. A detail
    # panel can shift a board unit into the exact centre of a bench slot.
    if obstruction(live, frame, p):
        return None
    if p["modeId"] != _mode(live):
        raise RuntimeError("部署过程中多人模式已变化")
    _joint_mode(frame, p["modeId"])
    clock = frame.text("Screen.PrepSeconds", min_score=.95)
    if not isinstance(clock, str) or not clock.isascii() or not clock.isdecimal() or len(clock)>3:
        return None
    seconds = int(clock)
    if sample is not None:
        sample.update(hudSec=seconds, timerScore=_cached(frame, "Screen.PrepSeconds", clock))
    if (not 0 < seconds <= live.gd.mode["rounds"][str(rnd)]["prepTime"]
            or not before and seconds > p["beforeHudSec"]):
        raise RuntimeError("部署画面的整备倒计时已过期或回退")
    if hud is not None:
        # A missed hand or tile must not let a later poll buy back time.
        hud(seconds)
    remaining_text = frame.text("Screen.DeployCollapsed", min_score=.75)
    remaining = integer(remaining_text)
    if sample is not None and type(remaining) is int:
        sample.update(remaining=remaining, remainingScore=_cached(frame, "Screen.DeployCollapsed", remaining_text))
    if remaining != p["cap"] - p["count"] - (0 if before else 1):
        return None
    source = source_slot(live.reader, frame.image, p["sourceIndex"])
    if sample is not None:
        sample["source"] = "unresolved"
        if (isinstance(source, dict) and type(source.get("screenSlot")) is int
                and source["screenSlot"] == p["sourceIndex"]):
            if source.get("status") == "empty":
                sample["source"] = "empty"  # empty_slot_row supplies no native score
            elif source.get("status") == "occupied":
                sample.update(source="occupied", sourceId=_card(source.get("id")))
                if source.get("source") == "bench" and source.get("candidateIds") == [sample["sourceId"]] and sample["sourceId"]:
                    sample["sourceScore"] = _score(source.get("confidence"))
    hint = None
    if not before and source is None:
        # An unreadable slot is inconclusive. Only consider a second look
        # when the count AND the requested target are already positive.
        if missed and target() == p["id"]:
            missed("source_unresolved", seconds)
        return None
    if source is None and before:
        if allow_hint and review.eligible(p["modeId"], p["id"], rnd):
            hint = review.hint(live.reader, frame.image, p["sourceIndex"], p["id"])
            if (sample is not None and isinstance(hint,dict) and hint.get("screenSlot") == p["sourceIndex"]
                    and hint.get("id") == p["id"]):
                sample["hintScore"] = _score(hint.get("confidence"))
        if not hint:
            if missed:
                missed("source_unresolved",seconds)
            return None
    elif (not source or source.get("screenSlot") != p["sourceIndex"]
          or source.get("status") != ("occupied" if before else "empty")
          or before and source.get("id") != p["id"]):
        return None
    tile = target()
    if tile != ("empty" if before else p["id"]):
        if tile is None and missed:
            missed("target_unresolved",seconds)
        return None
    return dict(round=rnd, modeId=p["modeId"], seconds=seconds, count=p["cap"]-remaining, tile=tile, hint=hint)


class _Preflight:
    """At most one extra read for a weak source, scoped to one synchronous drag."""
    def __init__(self, live, p):
        self.live, self.p = live, p
        self.initial = p.copy()
        self.enabled = review.eligible(p["modeId"], p["id"], p["round"])
        self.first = None
        self.started = None
        self.deadline = None
        self.first_hud_at = self.last_hud = None
        self.game = getattr(live.state, "game", None)
        self.state = live.state
        self.row = getattr(live,"row",None) or {}
        self.command = getattr(live,"command",None)
        self.command_id = self.row.get("commandId")
        self.reserve = self.row.get("reserveSec")
        self.miss = None

    def missed(self,reason,seconds):
        self.miss = (reason,seconds)

    def hud(self, start, seconds):
        if self.last_hud is not None and seconds > self.last_hud:
            raise RuntimeError("部署画面的整备倒计时已过期或回退")
        if self.first_hud_at is None:
            self.first_hud_at = start
        self.last_hud = seconds
        local = self.live.prep_deadline()
        if type(local) not in (int,float) or not isfinite(local):
            raise RuntimeError("部署时无法核实整备时限")
        end = min(start + seconds, local)
        self.deadline = end if self.deadline is None else min(self.deadline, end)

    def commit_clock(self):
        # Back on the synchronous caller, not in Maa recognition. BoardNext
        # reuses the shop view and will not read another HUD before deciding.
        live, p = self.live, self.p
        live.guard.check()
        state, rnd = live.state, p["round"]
        current = live.prep_deadline()
        if (state.game != self.game or state.round != rnd or state.clock_round != rnd
                or state.prep_round != rnd or state.stage_id != p["stage"] or state.reconnecting
                or _mode(live) != p["modeId"] or live.row is not self.row or live.command is not self.command
                or live.row.get("commandId") != self.command_id or live.row.get("moveProof") is not p
                or type(current) not in (int,float) or not isfinite(current)
                or self.first_hud_at is None or self.last_hud != p["afterHudSec"]):
            raise RuntimeError("部署后回合或整备计时状态已变化")
        if self.deadline < current:
            # Retain elapsed recognition and submission time, even if the
            # deadline has passed. The completed gesture still needs a receipt.
            live.start_prep_timer(rnd, self.first_hud_at, self.deadline-self.first_hud_at)
            updated = live.prep_deadline()
            if type(updated) not in (int,float) or not isfinite(updated) or updated > self.deadline:
                raise RuntimeError("部署后未能收紧整备倒计时")

    def check_post_review(self, first, *, completed=False):
        # The tracker must still describe the same pending drag. Never
        # authorize a second gesture, even if the first slot was unreadable.
        live, p = self.live, self.p
        live.guard.check()
        local = live.prep_deadline()
        if (live.state is not self.state or self.game is None or live.state.game != self.game
                or live.row is not self.row or live.command is not self.command
                or not isinstance(self.command_id,str) or not self.command_id
                or self.row.get("commandId") != self.command_id
                or self.row.get("moveProof") is not p or live.state.holdings_round != p["round"]
                or live.tasker.screen_recognizers.pending_facing is not None
                or _request(live, during=True) != self.initial
                or any(p[k] != v for k,v in self.initial.items() if k not in ("guarded","gesture"))
                or p["guarded"] is not True or p["gesture"] is not True):
            raise RuntimeError("部署后复核时指令或持有记录发生变化")
        now = perf_counter()
        if (self.deadline is None or type(local) not in (int,float) or not isfinite(local)
                or self.row.get("reserveSec") != self.reserve
                or not 0 <= now-first <= (3.5 if completed else 2.)
                or min(self.deadline,local)-now <= (0 if completed else self.reserve + 1.5)):
            raise RuntimeError("部署后复核时间不足或观察已过期")
        self.deadline = min(self.deadline,local)

    def unsent(self,job,rejected,pc):
        live,p = self.live,self.p
        if (not self.miss or rejected is not None and type(rejected) is not _ReviewStopped
                or p!=self.initial or not p["count"] or p["guarded"] or p["gesture"] or live.state.game!=self.game
                or live.row is not self.row or live.command is not self.command
                or live.row.get("commandId")!=self.command_id or live.state.holdings_round!=p["round"]
                or live.tasker.screen_recognizers.pending_facing is not None):
            return None
        names = _passive_trace(job,pc)
        if not names or _request(live,during=True)!=p:
            return None
        reason,seconds = self.miss
        if live.state is not self.state or self.last_hud != seconds or self.first_hud_at is None:
            return None
        evidence = {k:p[k] for k in ("round","count","cap","stage","modeId","uid")}
        evidence.update(game=self.game,seconds=seconds,commandId=self.command_id,reason=reason,nodes=names)
        if not valid_no_input(dict(p,noInput=evidence),live.command):
            return None
        live.guard.check()
        error = DeploymentNotSent("部署前复核未通过，未触发拖动")
        error.reason,error.proof = reason,p
        error._stamp,error._owner,error._row,error._command = _STAMP,live,live.row,live.command
        error._piece = live.track.hand[p["sourceIndex"]]
        # Monotonic instants belong only to this live preflight. Never infer
        # them from the integer seconds retained in the serialized proof.
        error._preflight_clock = (live,error,self.state,(self.game,p["round"]),self.first_hud_at,self.deadline)
        error._binding = (error,p,error._preflight_clock)
        p["noInput"] = evidence
        error._snapshot = _snapshot(p,live.command)
        if is_unsent(live,error):
            return error
        del p["noInput"]
        return None

    def _remaining(self, obs, start):
        live, p = self.live, self.p
        seconds = obs["seconds"]
        try:
            return _time(live, p, start, seconds, ceiling=self.deadline)
        except _WindowClosed as exc:
            # Even a native source read can arrive too late after folding the
            # shop. Only a fully checked first read, never a weak follow-up.
            if obs["hint"] is None and self.first is None and p["count"] > 0:
                self.missed("native_budget",seconds)
                raise _ReviewStopped(str(exc)) from exc
            if (obs["hint"] and self.first is None or self.first is not None
                    and .06 <= start-self.started <= 1.25 and 0 <= self.first["seconds"]-seconds <= 1):
                self.missed("source_budget",seconds)
                raise _ReviewStopped(str(exc)) from exc
            raise

    def observe(self, frame, start):
        live, p = self.live, self.p
        self.miss = None
        obs = _read(live, frame, p, True, allow_hint=self.enabled, missed=self.missed,
                    hud=lambda seconds: self.hud(start, seconds))
        if not obs:
            if self.first is not None:
                raise _ReviewStopped("第二帧未能确认同一棋盘和手牌，未拖动")
            return None
        seconds = obs["seconds"]
        left = self._remaining(obs, start)
        if self.first is not None or obs["hint"] is not None:
            fresh = _request(live, during=True)
            if (self.game is None or live.state.game != self.game or not fresh
                    or any(fresh[k] != p[k] for k in fresh)
                    or live.state.holdings_round != p["round"]):
                raise RuntimeError("复核时部署指令或持有记录发生变化，未拖动")
            current = dict(round=obs["round"], modeId=obs["modeId"], uid=p["uid"], stage=p["stage"],
                           row=p["row"], col=p["col"], count=obs["count"], seconds=seconds,
                           tile=obs["tile"], hint=obs["hint"])
            if self.first is None:
                # Returning no hit asks Maa to capture a new screen. Never
                # infer a second observation from a second crop of this image.
                if left <= (live.row["reserveSec"] if p["count"] else 5) + 1.25:
                    self.missed("source_budget",seconds)
                    raise _ReviewStopped("剩余时间不足以复核手牌，未拖动")
                self.first, self.started = current, start
                self.deadline = min(self.deadline if self.deadline is not None else start + seconds,
                                    live.prep_deadline())
                self.missed("source_unresolved",seconds)
                return None
            gap = start - self.started
            # A newly crisp hand can stand on its own. _read has already
            # checked its native slot and exact ID, without using a shift.
            native = current["hint"] is None
            if (not .06 <= gap <= 1.25 or not 0 <= self.first["seconds"]-seconds <= 1
                    or self.first["hint"]["screenSlot"] != p["sourceIndex"]):
                raise RuntimeError("两次手牌复核不一致或画面过期，未拖动")
            if ((native and not review.fresh_native(self.first["hint"], live.reader, frame.image))
                    or (not native and not review.agree(self.first["hint"], current["hint"]))):
                a,b = self.first["hint"],current["hint"]
                if (not native and review._valid(a) and review._valid(b)
                        and a["id"]==b["id"]==p["id"] and a["screenSlot"]==b["screenSlot"]
                        and (a["slotHash"]==b["slotHash"] or a["frameHash"]==b["frameHash"])):
                    self.missed("source_duplicate",seconds)
                raise _ReviewStopped("两次手牌复核不一致或画面过期，未拖动")
        live.guard.check()
        left = self._remaining(obs, start)
        if self.first is not None:
            limit = live.row["reserveSec"] if p["count"] else 5
            if left <= limit or perf_counter()-self.started > 2:
                self.missed("source_budget",seconds)
                raise _ReviewStopped("复核手牌后部署时间不足，未拖动")
            if not native:
                p["sourceReview"] = dict(first=self.first, second=current, gapMs=round(gap*1000,2))
        p.update(guarded=True, observedRound=obs["round"], beforeSec=left,
                 sourceCheck="reviewed" if "sourceReview" in p else "native",
                 beforeModeId=obs["modeId"], beforeHudSec=seconds,
                 preflightMs=round(1000*(perf_counter()-(self.started if self.first else start)),2))
        return obs


def _gesture(job, p, pc, recognition_data):
    steps = [("PickHand","TouchDown"), *([("NudgeHand","TouchMove")] if pc else []),
             ("LiftHand","TouchMove"), ("MoveToTile","TouchMove"), ("ReleaseTarget","TouchUp"),
             ("ChooseFacing","Swipe")]
    nodes = [n for n in job.nodes if n.name.startswith("Board.") and n.name not in ("Board.Deploy","Board.Begin")]
    if not job.finished("Board.ChooseFacing") or len(nodes) != len(steps):
        return False
    for n,(name,kind) in zip(nodes,steps):
        a = n.action
        if (n.name != "Board."+name or not n.completed or not a or not a.success
                or getattr(a.action, "value", a.action) != kind):
            return False
    return p["guarded"] and [v["dragRound"] for v in recognition_data(nodes[0].recognition)
                             if "dragRound" in v] == [p["round"]]


def _time(live, p, started, seconds, *, ceiling=None):
    deadline = live.prep_deadline()
    now = perf_counter()
    reserve = live.row.get("reserveSec")
    if (type(deadline) not in (int,float) or not isfinite(deadline) or type(reserve) not in (int,float)
            or not isfinite(reserve) or reserve <= 0 or now < started):
        raise RuntimeError("部署前无法核实剩余时间")
    if ceiling is not None:
        deadline = min(deadline, ceiling)
    available = min(deadline-now, seconds-(now-started))
    if available <= (reserve if p["count"] else 5):
        raise _WindowClosed("折叠商店后部署时间不足")
    return round(available,3)


def _post_miss(job):
    # A single failed recognition in this Maa build leaves one blank node.
    # No missing result, failed action or navigation path counts as a miss.
    nodes = getattr(job, "nodes", None)
    if not nodes or len(nodes) != 1 or job.succeeded is not False:
        return False
    node = nodes[0]
    return (node.name == "" and node.completed is False and node.action is None
            and node.recognition is None and type(node.node_id) is int and node.node_id > 0)


def _run(task, tasker, entry, options, live, p):
    from harness.screen import deploy, native
    _geometry(live, p, options, deploy)
    nav = tasker.screen_recognizers._recognizers["ArkDeploy"].active
    analyze = nav.analyze
    rejected = None
    preflight = _Preflight(live,p)
    post_reads = 0
    partial = None
    reviewing = False

    def check(context, argv):
        nonlocal rejected, post_reads, partial
        if rejected is not None:
            return None
        kind = json.loads(argv.custom_recognition_param)
        if kind == "facing":
            try:
                live.guard.check()
                result = analyze(context, argv)
                if result:
                    point = options["Board.MoveToTile"]["target"]
                    if not p["guarded"] or max(abs(a-b) for a,b in zip(result[:2],point)) > 35:
                        raise RuntimeError("朝向选择框与部署目标不一致")
                    live.guard.check()
                return result
            except Exception as exc:
                rejected = exc
                return None
        if kind not in (BEFORE, AFTER):
            return analyze(context, argv)
        try:
            start = perf_counter()
            live.guard.check()
            before = kind == BEFORE
            if before and p["guarded"] or not before and (not p["gesture"] or "afterRound" in p):
                raise RuntimeError("部署核验顺序错误")
            frame = native.Frame(context,argv.image)
            if before:
                obs = preflight.observe(frame,start)
            else:
                post_reads += 1
                if reviewing:
                    if post_reads != 2:
                        raise RuntimeError("部署后只允许一次补充复核")
                    preflight.check_post_review(partial[0])
                def weak(reason, seconds):
                    nonlocal partial
                    partial = start, reason, seconds
                obs = _read(live, frame, p, False, missed=weak if post_reads == 1 else None,
                            hud=lambda seconds: preflight.hud(start, seconds))
            if not obs:
                return None  # Read-only polling, bounded by the parent node.
            if before:
                return nav.AnalyzeResult((0,0,1,1),dict(dragRound=obs["round"]))
            live.guard.check()
            if reviewing:
                first, reason, seconds = partial
                preflight.check_post_review(first, completed=True)
                gap = round(1000*(start-first),2)
                if not 0 < gap <= 2000 or not 0 <= seconds-obs["seconds"] <= 2:
                    raise RuntimeError("部署后两次观察的倒计时不一致")
                p["postflightReview"] = dict(reason=reason, firstHudSec=seconds, gapMs=gap)
            p.update(observedAfterCount=obs["count"], afterRound=obs["round"], targetId=obs["tile"],
                     afterModeId=obs["modeId"], afterHudSec=obs["seconds"],
                     postflightMs=round(1000*(perf_counter()-start),2))
            return (0,0,1,1)
        except Exception as exc:
            rejected = exc
            return None

    def probe(kind):
        return dict(recognition="Custom", custom_recognition="ArkDeploy", custom_recognition_param=kind)
    updated = {**options, "Board.Begin":{"timeout":1200 if preflight.enabled else 450, "rate_limit":90},
               "Board.PickHand":{**options["Board.PickHand"], **probe(BEFORE)}}
    # Each JumpBack restarts navigation. An unchanging panel must not create
    # an unbounded series of close or fold inputs before the drag.
    for node in ("CloseMatchInfo","CloseEnemyPreview","CloseEquipmentFull","CloseOperator",
                 "CloseBond","FoldShop"):
        updated["Scene."+node] = {"max_hit":1}
    nav.analyze = check
    try:
        live.guard.check()
        job = task(tasker,entry,updated)
        if refusal := preflight.unsent(job,rejected,deploy.PC):
            raise refusal
        if rejected:
            raise rejected
        if not job.finished("Board.ChooseFacing"):
            if "Board.PickHand" not in job.names:
                raise RuntimeError("部署前未能确认棋盘、来源或空位，未拖动")
            return job  # Preserve native drag and missing-picker recovery.
        if not _gesture(job,p,deploy.PC,native.recognition_data):
            raise RuntimeError("未核实唯一、有序的部署手势")
        p["gesture"] = True
        live.guard.check()
        # Run a new read-only task with the same session-bound recognizer.
        # Never issue a second swipe to manufacture a success.
        def inspect_after(timeout):
            return task(tasker, AFTER_NODE, {AFTER_NODE:dict(**probe(AFTER), action="DoNothing",
                        next=[],pre_delay=0,post_delay=0,timeout=timeout,rate_limit=90)})
        post = inspect_after(500)
        if rejected is None and post_reads == 1 and partial and _post_miss(post):
            preflight.check_post_review(partial[0])
            reviewing = True
            post = inspect_after(1)
        if rejected:
            raise rejected
        if not post.finished(AFTER_NODE) or p.get("observedAfterCount") != p["count"]+1:
            raise RuntimeError("已发送手势，未核实同回合手牌移出、目标干员及场上人数")
        if reviewing:
            preflight.check_post_review(partial[0], completed=True)
        preflight.commit_clock()
        return job
    finally:
        nav.analyze = analyze


def install():
    from harness.screen import deploy
    task = deploy.run_task
    if getattr(task, "_desktop_deployment", False) is True:
        return

    @wraps(task)
    def checked(tasker, entry, override=None):
        scope = getattr(getattr(tasker,"screen_recognizers",None), "desktop_move", None)
        if entry != "Board.Deploy" or not scope:
            return task(tasker, entry, override)
        return _run(task, tasker, entry, override, *scope)
    checked._desktop_deployment = True
    deploy.run_task = checked


class MoveGuard:
    def _receipt(self, result):
        session = getattr(getattr(self,"tasker",None),"screen_recognizers",None)
        scope = getattr(session,"desktop_move",None)
        if isinstance(scope,tuple) and scope[0] is self:
            p = scope[1]
            dest = self.track.board.get("%s,%s" % (p["row"],p["col"]))
            if (not p["gesture"] or p.get("afterRound") != p["round"]
                    or p.get("afterModeId") != p["modeId"] or p.get("beforeModeId") != p["modeId"]
                    or not 0 < p["afterHudSec"] <= p["beforeHudSec"]
                    or self.track.deployed_chess_count() != p.get("observedAfterCount")
                    or self.track.hand[p["sourceIndex"]] is not None or dest is None
                    or (dest.uid,dest.id) != (p["uid"],p["targetId"])
                    or not isinstance(result,dict) or result.get("submitted") is not True
                    or result.get("handSlot") != p["sourceIndex"] or result.get("round") != p["round"]
                    or result.get("facingSwipes") != 1 or result.get("facing") != p["dir"]):
                self.state.dirty_areas=sorted(set(self.state.dirty_areas)|{"hand","board"})
                self.save()
                raise RuntimeError("部署后的棋盘和账本不一致")
            # No pending swipe may be reused after a positive post-frame.
            session.pending_facing = None
            if (data := _evidence(self, p)) is not None:
                self.row["moveEvidence"] = data
        return super()._receipt(result)

    def io_move(self):
        if not self.a.multi or self.clock is None or not (p := _request(self)):
            return super().io_move()
        from harness.screen import deploy
        self.guard.check()
        session = self.tasker.screen_recognizers
        if getattr(session,"desktop_move",None) or not getattr(deploy.run_task, "_desktop_deployment",False):
            raise RuntimeError("部署核验未启用或已有操作进行中")
        self.row["moveProof"] = p
        self._move_observer = _begin_evidence(self,p)
        session.desktop_move = (self,p)
        try:
            return super().io_move()
        except Exception as error:
            data = _evidence(self,p)
            if data is not None:
                self.row["moveEvidence"] = data
            if not is_unsent(self,error):
                event = dict(decision="deployment unverified",round=p["round"],command=self.command,moveProof=p)
                if data is not None:
                    event.update(commandId=data["commandId"], moveEvidence=data)
                self.log(event)
            raise
        finally:
            self._move_observer = None
            session.desktop_move = None
