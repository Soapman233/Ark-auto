"""Six-card joint tactics using the native 2x3 card grid and AlphaArk.

Mix JointDraftMixin in before Live. No resources on disk are changed. A
pending selection is never resumed, and each gesture needs its own frame.
"""
import json
import re
import time
from contextlib import nullcontext
from types import SimpleNamespace
import desktop_tactic_clock as tactic_clock
from desktop_phase_watch import segment


READ, PICK, CONFIRM = "Desktop.TacticRead", "Desktop.TacticPick", "Desktop.TacticConfirm"
WAIT, SUBMIT = "Desktop.TacticWait", "Desktop.TacticSubmit"

_SCREENS = {"bountySelection": ("specialSelection", "bounty"),
            "equipmentSelection": ("equipmentSelection", "supply"),
            "tacticSelection": ("tacticSelection", "tactic")}


def _origin(live):
    return (*segment(live), getattr(live.state, "band_id", None))


def _skipped_scan(live):
    """A skipped scan looks like a resumed draft to LiveOpening.draft_round."""
    s = live.state
    if (not live.a.multi or getattr(live, "clock", None) is None
            or (getattr(live, "req", None) or {}).get("mode") != "joint"
            or s.mode_id not in live.multi_modes or type(s.round) is not int or s.round < 1
            or s.round+1 not in live.gd.mode.get("spRounds", ())
            or s.reconnecting or s.pending_action or s.prep_round is not None
            or type(s.clock_round) is not int or s.clock_round != s.round
            or s.holdings_round != s.round-1 or s.preview_round != s.round-1
            or getattr(live, "_ready_attempt", None) != (s.game, s.round)):
        return None
    return s.game, s.mode_id, s.round


def record_draft_exit(owner, expected, result):
    """Consume one verified Ready on its own native wait terminal only."""
    key = getattr(owner, "_draft_ready", None)
    if not isinstance(key, tuple) or len(key) != 3:
        return
    owner._draft_ready = owner._draft_exit = None
    if (key != _skipped_scan(owner) or owner._draft_origin != _origin(owner)
            or type(expected) is not int or expected != key[2] or owner.state._deadline is not None
            or not result.finished("Scene.BattleExit") or not result.nodes[-1].completed):
        return
    from harness.screen.native import recognition_data
    snaps = [d["snapshot"] for d in recognition_data(result.nodes[-1].recognition) if "snapshot" in d]
    if len(snaps) != 1 or not isinstance(snaps[0], dict):
        return
    screen, rnd = snaps[0].get("screen"), snaps[0].get("round")
    if screen in _SCREENS and (rnd is None or type(rnd) is int and rnd == expected+1):
        owner._draft_exit = (key, screen, time.perf_counter())


def _same_draft(live, link):
    key, screen, _ = link
    snap = live._observation or {}
    rnd = snap.get("round")
    return (key == _skipped_scan(live) and live._draft_origin == _origin(live) and live.state._deadline is None
            and snap.get("screen") == screen and live.facts.get("screen") == _SCREENS[screen][0]
            and (rnd is None or type(rnd) is int and rnd == key[2]+1))


def _turn(frame, *, reading=False):
    if not reading and not frame.hit("Tactic.Screen"):
        return False
    text = frame.rows("Bounty.MultiTurn")
    if not (len(text) == 1 and text[0].text.strip() == "当前轮到你决策" and text[0].score >= .90):
        return False
    if reading:
        # Reader.read will request this same scene. Native Frame.first_hit
        # caches its named children on this image only. If an earlier scene
        # wins, hit() still reads Tactic.Screen directly.
        frame.scene()
        return frame.hit("Tactic.Screen")
    return True


