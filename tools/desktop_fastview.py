"""Read-only joint-mode optimizations for the desktop worker's ArkHarness session.

The engine owns screenshots, thresholds, actions and ledger reconciliation. Keep
only *complete* areas from the exact observation that opened this preparation.
"""
from contextlib import contextmanager
from copy import copy
from time import perf_counter


@contextmanager
def joint_facing_scan(enabled):
    """Limit the picker search to the exact rows and columns sampled by this reader."""
    if not enabled:
        yield False
        return
    from hashlib import sha256
    from pathlib import Path
    import numpy as np
    from harness.screen import deploy

    original = getattr(deploy, "facing_outline_center", None)
    try:
        digest = sha256(Path(deploy.__file__).read_bytes()).hexdigest()
    except (OSError, TypeError, AttributeError, ValueError):
        digest = None
    if (digest != "a2e49f485a77d5f284f7304fbec44e1f4df229f832a3b5e14076f951168480f8"
            or getattr(original, "__globals__", None) is not vars(deploy)):
        yield False
        return

    steps = np.array([4,8,12,16,22,28])
    inward = np.rint(steps[:,None]*np.arange(0.85,1.61,0.05)).astype(int)

    def scan(image, estimate):
        if (type(image) is not np.ndarray or image.dtype != np.uint8 or image.shape != (720,1280,3)
                or type(estimate) is not tuple or len(estimate) != 2
                or any(type(v) is not int for v in estimate)):
            return original(image, estimate)
        x, y = estimate
        if not (0 <= x < 1280 and 0 <= y < 720):
            return original(image, estimate)
        rows = np.arange(max(0,y-47), min(720,y+15))
        lo, hi = max(0,int(rows[0])-28), min(720,int(rows[-1])+29)
        # Test the horizontal +/-2 neighborhood once per pixel. Repeating a
        # boundary value (the original clip) cannot change a boolean OR.
        white = image[lo:hi].min(axis=2) >= 238
        wide = white.copy()
        for offset in (1,2):
            wide[:,offset:] |= white[:,:-offset]
            wide[:,:-offset] |= white[:,offset:]
        edges = []
        for side, start, end in ((1,x-270,x-125),(-1,x+125,x+270)):
            cols = np.arange(max(0,start), min(1280,end))
            if not len(cols):
                return None
            # Every candidate moves inward by 3..45 pixels, never past x.
            xx = cols[None,:,None] + side * inward[:,None,:]
            scores = []
            for direction in (-1,1):
                yy = np.clip(rows[None,:]+direction*steps[:,None], 0, 719) - lo
                hits = wide[yy[:,:,None,None],xx[:,None,:,:]]
                scores.append(hits.sum(axis=0,dtype=np.uint8).max(axis=-1))
            both = np.minimum(*scores)
            edges.append((both.max(axis=1), cols[both.argmax(axis=1)]))
        (a,left),(b,right) = edges
        valid = (a>=5) & (b>=5)
        if not valid.any():
            return None
        index = int(np.where(valid,a+b,0).argmax())
        return int((left[index]+right[index])//2), int(rows[index])

    deploy.facing_outline_center = scan
    try:
        yield True
    finally:
        deploy.facing_outline_center = original


@contextmanager
def joint_hand_scan(enabled):
    """Optimize only the known 720p full hand reader inside this worker."""
    if not enabled:
        yield False
        return
    from hashlib import sha256
    from pathlib import Path
    import numpy as np
    from harness.screen import hand
    from harness.screen.recognition import slot_scan

    original = hand.empty_slots
    try:
        digest = sha256(Path(slot_scan.__file__).read_bytes()).hexdigest()
    except (OSError, TypeError, ValueError):
        digest = None
    if (original is not slot_scan.empty_slots or
            digest != "62c651a7c6828c5522b195ac469b7d2c06c6d5bdc4076cdcbfc1defce8edaed6"):
        yield False
        return

    def scan(image, area, centers, indices=None):
        if (area != "hand" or type(image) is not np.ndarray or image.dtype != np.uint8
                or image.shape != (720,1280,3) or indices is not None
                or type(centers) not in (list,tuple) or len(centers) != 10
                or slot_scan.PATCHES.get(area) != (-24,-86,24,38)):
            return original(image, area, centers, indices)
        refs = slot_scan.empty_references(area)
        if type(refs) is not np.ndarray or refs.dtype != np.int16 or refs.shape != (1240,288,3):
            return original(image, area, centers, indices)
        atlas = refs.reshape(10,124,6,48,3).transpose(0,2,1,3,4)
        empty = []
        for slot, (x,y) in enumerate(centers):
            crop = image[y-86:y+38,x-24:x+24]
            if crop.shape != (124,48,3):
                continue
            # Same signed difference and all three channels. No pixel,
            # template or slot may be skipped, even after an earlier scan.
            delta = np.abs(crop-atlas[slot])
            diff = np.maximum(np.maximum(delta[...,0],delta[...,1]),delta[...,2])
            if np.any((diff.mean(axis=(1,2)) <= 3) & ((diff > 16).mean(axis=(1,2)) <= .035)):
                empty.append(slot)
        return empty

    hand.empty_slots = scan
    try:
        yield True
    finally:
        hand.empty_slots = original


def _opening_frame(live):
    state = live.state
    observed, image = live.reader.preparation_frame
    if (observed is not live.observed or image is None or live._collapsed is not None
            or state.dirty_areas or state.pending_action is not None or state.layout_step is not None
            or state.layout_before is not None or state.reconnecting):
        return None
    own = observed["self"]
    rnd = observed["match"]["round"]
    previous, _, _ = live._read_plan
    if (previous != rnd - 1 or state.round != rnd or state.holdings_round != previous
            or type(own.get("funds")) is not int or not own["shop"].get("slots")
            or own["shop"].get("rewardPending") or own["shop"].get("rewardOffer")
            or type(own.get("deployCap")) is not int or type(own.get("deployCount")) is not int
            or not 0 <= own["deployCount"] <= own["deployCap"]
            or own["deployCount"] != live.track.deployed_chess_count()):
        return None
    return image


def _confirmed(area, request, track):
    """Extra check for a partial scan. Never substitute a ledger guess."""
    if area == "hand":
        rows = request.hand["slots"]
        expected = {i: ("occupied", piece.id) if piece else ("empty", None)
                    for i, piece in enumerate(track.hand)}
        return {r["screenSlot"]: (r["status"], r.get("id")) for r in rows} == expected
    pieces = request.field["pieces"]
    return len(pieces) == len(track.board) and all(
        (old := track.board.get(f'{row["row"]},{row["col"]}')) is not None
        and old.id == row.get("id") and row.get("facing") and old.dir == row["facing"]
        for row in pieces)


@contextmanager
def _split_read(module, reader, image, track, stats):
    # ArkHarness constructs HoldingsRead inside scan_holdings, with no factory
    # argument. Scope this adapter to one synchronous call in the one-game worker.
    # The pipeline executes callbacks on its own thread. Match both object IDs.
    original = module.HoldingsRead

    class OpeningRead(original):
        def io_shop_frame(self, view, params):
            facts = self.facts
            if (self.reader is not reader or self.shop_frame is not image or view != "shopExpanded"
                    or not facts["board"] or not facts["hand"] or not facts["normalField"]
                    or not facts["expanded"] or facts["summons"]):
                return super().io_shop_frame(view, params)

            # Native io_shop_frame discards both areas on either miss. Run
            # its same two checks independently, once each, without any input.
            complete = []
            for area, attribute in (("board", "field"), ("hand", "hand")):
                probe = copy(self)
                probe.facts = dict(facts, board=area == "board", hand=area == "hand")
                original.io_shop_frame(probe, view, params)
                result = getattr(probe, attribute)
                if probe.facts["frameComplete"] and result is not None:
                    setattr(self, attribute, result)
                    complete.append(area)

            facts["frameComplete"] = len(complete) == 2
            if len(complete) == 1:
                # Keep the original phase anchors. HOLDINGS will collapse and
                # re-read the other area, then check round, funds, stage and
                # remaining deployment count before the atomic reconciliation.
                if _confirmed(complete[0], self, track):
                    facts[complete[0]] = False
                else:
                    self.field = self.hand = None
                    complete.clear()
            stats["shopFrameAreas"] = complete

    module.HoldingsRead = OpeningRead
    try:
        yield
    finally:
        module.HoldingsRead = original


def _reward_frame(live, previous, kind):
    """One short recognition-only task. No scene transitions or click nodes."""
    from harness.screen.native import completed_data
    from harness.screen.session import run, task_recognition
    from harness.screen.shop import ShopRewardObservation

    # Face classification can identify two different reward cards as the same
    # operator. Use the native name OCR fallback on a private reader. Never
    # modify the reader used for subsequent purchase/receipt validation.
    reader = copy(live.reader)
    reader.face_keys = {}
    check = ShopRewardObservation(reader, previous, live.gd.mode, kind)
    entry, target = "Desktop.ReadReward", "Desktop.RewardObservation"
    nodes = {
        entry: dict(next=[target], timeout=250, rate_limit=120, pre_delay=0, post_delay=0),
        target: dict(recognition="Custom", custom_recognition="ArkReadScreen",
                     custom_recognition_param="reward", pre_delay=0, post_delay=0),
    }
    with task_recognition(live.tasker, "ArkReadScreen", check):
        job = run(live.tasker, entry, nodes)
    if job.finished(target):
        result = completed_data(job.nodes, target)
        if result:
            return result.get("state")
    return None


def _reward_signature(observation, previous, kind):
    if not observation:
        return None
    own = observation["self"]
    shop = own["shop"]
    offer = shop.get("rewardOffer") or {}
    slots = shop.get("slots") or []
    if (observation["match"] != previous["match"] or not shop.get("rewardPending")
            or not offer.get("slots") or type(own.get("funds")) is not int
            or type(own.get("deployCount")) is not int
            or None in slots or [card for card in slots if not card["sold"]] != offer["slots"]
            or len({card.get("id") for card in offer["slots"]}) != len(offer["slots"])
            or any(not card.get("id") or card.get("kind") != kind or card.get("price") != 0
                   for card in offer["slots"])):
        return None
    return own["funds"], own["deployCount"], shop["slots"], offer


def _retry_reward(live, previous, kind):
    state = live.state
    reserve = 29 if state.round in (live.gd.boss_round, live.gd.hidden_round) else 15

    def enough_time():
        deadline = live.prep_deadline()
        return (deadline is not None and deadline - perf_counter() > reserve
                and state.clock_round == state.round == previous["match"]["round"]
                and state.pending_action is None and not state.reconnecting)

    if previous is None or not enough_time():
        return None
    live.guard.check()
    first = _reward_signature(_reward_frame(live, previous, kind), previous, kind)
    if first is None or not enough_time():
        return None
    live.guard.check()
    second = _reward_frame(live, previous, kind)
    live.guard.check()
    if enough_time() and first == _reward_signature(second, previous, kind):
        return second
    return None


def _supply_frame(live):
    """Observe the retry frame. Never forward a six-slot page to the solo flow."""
    from harness.screen.native import completed_data
    from harness.screen.read import ScreenRecognition, clean
    from harness.screen.session import run, task_recognition

    class SupplyCheck(ScreenRecognition):
        def observation(self, frame, state):
            evidence = {}
            if (not live.guard.pc and "equipmentOffers" in state
                    and state.get("config",{}).get("modeId")=="mode_multi_funny"):
                from desktop_mumu_supply_view import frame_result
                return frame_result(frame, self.reader, state)
            if "equipmentOffers" in state and live.guard.pc:
                # PC two-row offers have different target and confirmation
                # coordinates. Never hand their indices to the 3-slot flow.
                for i in range(6):
                    roi = [314 + (i % 3) * 308, 147 + (i // 3) * 267, 160, 51]
                    rows = frame.rows("Bounty.NameLeft", roi=roi)
                    name = clean("".join(r.text for r in rows))
                    ids = [key for kind, key, data in self.reader.shop_names.get(name, ())
                           if kind == "item" and not data.get("isGolden")]
                    if len(ids) == 1:
                        evidence[str(i)] = ids[0]
            return {"state": state, "grid": evidence}

    entry = "Desktop.ReadSupply"
    with task_recognition(live.tasker, "ArkReadScreen", SupplyCheck(live.reader)):
        job = run(live.tasker, entry, {entry: dict(next=["Screen.Read"], timeout=250,
                                                  pre_delay=0, post_delay=0)})
    if job.finished("Screen.Read"):
        return completed_data(job.nodes, "Screen.Read") or {}
    return {}


def _supply_retry(live, first, started):
    state = live.state
    mode = first["config"].get("modeId")
    if (first.get("equipmentOffers") != [] or not mode or mode != state.mode_id
            or not state.stage_id or not state.round):
        return first
    identity = (state.game, state.stage_id, state.mode_id, state.round)

    def allowed():
        return (perf_counter() - started < 2 and live.facts.get("screen") == "equipmentSelection"
                and identity == (state.game, state.stage_id, state.mode_id, state.round)
                and state.pending_action is None and not state.reconnecting
                and getattr(live, "_draft_binding", None) is None)

    if not allowed():
        return first
    live.guard.check()
    result = _supply_frame(live)
    live.guard.check()
    fresh = result.get("state") or {}
    if not allowed() or fresh.get("match") != first["match"] or fresh.get("config") != first["config"]:
        return first
    if (peer := result.get("peerSupply")) is not None:
        from desktop_mumu_supply_policy import candidates
        cards = candidates(peer)
        occupied = [c["idx"] for c in cards if c["soldOut"]]
        live.log(dict(screen="equipmentSelection",decision="supply observed",
                      result=dict(seconds=peer["seconds"],occupied=occupied,canClick=False,
                                  ids=[c["id"] for c in cards])))
        raise RuntimeError(f"道具补给由队友决策中，已占 {len(occupied)} 格，余 {peer['seconds']} 秒。尚未验证本人确认页，请接手")
    if result.get("grid"):
        live.log(dict(screen="equipmentSelection", decision="supply grid unsupported",
                      result={"observedOnly": result["grid"]}))
        return first
    return fresh if fresh.get("equipmentOffers") else first


class FastView:
    _supply_started = None

    def io_supply_encode(self):
        # The upstream method retains its original entered_at and owns the
        # single decision. Neither the encoder nor the submission is retried.
        self._supply_started = perf_counter() if self.a.multi else None
        try:
            return super().io_supply_encode()
        finally:
            self._supply_started = None

    def read_observation(self, *, screen_tasks=None, entry="ReadScreen"):
        started, self._supply_started = self._supply_started, None
        first = super().read_observation(screen_tasks=screen_tasks, entry=entry)
        if started is not None and entry == "ReadScreen" and screen_tasks is None:
            return _supply_retry(self, first, started)
        return first

    def io_holdings(self):
        if not self.a.multi or (image := _opening_frame(self)) is None:
            return super().io_holdings()
        from harness.screen import holdings
        stats = {}
        with _split_read(holdings, self.reader, image, self.track, stats):
            result = super().io_holdings()
        self._holdings.update(stats)
        return result

    def io_reward_entry(self):
        if not self.a.multi:
            return super().io_reward_entry()
        from harness.core.errors import Stop
        previous = self.observed
        kind = self.facts["rewardKind"] or "chess"
        try:
            return super().io_reward_entry()
        except Stop as error:
            if self.observed is not None or str(error) != f"No {kind} reward entry":
                raise
            recovered = _retry_reward(self, previous, kind)
            if recovered is None:
                raise
            self.observed = recovered
            self.log({"screen": "preparation", "round": self.state.round,
                      "decision": "reward reread", "result": {"kind": kind, "frames": 2}})
