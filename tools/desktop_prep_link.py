"""Bind battle, draft and shop continuations to the actual joint preparation HUD."""
from functools import wraps
from math import isfinite
from time import perf_counter


def remember(owner, link, second):
    game, mode, rnd, _, first = link
    owner._desktop_first_prep = (game, mode, rnd, first if second is None else second)


def _check_owner(owner, link):
    game, mode, rnd, _ = link
    state = owner.state
    if (owner._desktop_first_prep is not link or state.game != game or state.mode_id != mode
            or type(state.round) is not int or state.round not in (rnd-1, rnd)
            or type(state.clock_round) is not int or state.clock_round != rnd
            or type(state._deadline) not in (int, float) or not isfinite(state._deadline)):
        raise RuntimeError("多人整备回合或计时状态已变化，未更新阵容")


_DRAFT = {("Bounty.MultiSelect", "select-bounty"), ("Tactic.Select", "select-tactic"),
          ("Supply.Submit", "select-equipment")}


def _next(owner, previous):
    return ((getattr(owner, "facts", None) or {}).get("previous") == previous
            and getattr(owner, "clock", None) is not None)


def _identity(owner):
    s = owner.state
    if (not owner.a.multi or owner.facts.get("multi") is not True
            or owner.req.get("mode") != "joint" or not s.mode_id or s.reconnecting
            or type(s.round) is not int or not 1 <= s.round <= 15
            or type(s.clock_round) is not int or s.clock_round != s.round
            or type(s._deadline) not in (int, float) or not isfinite(s._deadline)):
        raise RuntimeError("多人整备未绑定本回合时限，已停止接管")
    limit = owner.gd.mode["rounds"].get(str(s.round), {}).get("prepTime")
    if type(limit) is not int or not 0 < limit <= 215:
        raise RuntimeError("多人整备时长配置无效")
    return s.game, s.mode_id, s.round, limit


def _tighten(owner, identity, started, seconds, phase):
    owner.guard.check()
    if identity != _identity(owner):
        raise RuntimeError("多人整备期间对局发生变化，已停止接管")
    _, _, rnd, limit = identity
    before = owner.state._deadline
    if seconds is not None:
        if type(seconds) is not int or not 0 <= seconds <= limit:
            raise RuntimeError("多人整备倒计时超出本回合范围")
        owner.start_prep_timer(rnd, started, seconds)
    elif phase == "draft" or owner.prep_deadline() is None:
        raise RuntimeError("无法核实本回合整备剩余时间")
    deadline = owner.prep_deadline()
    if (type(deadline) not in (int,float) or not isfinite(deadline)
            or deadline > before or seconds is not None and deadline > started + seconds):
        raise RuntimeError("多人整备时限更新异常，已停止接管")
    report = getattr(owner, "report", None)
    if report is not None:
        stats = report.doc.setdefault("prepClockChecks", {})
        stats[phase] = stats.get(phase, 0) + 1
        if seconds is None:
            stats["unread"] = stats.get("unread", 0) + 1
        if before - deadline >= 1:
            stats["shortened"] = stats.get("shortened", 0) + 1
            stats["maxCutSec"] = max(stats.get("maxCutSec", 0), round(before-deadline, 3))
    owner.state.check_prep_time("joint " + phase)


