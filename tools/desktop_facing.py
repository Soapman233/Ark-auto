"""Quarantine conflicting board facings in joint sessions.

The field reader may see the same operator facing a different direction.
A successful inspection proves identity only. A swipe, a repeated prediction
from the same model and the last ledger are all insufficient to resolve it.
Leave the native scan and ledger intact and guard only the affected moves.
"""

_DIRECTIONS = ("UP", "DOWN", "LEFT", "RIGHT")


def pc_blind_tiles(state):
    """Avoid the clipped picker and its two neighbours outside the native cancel ROI."""
    match = state.get("match") or {}
    mode = (state.get("config") or {}).get("modeId")
    if (isinstance(mode, str) and mode.startswith("mode_multi_")
            and match.get("stageId") == "act3autochess_m06" and match.get("round") in (14, 15)
            and (state.get("self") or {}).get("deployField") == "bossRight"):
        return ((9, 9), (9, 8), (9, 7))
    return ()


def _blind_move(live):
    if ((getattr(live,"req",None) or {}).get("device") != "pc"
            or live.command.get("name") not in ("move","g.move")):
        return False
    avoid = pc_blind_tiles(getattr(live,"model_state",None) or {})
    if not avoid:
        return False
    to = live.command.get("to") or {}
    if to.get("area") == "board":
        return (to.get("row"),to.get("col")) in avoid
    if to.get("area") == "hand":
        # A swap drags the occupant of the hand slot to the original tile.
        occupant = live.track.hand[to["idx"]]
        if occupant is not None and occupant.kind == "chess":
            loc = live.track._loc_by_uid(live.command["uid"])
            return bool(loc and loc["area"]=="board" and tuple(map(int,loc["key"].split(","))) in avoid)
    return False


def _snapshot(track):
    # reconcile_holdings updates Piece.dir in place. Never retain Piece objects.
    return {tuple(map(int, key.split(","))): (p.id, p.uid, p.dir)
            for key, p in track.board.items() if p.kind == "chess"}


def review_cells(before, after, pending, rnd):
    """Compare (operator ID, UID, facing) by tile after an atomic board read."""
    unresolved = {}
    compared = changed = 0
    for tile, (cid, uid, current) in sorted(after.items()):
        previous = before.get(tile)
        if not previous or previous[:2] != (cid, uid):
            continue
        compared += 1
        prior = previous[2]
        issue = pending.get(tile)
        if issue and (issue["id"], issue["uid"]) == (cid, uid):
            unresolved[tile] = dict(issue, currentRead=current)
        if prior in _DIRECTIONS and current != prior:
            changed += 1
            unresolved[tile] = dict(tile=list(tile), id=cid, uid=uid, round=rnd, priorFacing=prior,
                                     currentRead=current, reason=("directionChanged" if current in _DIRECTIONS
                                                                  else "unknownDirection"))
    return unresolved, dict(compared=compared, changed=changed, pending=list(unresolved.values()))


def _scope(live):
    state = live.state
    if not (live.a.multi and live.req.get("mode") == "joint"
            and (state.mode_id or "").startswith("mode_multi_") and state.stage_id):
        return None
    return state.game, state.mode_id, state.stage_id, state.band_id


def _touches(issues, uid, source, target):
    return (source in issues or target in issues or
            any(uid == issue["uid"] for issue in issues.values()))