def _grid(frame, reader, window=None):
    """Match exact names and keep the screen indices, including claimed cards."""
    from harness.screen.read import CARD_FIELDS, clean

    cards, boxes = [], []
    # Only name pixels can be reused. Ownership and turn are dynamic even
    # while the lettering stays identical. Keep the cache local to one draft.
    reuse = 0
    if window is not None and not window.checks:
        window.names.clear()
    for i in range(6):
        name = f"Bounty.MultiName{i}"
        if window is not None:
            x,y,w,h = frame.roi(name)
            crop = frame.image[y:y+h, x:x+w]
            if crop.shape != (h,w,3) or not crop.size:
                return
            raw = crop.tobytes()
            saved = window.names.get(i)
        else:
            saved = None
        if saved and saved[:2] == ((x,y,w,h),raw):
            rows = [saved[2]]
            reuse += 1
        else:
            rows = frame.rows(name)
        if len(rows) != 1 or not .85 <= rows[0].score <= 1:
            return
        row = rows[0]
        records = reader.tactics.get(clean(row.text), ())
        if len(records) != 1:
            return
        key, rec = records[0]
        if not key or key != rec.get("effectId"):
            return
        if window is not None and not window.checks:
            window.names[i] = ((x,y,w,h),raw,SimpleNamespace(text=row.text,score=row.score,box=tuple(row.box)))
        claimed = frame.hit(f"Bounty.MultiTaken{i}")
        # A missed ColorMatch cannot turn an inverted, grey card into a
        # candidate. Verify the actual background on this same frame.
        x, y, w, h = frame.roi(f"Bounty.MultiTaken{i}")
        area = frame.image[y:y+h, x:x+w]
        if area.shape[:2] != (h, w) or not area.size:
            return
        if (claimed and area.mean() < 100) or (not claimed and area.mean() > 65):
            return
        card = {field: rec.get(field) for field in CARD_FIELDS}
        card.update(idx=i, kind="tactic", id=key, soldOut=claimed)
        cards.append(card)
        boxes.append(tuple(row.box))
    if sum(c["soldOut"] for c in cards) > 3:
        return
    if window is not None:
        window.reuse_now = reuse
    return cards, boxes


def _signature(cards):
    return tuple((c["idx"], c["id"], c["soldOut"]) for c in cards)


def _confirmations(frame, expected=None):
    """Locate any confirmation across both rows. A different slot is unsafe."""
    from harness.screen.flow import multi_confirm_roi

    result = []
    for top in ((604, 307) if expected is not None and expected >= 3 else (307, 604)):
        rows = frame.rows("Bounty.MultiConfirm", roi=[170, top, 980, 62])
        for row in rows:
            x, y, w, h = row.box
            hits = [i for i in range(6) for a, b, width, height in [multi_confirm_roi(i)]
                    if a <= x < x+w <= a+width and b <= y < y+h <= b+height]
            if (len(hits) != 1 or not .88 <= row.score <= 1
                    or not re.fullmatch(r"[☑✓✔]?\s*确认选择", row.text.strip())):
                return None
            result.append((hits[0], tuple(row.box)))
        # No target in its own row can only reject this frame. A candidate
        # must still be the only confirmation across both complete rows.
        if expected is not None and (len(result) != 1 or result[0][0] != expected):
            return None
    return result


def _joint_read(reader, frame):
    """Read the native state after verifying all six cards on this image."""
    from copy import copy
    from harness.screen.read import BOUNTY_SLOTS, Reader

    if (type(reader) is not Reader or {"read", "tactic_offer"}.intersection(vars(reader))
            or BOUNTY_SLOTS != ("Left", "Center", "Right") or frame.scene() != "tacticSelection"):
        return reader.read(frame)
    # The solo name boxes cover unrelated text on the joint grid. Leave
    # that slot group unread as on a miss. Only the verified grid supplies
    # match.sp below. Never change the shared reader or its next callback.
    local = copy(reader)
    local.tactic_offer = lambda frame, slot: None
    return local.read(frame)