def _draft_hud(owner, identity):
    """Single passive observation before Shop.EnterExpanded can open a panel."""
    from harness.screen.native import Frame
    from harness.screen.read import integer
    from harness.screen.session import run, task_recognition
    from harness.screen.state import screen_snapshot
    from desktop_recovery import _check_decision, _joint_mode, _standard_adb

    game, mode, rnd, _ = identity
    name = "Desktop.DraftHud"

    class Check:
        calls = 0
        seconds = error = None

        def analyze(self, context, argv):
            self.calls += 1
            try:
                frame = Frame(context, argv.image)
                snap = screen_snapshot(frame)
                if _standard_adb(owner):
                    _check_decision(frame, snap.get("screen"))
                if (snap.get("screen") != "preparation" or snap.get("canReady") is not True
                        or type(snap.get("round")) is not int or snap["round"] != rnd
                        or frame.hit("Recovery.Notice")):
                    raise RuntimeError("选牌后整备回合或画面不一致，未打开商店")
                _joint_mode(frame, mode)
                from desktop_pc_continuity import check as check_map
                check_map(owner, frame, "draft")
                self.seconds = integer(frame.text("Screen.PrepSeconds", min_score=.95))
            except Exception as exc:
                self.error = exc
            # Complete on the first capture, including a negative check.
            return (0, 0, 1, 1)

    check = Check()
    owner.guard.check()
    owner.state.check_prep_time("joint draft")
    started = perf_counter()
    node = dict(recognition="Custom", custom_recognition="ArkNavigation",
                custom_recognition_param=name, action="DoNothing", pre_delay=0, post_delay=0, next=[])
    with task_recognition(owner.tasker, "ArkNavigation", check):
        job = run(owner.tasker, name, {name: node})
    owner.guard.check()
    if check.error is not None:
        raise check.error
    if check.calls != 1 or not job.finished(name):
        raise RuntimeError("选牌后整备画面未核实，未打开商店")
    _tighten(owner, identity, started, check.seconds, "draft")
    owner._desktop_first_prep = (game, mode, rnd, check.seconds)