class FacingGuard:
    """After DesktopLive in the MRO so clock selection runs before layout checks."""

    def refresh_holdings(self, s, board, **kwargs):
        scope = _scope(self)
        if not scope:
            return super().refresh_holdings(s, board, **kwargs)
        rnd, previous = s["match"]["round"], self.state.holdings_round
        key = scope + (board.get("deployField", "normal"),)
        same = key == getattr(self, "_facing_key", key) and previous in (rnd - 1, rnd)
        before = _snapshot(self.track) if same else {}
        result = super().refresh_holdings(s, board, **kwargs)
        if (result.get("applied") is False or result.get("boardSource") != "screen"
                or "board" not in result.get("reads", {})):
            return result
        if (scope != _scope(self) or self.state.round != rnd or self.state.holdings_round != rnd
                or board["stageId"] != scope[2] or s["match"]["stageId"] != scope[2]
                or (s.get("config") or {}).get("modeId") not in (None, scope[1])):
            raise RuntimeError("复核朝向时对局或回合发生变化，请手动检查")
        prior = getattr(self, "_facing_issues", {}) if same else {}
        self._facing_issues, result["facingReview"] = review_cells(before, _snapshot(self.track), prior, rnd)
        self._facing_key = key
        return result

    def _active_facings(self):
        issues = getattr(self, "_facing_issues", None)
        if not issues or _scope(self) != self._facing_key[:4]:
            return {}
        current = _snapshot(self.track)
        return {tile: issue for tile, issue in issues.items()
                if current.get(tile, ())[:2] == (issue["id"], issue["uid"])}

    @property
    def facing_pending(self):
        return bool(self._active_facings())

    def _blocked_move(self):
        if self.command.get("name") not in ("move", "g.move"):
            return None
        issues = self._active_facings()
        if not issues:
            return None
        to = self.command.get("to") or {}
        if _touches(issues, self.command.get("uid"), None, (to.get("row"), to.get("col"))):
            return list(issues.values())
        return None

    def io_decide(self):
        # AlphaBackend marks field/bench proposals during inference. Snapshot
        # only this turn so a blocked proposal cannot look like a real move.
        backend = getattr(self, "backend", None) if self.facing_pending else None
        previous = {}
        if backend is not None and getattr(backend, "turn", None) == (self.state.game, self.state.round):
            previous = {k: set(v) for k in ("fielded", "benched")
                        if isinstance(v := getattr(backend, k, None), set)}
        super().io_decide()
        blocked = self._blocked_move()
        if not blocked:
            return
        self.guard.check()
        rnd, count = self.state.round, self.track.deployed_chess_count()
        choice = (self.row.get("alphaArk") or {}).get("action") or {}
        key = {"field": "fielded", "bench": "benched"}.get(choice.get("kind"))
        uid = self.command.get("uid")
        if (key and choice.get("uid") == uid and getattr(backend, "turn", None) == (self.state.game, rnd)
                and uid not in previous.get(key, ()) and isinstance(mark := getattr(backend, key, None), set)):
            mark.discard(uid)
        if (not count or self.state.holdings_round != rnd or self.state.dirty_areas
                or self.facts.get("screen") != "preparation"
                or any(v["match"]["round"] != rnd or v["match"]["stageId"] != self.state.stage_id
                       or v["config"].get("modeId") != self.state.mode_id
                       or v["self"].get("canReady") is not True or v["self"].get("deployCount") != count
                       or any(v["self"]["shop"].get(k) for k in ("rewardPhase", "rewardPending", "rewardOffer"))
                       for v in (self.observed, self.model_state))):
            raise RuntimeError("朝向读数冲突且无法确认就绪条件，已阻止移动，请手动接管")
        self.row["facingGuard"] = dict(pending=blocked, blocked="move")
        # The ordinary guarded Ready flow still has to prove the input and round.
        self.replace_command("facing-guard", {"name": "ready"}, None, "ready")

    def io_move(self):
        if _blind_move(self):
            raise RuntimeError("右侧首领战的朝向框可能超出画面，已在拖动前停止，请手动接管")
        if self._blocked_move():
            raise RuntimeError("朝向读数冲突，已阻止移动，请手动接管")
        return super().io_move()

    def execute_end_layout(self, st, board, final, state, layout, receipts):
        issues = self._active_facings()
        avoid = pc_blind_tiles(st) if ((getattr(self,"req",None) or {}).get("device") == "pc"
                                    and board.get("deployField") == "bossRight") else ()
        if not issues and not avoid:
            return super().execute_end_layout(st, board, final, state, layout, receipts)
        from harness.planning.layout import calibrated_layout_tiles, plan_layout

        self.guard.check()
        # Include temporary withdrawals, swaps and staging moves. Only check the
        # actual candidate chosen by timed_layout, not the discarded full plan.
        steps = plan_layout(self.track, state, layout, calibrated_layout_tiles(board))
        targets = [list(step.target) for step in steps if step.target in avoid]
        if targets:
            # Include staging tiles. Do not execute the first half of an unsafe swap.
            if "native040" in receipts.get("adapterLayout", {}):
                self.backend.policy.preparation.links = []
            timing = receipts.get("layoutTiming")
            if timing is not None:
                timing.update(selectedSteps=0, clippedSkippedSteps=len(steps))
                timing.pop("selectedScore",None)
            if "rosterUids" in receipts:
                receipts["proposedRosterUids"] = receipts.pop("rosterUids")
            receipts["layout"] = dict(actions=[], skipped="clippedPicker", moves=len(steps), targets=targets)
            return
        if not issues:
            return super().execute_end_layout(st, board, final, state, layout, receipts)
        blocked = any(_touches(issues, step.uid, step.source, step.target) for step in steps)
        receipts["facingGuard"] = dict(pending=list(issues.values()), blocked="layout" if blocked else None)
        if blocked:
            timing = receipts.get("layoutTiming")
            if timing is not None:
                timing.update(selectedSteps=0, facingSkippedSteps=len(steps))
                timing.pop("selectedScore", None)
            if "rosterUids" in receipts:
                receipts["proposedRosterUids"] = receipts.pop("rosterUids")
            receipts["layout"] = dict(actions=[], skipped="facing", moves=len(steps))
            return
        result = super().execute_end_layout(st, board, final, state, layout, receipts)
        # Native layout.board is the requested plan. Don't attest to an
        # untouched, disputed tile or mutate the original candidate/ledger.
        receipt = receipts["layout"]
        if "board" in receipt:
            receipt["board"] = [dict(p, dir=None) if tuple(p["to"]) in issues else p
                                for p in receipt["board"]]
        return result