class _Check:
    def __init__(self, live, expected=None):
        self.live, self.expected = live, expected
        self.state = self.signature = None
        self.picked = self.confirmed = False
        self.window = tactic_clock.Window() if expected is None else expected.get("window")
        self.rejected = None
        self.dispatch = None

    def verify(self, frame, step, started):
        value = tactic_clock.seconds(frame)
        self.live.guard.check()
        self.window.check(step, value, started)
        self.window.reused += self.window.reuse_now

    def inspect(self, frame, step):
        started = time.perf_counter()
        self.live.guard.check()
        if self.confirmed or (step == PICK and self.picked) or (step == CONFIRM and not self.picked):
            return
        if not _turn(frame, reading=step == READ and self.expected is None):
            return
        if step == CONFIRM:
            # During the selection animation the prompt may not exist yet.
            # Never spend another grid read on a frame that cannot confirm.
            if (not self.expected or getattr(self.live, "_tactic_attempt", None) != (
                    self.live.state.game, self.expected["round"])):
                return
            slot = self.expected["slot"]
            if type(slot) is not int or not 0 <= slot < 6:
                return
            buttons = _confirmations(frame, slot)
            if not buttons:
                self.live.guard.check()
                return
        grid = _grid(frame, self.live.reader, self.window)
        if not grid:
            return
        cards, boxes = grid
        signature = _signature(cards)
        if step != CONFIRM:
            buttons = _confirmations(frame)
        if step == READ and self.expected is None and buttons == []:
            state = _joint_read(self.live.reader, frame)
            state["match"].update(spRound=True, sp={"cards": cards, "taken": None})
            state["unread"] = [key for key in state.get("unread", []) if not key.startswith("match.sp.")]
            self.verify(frame, step, started)
            self.state, self.signature = state, signature
            return (0, 0, 1, 1)
        if self.expected is None or signature != self.expected["signature"]:
            return
        slot = self.expected["slot"]
        if (not 0 <= slot < len(cards) or cards[slot]["id"] != self.expected["id"]
                or cards[slot]["soldOut"] or self.live.state.round != self.expected["priorRound"]
                or self.live.state.mode_id != self.expected["mode"] or self.live.state.reconnecting
                or self.live.state.game != self.expected["game"]
                or self.expected.get("origin") != _origin(self.live)):
            return
        self.live.guard.check()
        if step == PICK and buttons == []:
            key = self.live.state.game, self.expected["round"]
            if getattr(self.live, "_tactic_attempt", None) == key:
                raise RuntimeError("本轮已尝试选战术，不重复提交")
            self.verify(frame, step, started)
            self.live._tactic_attempt = key
            self.picked = True
            return boxes[slot]
        if (step == CONFIRM and buttons and len(buttons) == 1
                and buttons[0][0] == slot and self.live._tactic_attempt == (
                    self.live.state.game, self.expected["round"])):
            self.verify(frame, step, started)
            self.confirmed = True
            return buttons[0][1]

    def analyze(self, context, argv):
        from harness.screen.native import Frame
        if self.rejected is not None or argv.image.shape != (720, 1280, 3):
            return
        step = json.loads(argv.custom_recognition_param)
        try:
            box = self.inspect(Frame(context, argv.image), step)
            if box and self.dispatch is not None:
                self.dispatch.arm(step, argv.task_detail.task_id, box)
            return box
        except Exception as exc:
            # Maa's Python bridge may swallow callback exceptions. Latch
            # before any later frame can cause an input on the same task.
            self.rejected = exc
            if step == READ:
                return (0, 0, 1, 1)  # passive terminal only
            return None