class PrepLink:
    _desktop_first_prep = None
    _desktop_draft = None
    _desktop_reward = None

    def io_equip_reward(self, command):
        if getattr(self, "req", {}).get("mode") != "joint":
            return super().io_equip_reward(command)
        from desktop_equipment_reward import ERROR, remember
        if command or self.state.pending_equipment_reward is not None:
            raise RuntimeError(ERROR)
        super().io_equip_reward(command)
        remember(self, _identity)

    def io_closed_reward(self, consume_target):
        if getattr(self, "req", {}).get("mode") != "joint":
            return super().io_closed_reward(consume_target)
        from desktop_equipment_reward import recover
        return recover(self, consume_target, _identity)

    def io_reward_entry(self):
        if (getattr(self, "req", {}).get("mode") == "joint"
                and self.state.pending_equipment_reward is not None):
            from desktop_equipment_reward import read_offer
            return read_offer(self, _identity)
        return super().io_reward_entry()

    def io_reward_decide(self):
        from desktop_coupon import active
        plan = active(self)
        if plan:
            return plan.decide(self)
        return super().io_reward_decide()

    def refresh_holdings(self, s, board, **kwargs):
        original = super().refresh_holdings
        if getattr(self, "_coupon_scan", None) is None:
            return original(s, board, **kwargs)
        from desktop_coupon import reconcile
        return reconcile(self, s, lambda: original(s, board, **kwargs))

    def io_reward_submit(self, decision, consume_target):
        self._desktop_reward = None
        if (getattr(self, "req", {}).get("mode") == "joint"
                and (decision in ("equipment reward", "pager reward") or consume_target
                     or getattr(self.state, "pending_equipment_reward", None) is not None)):
            from desktop_equipment_reward import submit
            return submit(self, decision, consume_target, _identity)
        before = None
        if (getattr(self, "clock", None) is not None and decision == "recruitment reward"
                and not consume_target and self.state.prep_round != self.state.round):
            before = _identity(self)
        if (getattr(self, "clock", None) is not None and decision == "recruitment reward"
                and not consume_target and self.req.get("device") in ("adb", "pc")):
            from desktop_reward import submit_joint
            key = before or _identity(self)
            receipt = submit_joint(self, key, _identity)
            if _identity(self) != key:
                raise RuntimeError("免费招募后对局已变化，已停止接管")
        else:
            receipt = super().io_reward_submit(decision, consume_target)
        # A free pick may arrive before Prep.Init has run for this round.
        if (before is not None and isinstance(receipt, dict) and receipt.get("submitted") is True
                and type(receipt.get("round")) is int and receipt["round"] == before[2]
                and receipt.get("id") == self.offer["id"] and before == _identity(self)):
            self._desktop_reward = before
        return receipt

    def io_draft_phase(self, entry):
        if not _next(self, "Draft.Next"):
            return super().io_draft_phase(entry)
        self.guard.check()
        key = _identity(self)
        bound = getattr(self, "_draft_binding", None)
        if (entry != "Draft.MultiPhase" or not isinstance(bound, tuple) or len(bound) != 5
                or bound[:2] not in _DRAFT or type(bound[4]) is not int or bound[4] != key[2]
                or self._desktop_first_prep is not None):
            raise RuntimeError("选牌回执与当前多人回合不符，未继续整备")
        self._desktop_draft = None
        result = super().io_draft_phase(entry)
        if self._draft_binding is not None or key != _identity(self):
            raise RuntimeError("选牌后对局状态发生变化，未继续整备")
        self._desktop_draft = key
        return result

    def io_shop_entry(self, entry):
        if _next(self, "Prep.BoardNext") and entry == "Shop.EnterExpanded":
            from desktop_shop_window import expand
            return expand(self, super().io_shop_entry, entry)
        if _next(self, "Draft.Next"):
            key, self._desktop_draft = self._desktop_draft, None
            if (entry != "Shop.EnterExpanded" or self.facts.get("phaseNode") != "Scene.Preparation"
                    or key != _identity(self) or self._desktop_first_prep is not None):
                raise RuntimeError("选牌后整备状态未核实，未打开商店")
            _draft_hud(self, key)
        return super().io_shop_entry(entry)

    def read_observation(self, *, screen_tasks=None, entry="ReadScreen"):
        self._prep_evidence = None
        read = super().read_observation
        prep = entry == "Screen.ReadPreparation"
        facts = getattr(self, "facts", None) or {}
        joint = (getattr(self, "req", None) or {}).get("mode") == "joint" and facts.get("multi") is True
        attaching = joint and (entry == "Screen.ReadRoster" or
                               entry == "ReadScreen" and facts.get("start") == "attach")
        if not prep and not attaching:
            return read(screen_tasks=screen_tasks, entry=entry)
        from desktop_recovery import _check_decision, _joint_mode, _own_hud, _standard_adb
        link = self._desktop_first_prep if prep else None
        standard_adb = _standard_adb(self)
        # Equipment picks return to the main dispatch loop. The next full
        # preparation read must reject the same lingering reward page, too.
        chain = getattr(self, "_joint_reward_chain", None)
        after_equipment = (prep and joint and _next(self, "Live.Yield") and isinstance(chain, dict)
                           and chain.get("equipment") is True and chain.get("key", ())[:3] ==
                           (self.state.game, self.state.mode_id, self.state.round))
        from desktop_coupon import active, observe
        coupon = prep and joint and active(self)
        shop = prep and (_next(self, "Prep.ShopNext") or after_equipment or coupon)
        initial = not shop and link is None
        if prep:
            reward, self._desktop_reward = self._desktop_reward, None
        if shop:
            identity = _identity(self)
            if link is not None or (self.state.prep_round != self.state.round and reward != identity):
                raise RuntimeError("商店与整备回合不一致，未更新阵容")
            self.state.check_prep_time("joint shop")
        elif initial and not (joint or standard_adb):
            return read(screen_tasks=screen_tasks, entry=entry)
        self.guard.check()
        if link is not None:
            _check_owner(self, link)
        if not initial:
            from harness.screen.read import integer
            _, mode, rnd, last = identity if shop else link
        reader = self.reader
        import desktop_pc_continuity as continuity
        map_key = continuity.binding(self) if prep else None
        local = "read" in vars(reader)
        original = reader.read
        observations = []
        rejected = None

        @wraps(original)
        def checked(frame):
            nonlocal rejected
            if rejected is not None:
                raise rejected
            try:
                # Observe.Scene, both attachment reads and the shop use separate
                # captures. No previous frame proves who owns this one.
                if standard_adb and prep:
                    _check_decision(frame, "preparation")
                if initial:
                    _own_hud(frame, check_ready=attaching)
                    if attaching and frame.scene() != "preparation":
                        raise RuntimeError("多人接管读图已离开整备页，未更新阵容")
                else:
                    # _joint_mode already checks the spectator tile.
                    if frame.scene() != "preparation" or observations:
                        raise RuntimeError("多人整备画面无法唯一核实，未更新阵容")
                    _joint_mode(frame, mode)
                    observations.append(integer(frame.text("Screen.PrepSeconds", min_score=.95)))
                if map_key is not None:
                    continuity.check(self, frame, "shop" if shop else "prep", key=map_key)
            except Exception as exc:
                rejected = exc
                raise
            if capture is not None:
                return capture.read(original, frame, observations[0] if observations else None)
            return original(frame)

        previous = None
        for attempt in range(2):
            from desktop_prep_evidence import Capture
            self._prep_evidence = None
            capture = Capture(self) if prep and joint else None
            started = perf_counter()
            reader.read = checked
            try:
                result = read(screen_tasks=screen_tasks, entry=entry)
            finally:
                if local:
                    reader.read = original
                else:
                    del reader.read
            self.guard.check()
            if rejected is not None:
                raise rejected
            if capture is not None:
                capture.bind(result)
            if initial:
                return result
            if not shop:
                _check_owner(self, link)
            current = result["match"].get("round")
            if (len(observations) != 1 or type(current) is not int or current != rnd
                    or result["config"].get("modeId") != mode):
                raise RuntimeError("多人整备读图与当前回合或模式不一致，未更新阵容")
            # Missing digits never reset a running clock.
            seconds = observations[0]
            if not shop:
                break
            _tighten(self, identity, started, seconds, "shop")
            if coupon:
                if not observe(self, result, identity, seconds, previous):
                    return result
                previous = seconds
                observations.clear()
                continue
            if not getattr(self, "_joint_reward_chain", None):
                return result
            from desktop_reward import recheck_joint
            if not recheck_joint(self, identity, result, seconds, previous):
                if getattr(self, "_coupon_scan", None) is not None and self._joint_reward_chain is not None:
                    raise RuntimeError("促销券领取后仍有未确认的奖励，未继续选取")
                return result
            if attempt:
                raise RuntimeError("免费招募复查后仍未核实换页，未重复选卡")
            previous = seconds
            observations.clear()
        if seconds is not None:
            if not 0 <= seconds <= last:
                raise RuntimeError("多人整备读图倒计时回退，未更新阵容")
            self.start_prep_timer(rnd, started, seconds)
        self._desktop_first_prep = None
        supply = getattr(self, "_supply_pending", None)
        if supply is not None:
            supply.same_round()
            if (supply.next != "preparation" or supply.rnd != rnd or self.facts.get("previous") != "Draft.Next"
                    or type(seconds) is not int or not 0 < seconds <= last):
                raise RuntimeError("机密商店后整备时间和回合不一致，未确认入库")
            supply.hud = (last, seconds)
            supply.next = "holdings"
        pending = getattr(self, "_tactic_pending", None)
        if pending is not None:
            self._tactic_pending = None
            if (pending[:3] != (self.state.game, mode, rnd) or self.state.reconnecting
                    or self.state.round != rnd or self.facts.get("previous") != "Draft.Next"
                    or self._joint_submitted != (self.state.game, rnd)
                    or self._tactic_attempt != (self.state.game, rnd)
                    or type(seconds) is not int or not 0 < seconds <= last):
                raise RuntimeError("战术选择后整备与原对局不符，已停止接管")
            self.guard.check()
            self.log(dict(decision="tactic handoff", round=rnd, screen="preparation",
                          result=dict(modeId=mode, sourceCommandId=pending[3], slot=pending[4], cardId=pending[5],
                                      entrySeconds=last, readSeconds=seconds)))
        return result