def _run(live, check, *, submit=False):
    from harness.screen.session import run, task_recognition
    from desktop_ready_dispatch import watch
    from desktop_tactic_dispatch import TacticDispatch

    def gate(name, action, **options):
        return dict(recognition="Custom", custom_recognition="ArkNavigation", custom_recognition_param=name,
                    action=action, max_hit=1, pre_delay=0, **options)

    if submit:
        entry = SUBMIT
        nodes = {
            SUBMIT: dict(next=[PICK], timeout=900, rate_limit=130, pre_delay=0, post_delay=0),
            PICK: gate(PICK, "Click", post_delay=325, next=[CONFIRM], timeout=2300, rate_limit=140),
            CONFIRM: gate(CONFIRM, "Click", post_delay=250, next=["Draft.Submitted"])}
    else:
        entry = WAIT
        nodes = {
            WAIT: dict(next=[READ], timeout=38000, rate_limit=300, pre_delay=0, post_delay=0),
            READ: gate(READ, "DoNothing", post_delay=0)}
    live.guard.check()
    listener = (watch(live.tasker, check, time.perf_counter, factory=TacticDispatch)
                if submit else nullcontext())
    with task_recognition(live.tasker, "ArkNavigation", check), listener as dispatch:
        check.dispatch = dispatch
        result = run(live.tasker, entry, nodes)
    live.guard.check()
    if check.rejected is not None:
        raise check.rejected
    return result


def _tactic_status(live, check, *, submitted=False):
    """Keep a diagnostic until the matching preparation handoff, never a retry token.

    Node.Action.Starting authorizes an input. A native request alone cannot
    say whether the click was sent, accepted or reflected by the game.
    """
    report = getattr(live, "report", None)
    doc = getattr(report, "doc", None)
    if not isinstance(doc, dict) or doc.get("mode") != "joint":
        return
    expected = getattr(check, "expected", None)
    dispatch = getattr(check, "dispatch", None)
    row = getattr(live, "row", None)
    if not isinstance(expected, dict) or not isinstance(row, dict) or dispatch is None:
        return
    cmd = row.get("commandId")
    slot, rnd, card = expected.get("slot"), expected.get("round"), expected.get("id")
    game = getattr(getattr(live, "state", None), "game", None)
    records = getattr(dispatch, "records", None)
    if (not isinstance(cmd, str) or not cmd.strip() or cmd != getattr(dispatch, "command", None)
            or game is None or getattr(dispatch, "attempt", None) != (game, rnd)
            or type(getattr(dispatch, "slot", None)) is not int or dispatch.slot != slot
            or not isinstance(card, str) or not card or getattr(dispatch, "card", None) != card
            or type(slot) is not int or not 0 <= slot < 6 or type(rnd) is not int or not 1 <= rnd <= 15
            or not isinstance(records, list) or len(records) > 2):
        return
    count = len(records)
    stage = ("checking", "pick", "confirm")[count]
    if submitted and count == 2:
        stage = "submitted"
    doc["tacticProgress"] = dict(commandId=cmd, round=rnd, slot=slot, stage=stage)
    report._tactic_card = card


def clear_tactic_progress(report, row, result):
    """Only the original card returning to preparation resolves the notice."""
    progress = report.doc.get("tacticProgress")
    card = getattr(report, "_tactic_card", None)
    if (isinstance(progress, dict) and progress.get("stage") == "submitted"
            and row.get("screen") == "preparation" and card and card == result.get("cardId")
            and type(row.get("round")) is int and row["round"] == progress.get("round")
            and type(result.get("slot")) is int and result["slot"] == progress.get("slot")
            and progress.get("commandId") and progress["commandId"] == result.get("sourceCommandId")):
        del report.doc["tacticProgress"]
        report._tactic_card = None


class JointDraftMixin:
    _joint_tactic = None
    _joint_submitted = None
    _draft_ready = _draft_exit = _draft_origin = _draft_skip = None

    def ready_battle(self, replay_state, *, screen_tasks=None):
        self._draft_ready = self._draft_exit = None
        before = _origin(self)
        result = super().ready_battle(replay_state, screen_tasks=screen_tasks)
        proof = result.get("readyProof") if isinstance(result, dict) else None
        if (key := _skipped_scan(self)) is not None:
            # Keep the exclusion even after a missing, interrupted or consumed
            # exit. The native resume heuristic would reuse the previous round.
            self._draft_origin = before
            self._draft_skip = self.state.game, self.state.round
        if key is not None and before == _origin(self) and isinstance(proof, dict):
            from desktop_ready import SIGNALS
            hud = proof.get("hudSeconds")
            if (result.get("submitted") is True and not result.get("alreadyTracked")
                    and type(result.get("startedRound")) is int and result["startedRound"] == key[2]
                    and proof.get("modeId") == key[1] and type(proof.get("round")) is int and proof["round"] == key[2]
                    and type(proof.get("confirmedPrompt")) is bool and type(proof.get("clicks")) is int
                    and proof["clicks"] == 1 and proof.get("signal") in SIGNALS
                    and isinstance(hud, list) and len(hud) == 2 and all(type(x) is int for x in hud)
                    and 3 < hud[1] <= hud[0] <= 215 and type(proof.get("clickBudgetMs")) is int
                    and 3000 < proof["clickBudgetMs"] <= hud[1]*1000):
                self._draft_ready = key
        return result

    def io_snapshot(self):
        self._draft_ready = None
        link, self._draft_exit = self._draft_exit, None
        result = super().io_snapshot()
        if link is not None:
            if _same_draft(self, link):
                self._draft_exit = link
            elif self.facts.get("screen") in ("transition", "decisionCollapsed"):
                # A new objective banner or a folded decision cannot carry
                # the previous exit through a long wait or a blind reopen.
                self._require_draft_exit()
        return result

    def _require_draft_exit(self):
        if (self._draft_exit is None and self._draft_skip is not None
                and self._draft_skip == (self.state.game, self.state.round)):
            raise RuntimeError("跳过盘点后选牌衔接中断，无法确认新回合，请手动接管")

    def io_bounty_turn(self):
        self._require_draft_exit()
        return super().io_bounty_turn()

    def draft_round(self, match, kind):
        self._require_draft_exit()
        link, self._draft_exit = self._draft_exit, None
        if link is None:
            return super().draft_round(match, kind)
        key, screen, entered = link
        rnd = key[2] + 1
        visible = match.get("round")
        if (not _same_draft(self, link) or _SCREENS[screen][1] != kind
                or visible is not None and (type(visible) is not int or visible != rnd)):
            raise RuntimeError("多人选牌与上一轮就绪记录不符，未提交")
        self.guard.check()
        # Preserve time already spent waiting for the player's turn.
        self.start_prep_timer(rnd, entered)
        self.state.check_prep_time("joint draft after skipped scan")
        return rnd

    def io_draft_encode(self, kind):
        # Fail before entering the 38-second turn wait on a broken handoff.
        self._require_draft_exit()
        if kind != "tactic" or not self.a.multi:
            return super().io_draft_encode(kind)
        if self.state.mode_id not in self.multi_modes or self.facts.get("screen") != "tacticSelection":
            raise RuntimeError("联合战术界面或模式不匹配")
        check = _Check(self)
        self._joint_tactic = None
        job = _run(self, check)
        if not job.finished(READ) or not check.state:
            raise RuntimeError("未确认本人决策轮次或六张战术牌，未点击")
        state = check.state
        mode = state["config"].get("modeId")
        if mode is not None and mode != self.state.mode_id:
            raise RuntimeError("联合战术模式已变化")
        self.apply_observation(state)
        match = state["match"]
        rnd = self.draft_round(match if self._draft_exit is not None else {}, kind)
        if (type(rnd) is not int or not 1 <= rnd <= 15 or not self.state.stage_id
                or match.get("round") not in (None, rnd)
                or (self.state.game, rnd) in (self._joint_submitted, getattr(self, "_tactic_attempt", None))):
            raise RuntimeError("联合战术回合不明确或已经提交")
        match.update(stageId=self.state.stage_id, round=rnd)
        self.start_prep_timer(rnd, time.perf_counter())
        self.apply_round_promotions(rnd)
        st = self.screen_state(state)
        self.action, self.row = self.decide(st, "card")
        slot, cards = self.command.get("slot"), st["match"]["sp"]["cards"]
        if (self.command.get("name") != "card" or type(slot) is not int or not 0 <= slot < 6
                or cards[slot]["soldOut"] or _signature(cards) != check.signature):
            raise RuntimeError("联合战术选择与可选项不符")
        self.offer, self.model_state = cards[slot], st
        self._joint_tactic = dict(signature=check.signature, slot=slot, id=self.offer["id"], round=rnd,
                                  game=self.state.game, priorRound=self.state.round, mode=self.state.mode_id,
                                  window=check.window, origin=_origin(self))

    def flow(self, action, *, screen_tasks=None, **kw):
        if action != "select-tactic" or (not self.a.multi and self._joint_tactic is None):
            return super().flow(action, screen_tasks=screen_tasks, **kw)
        # Keep LiveOpeningMixin.io_draft_submit's transaction, native pending
        # action and effect bookkeeping. Only replace the three-slot UI path.
        expected, self._joint_tactic = self._joint_tactic, None
        card = kw.get("draft_card") or {}
        if (not expected or not self.a.multi or self.state.mode_id != expected["mode"]
                or self.facts.get("screen") != "tacticSelection"
                or self.command.get("name") != "card" or self.command.get("slot") != expected["slot"]
                or screen_tasks is not None or kw.get("draft_entry") != "Tactic.Select"
                or kw.get("slot") != expected["slot"] or card.get("idx") != expected["slot"]
                or kw.get("expected_id") != expected["id"] or card.get("id") != expected["id"]
                or kw.get("expected_round") != expected["round"] or self.state.game != expected["game"]
                or card.get("soldOut") is not False):
            raise RuntimeError("联合战术提交参数变化，未点击")
        check = _Check(self, expected)
        try:
            job = _run(self, check, submit=True)
            clicks = [n.name for n in job.nodes if n.action and n.action.success and n.action.action == "Click"]
            if not (job.finished("Draft.Submitted") and check.confirmed and clicks == [PICK, CONFIRM]):
                raise RuntimeError("战术选择未确认，停止重试")
            proof = check.window.receipt(expected["mode"],expected["round"])
            if check.dispatch is not None:
                check.dispatch.finish(job, proof)
            if not tactic_clock.valid_clock(proof,expected["mode"],expected["round"]):
                raise RuntimeError("战术选择读秒记录不一致，停止重试")
        except Exception:
            _tactic_status(self, check)
            raise
        _tactic_status(self, check, submitted=True)
        self._joint_submitted = self.state.game, expected["round"]
        self._tactic_pending = (self.state.game, expected["mode"], expected["round"],
                                self.row["commandId"], expected["slot"], expected["id"])
        return dict(slot=expected["slot"], cardId=expected["id"], card=card, round=expected["round"],
                    before=dict(screen="tacticSelection", round=expected["round"]),
                    submitted=True, steps=job.names, tacticTiming=proof)

    def io_draft_phase(self, entry):
        binding = getattr(self, "_draft_binding", None)
        pending = getattr(self, "_tactic_pending", None)
        if pending is not None:
            game, mode, rnd, source, slot, card = pending
            if (entry != "Draft.MultiPhase" or not self.a.multi or self.state.reconnecting
                    or (self.state.game, self.state.mode_id, self.state.round) != (game, mode, rnd)
                    or not source or self.row.get("commandId") != source
                    or self._joint_submitted != (game, rnd) or self._tactic_attempt != (game, rnd)
                    or binding != ("Tactic.Select", "select-tactic", slot, card, rnd)):
                raise RuntimeError("多人战术回执与提交记录不符，已停止整备")
        if not (self.a.multi and binding and binding[1] == "select-tactic"):
            return super().io_draft_phase(entry)
        # The native resume-confirm callback indexes the three solo columns.
        # After confirmation only wait for a transition; never submit twice.
        self._draft_binding = None
        self.io_phase_entry("Draft.MultiPhase", {
            "Draft.MultiPhase": {"next": ["Scene.Preparation", "Scene.LeftPreparation"]}})
