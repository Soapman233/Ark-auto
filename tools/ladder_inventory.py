"""Incremental ArkHarness holdings reads, scoped to a single Live reader.

The native pipeline owns all input, HUD checks, recovery and atomic reconciliation.
Nothing here reads a device, persists a frame, or advances a reward dialog.
"""

from dataclasses import dataclass, field
from functools import wraps
from time import perf_counter


def _piece(piece):
    return (piece.uid, piece.id) if piece is not None else None


def _precise_level(identity, reader, frame):
    if (identity.get('id') or identity.get('kind','chess')!='chess' or not identity.get('baseId')
            or not identity.get('name') or len(identity.get('candidateIds',()))!=2):
        return identity
    rows=reader.shop_names.get(identity['name'],[])
    levels={str(row.get('status',{}).get('level')):cid for kind,cid,row in rows
            if kind=='chess' and cid in identity['candidateIds']}
    node='Board.OperatorLevel'
    if set(levels)!={'1','60'} or list(frame.roi(node))!=[110,216,50,32]:
        return identity
    original=frame.rows(node)
    if any(r.score>=.90 for r in original):
        return identity
    values=[]
    for roi in ([108,214,54,36],[110,217,46,30],[110,215,42,34]):
        rows=frame.rows(node,roi=roi,only_rec=True)
        if len(rows)==1 and rows[0].score>=.96:
            values.append(rows[0].text)
    if len(values)>=2 and len(set(values))==1 and values[0] in levels:
        exact=levels[values[0]]
        return dict(identity,id=exact,candidateIds=[exact],levelRechecked=True)
    return identity


def install_level_reader(board_read):
    original=board_read.chess_identity
    if getattr(original,'_level_reader',False):
        return

    @wraps(original)
    def read(reader,frame):
        identity=original(reader,frame)
        found=_precise_level(identity,reader,frame)
        if found.get('levelRechecked'):
            print('详情等级交叉确认',found['name'],found['id'],flush=True)
        elif (identity.get('name') and not identity.get('id') and len(identity.get('candidateIds',()))==2):
            # Only the operator name and level. No full screen or player data.
            import cv2
            from pathlib import Path
            crop=frame.image[168:264,:268]
            path=Path(__file__).resolve().parents[1]/'.runtime/ladder/ambiguous-level.png'
            if crop.size and path.parent.is_dir():
                cv2.imwrite(str(path),crop)
        return found

    read._level_reader=True
    board_read.chess_identity=read


def _recheck_identity(field, inspect):
    """Reopen one ambiguous details panel, preserving original geometry and facing."""
    unclear=[p for p in field["pieces"] if not p.get("id")]
    if len(unclear)!=1 or field.get("unreadTiles"):
        return False
    old=unclear[0]
    if (old.get("source")!="details" or old.get("kind","chess")!="chess"
            or not old.get("name") or not old.get("baseId") or len(old.get("candidateIds",()))<2):
        return False
    tile=old["row"],old["col"]
    hud=field["round"],field["funds"],field["remaining"]
    if any(type(x) is not int or x<0 for x in (*tile,*hud)):
        return False
    fresh=inspect([tile],hud).get(tile)
    if (not fresh or fresh.get("kind","chess")!="chess" or fresh.get("name")!=old["name"]
            or fresh.get("baseId")!=old["baseId"] or fresh.get("id") not in old["candidateIds"]
            or fresh.get("candidateIds")!=[fresh.get("id")]):
        return False
    old.update(id=fresh["id"],candidateIds=fresh["candidateIds"])
    return True


def _key(live, observation):
    match = observation["match"]
    return (live.state.game, live.state.mode_id, match["stageId"], match["round"])


@dataclass
class _Verified:
    key: tuple
    board: dict = field(default_factory=dict)
    hand: tuple = ()
    rack: tuple = ()

    def update(self, track, reads, rack_slots):
        # Never turn a predicted purchase or a projected move into a verified ID.
        if "board" in reads:
            self.board = {k: _piece(p) for k, p in track.board.items() if p.kind == "chess"}
        if "hand" in reads:
            self.hand = tuple(map(_piece, track.hand))
        if "temp" in reads:
            if rack_slots is None:
                self.rack = tuple(map(_piece, track.temp[:5]))
            elif self.rack:
                self.rack = tuple(_piece(track.temp[i]) if i in rack_slots else p
                                  for i, p in enumerate(self.rack))


@dataclass
class _Rewards:
    key: tuple
    ids: list = field(default_factory=list)
    areas: set = field(default_factory=set)

    def add(self, live, cid):
        self.ids.append(cid)
        self.areas.update(live.state.dirty_areas)
        self.areas.add("hand")
        # ArkHarness intentionally leaves reward gains unprojected until the
        # picker closes. Two identical picks can merge with a fielded copy even
        # when neither individual receipt would have dirtied the board.
        gd = live.gd
        if gd.is_golden(cid):
            return
        base = gd.base_id_of(cid)
        need = gd.merge_count(base)
        gains = sum(not gd.is_golden(i) and gd.base_id_of(i) == base for i in self.ids)
        if gains < 2 or need <= 1:
            return
        sources = [loc for loc in live.track._chess_locs()
                   if not gd.is_golden(loc["piece"].id) and gd.base_id_of(loc["piece"].id) == base]
        if len(sources) + gains >= need:
            if any(loc["area"] == "board" for loc in sources):
                self.areas.add("board")
            if any(loc["piece"].items for loc in sources):
                self.areas.add("temp")
                live.state.dirty_rack_slot = None


def _indexed(rows, size):
    out = {}
    for row in rows:
        slot = row.get("screenSlot")
        if type(slot) is not int or not 0 <= slot < size or slot in out:
            return {}
        if not ((row.get("status") == "empty" and row.get("id") is None)
                or (row.get("status") == "occupied" and row.get("id"))):
            return {}
        out[slot] = row
    return out


def _join(known, observed):
    # Keep malformed or incomplete reads visible to the native reconciler.
    rows = list(known.values()) + list(observed["slots"])
    return dict(observed, slots=sorted(rows, key=lambda row: row["screenSlot"]))


@dataclass
class _Scan:
    frame: object
    track: object
    verified: _Verified
    board_clean: bool
    stats: dict = field(default_factory=dict)
    hand: dict = field(default_factory=dict)
    detail_only: bool = False

    def matching_board(self):
        if not self.board_clean:
            return {}
        return {tuple(map(int, k.split(","))): p.id for k, p in self.track.board.items()
                if p.kind == "chess" and self.verified.board.get(k) == _piece(p)}

    def stable_hand(self, rows):
        # For mixed views keep only identities also verified at this very
        # position. Reopen any new, moved, merged, or just-emptied positions.
        return {i: row for i, row in rows.items() if i < len(self.verified.hand)
                and self.verified.hand[i] == _piece(self.track.hand[i])
                and row.get("id") == getattr(self.track.hand[i], "id", None)}


class _IncrementalRead:
    """One frame can finish either region independently of the other."""

    def _scope(self):
        scope = getattr(self.reader, "_ladder_inventory", None)
        if scope is not None and not scope.detail_only and self.shop_frame is scope.frame:
            return scope
        return None

    def _board_hints(self, view, params, stable):
        """Carry exact fresh tile matches into the second, collapsed view."""
        from harness.screen.board.field import confident_operator, field_identity
        from harness.screen.board_read import board_points

        h = self._holdings
        stage = self.board["stageId"]
        model = h.recognizer()
        if (model is None or view not in self.board["views"]
                or not (model.is_validated(stage) or stage in params["assistStages"])):
            return {}
        points = board_points(self.board, h.deployment_tiles(self.reader.stages[stage], "normal"), view=view)
        # ArkHarness caches deployment_rows by calibration and exact frame bytes.
        rows = h.deployment_rows(model, self.reader, self.shop_frame, stage, points, params, view=view)
        hints = {}
        for row in rows:
            tile = row["row"], row["col"]
            if (tile in stable and row.get("occupied") and confident_operator(row, params["identity"])
                    and row.get("tier_confidence", 0) >= params["identity"]
                    and (field_identity(self.reader, row) or {}).get("id") == stable[tile]):
                hints[tile] = stable[tile]
        return hints

    def io_shop_frame(self, view, params):
        scope = self._scope()
        if scope is None or view != "shopExpanded" or self.facts["summons"]:
            return super().io_shop_frame(view, params)
        want_hand = self.facts["hand"]
        self.facts["hand"] = False
        saved = self.saved_ids
        stable = {}
        try:
            if self.facts["board"] and not saved:
                # On assist maps allow a *fresh* exact variant match at the
                # previous verified UID. Never lower the confidence threshold.
                self.saved_ids = stable = scope.matching_board()
                if self.saved_ids:
                    params = dict(params, corroboratedIdentity=params["identity"])
                    scope.stats["boardHints"] = len(self.saved_ids)
            super().io_shop_frame(view, params)
        finally:
            self.facts["hand"] = want_hand
            self.saved_ids = saved
        if self.field is not None:
            self.facts["board"] = False
            scope.stats["boardFrame"] = True
        elif stable:
            self.saved_ids = self._board_hints(view, params, stable)
            scope.stats["boardFrameTiles"] = len(self.saved_ids)
        if want_hand:
            h = self._holdings
            rows = _indexed(h.bench_matches(self.reader, self.shop_frame, view=view,
                                             reviewed=self.reviewed), h.HAND)
            stable = scope.stable_hand(rows)
            # A single expanded frame can mistake a golden copy for its
            # ordinary variant. Recheck every contradiction, and accept only
            # previously verified slots when the adjacent field failed.
            conflict = any(scope.track.hand[i] is not None
                           and scope.track.hand[i].id != row.get("id") for i, row in rows.items())
            if len(rows) == h.HAND and not conflict and (not self.facts["board"] or len(stable) == h.HAND):
                self.hand = dict(round=self.view["round"], funds=self.view["funds"],
                                 stageId=self.board["stageId"], remaining=self.deploy_cap - self.deployed,
                                 slots=[rows[i] for i in range(h.HAND)])
                self.facts["hand"] = False
                scope.stats["handFrameSlots"] = h.HAND
            else:
                scope.hand = stable
                scope.stats["handFrameSlots"] = len(scope.hand)
        self.facts["frameComplete"] = not (self.facts["board"] or self.facts["hand"])

    def io_board(self):
        super().io_board()
        check=getattr(self.reader,"_ladder_check_board",None)
        if check and self.field:
            check(self.field)

    def io_hand(self):
        scope = self._scope()
        if scope is None or not scope.hand:
            return super().io_hand()
        h = self._holdings
        if self.bare:
            # A collapsed board frame may have newer positive evidence.
            for i, row in _indexed(self.bare.get("bench", ()), h.HAND).items():
                if i in scope.hand and row.get("id") != scope.hand[i].get("id"):
                    del scope.hand[i]
            scope.stats["handFrameSlots"] = len(scope.hand)
        missing = [i for i in range(h.HAND) if i not in scope.hand]
        hand = h.read_hand(self.tasker, self.reader, indices=missing, skip_bare=True,
                           known_summons=self.summons, bare=self.bare, reviewed=self.reviewed)
        if hand["remaining"] != self.deploy_cap - self.deployed:
            raise RuntimeError("Deployment changed during incremental hand read")
        self.hand = _join(scope.hand, hand)
        self.phases.append(self.hand)

    def io_items(self):
        scope = self._scope()
        if (scope is None or not self.facts["expanded"] or self.rack_slots is not None
                or self.facts["summons"] or len(self.phases) != 1):
            return super().io_items()
        h = self._holdings
        centers = self.reader.slots["equipment"]["centersByView"]["shopExpanded"]
        if len(centers) != h.TEMP or self._equipment.equipment_recognizer() is None:
            return super().io_items()
        # Identical normal and golden item icons prohibit ID inference here.
        # Only skip slots both empty in the ledger and >=.995 empty now.
        empty = self._equipment.empty_rack_slots(self.shop_frame, centers)
        known = {i: dict(self._equipment.empty_slot_row(i), source="rack_occupancy")
                 for i in empty if i in range(h.TEMP) and scope.track.temp[i] is None
                 and (not scope.verified.rack or scope.verified.rack[i] is None)}
        if not known:
            return super().io_items()
        scope.stats["rackFrameSlots"] = len(known)
        missing = [i for i in range(h.TEMP) if i not in known]
        hud = self.view["round"], self.view["funds"]
        if missing:
            observed = h.read_equipment_slots(self.tasker, self.reader, missing,
                                               skip_bare=True, expanded_hud=hud)
        else:
            observed = dict(round=hud[0], funds=hud[1], slots=[])
        self.temp = _join(known, observed)
        self.phases.append(self.temp)


def _install_details(module, node, recognizer, label, delays):
    """Trim idle time only on ordinary, positive-occupancy detail inspections.

    The outer dispatch and the inner sequence run on different threads. Resolve
    the reader from the active task binding, never from global or thread-local
    state. Keep the stock recovery/empty-panel paths and every recognition gate.
    """
    original = module.run_task
    if getattr(original, "_ladder_details", False) is True:
        return

    @wraps(original)
    def run(tasker, entry, override=None):
        if entry != node or override is not None:
            return original(tasker, entry, override)
        session = getattr(tasker, "screen_recognizers", None)
        binding = getattr(session, "_recognizers", {}).get(recognizer)
        active = getattr(binding, "active", None)
        scope = getattr(getattr(active, "reader", None), "_ladder_inventory", None)
        if scope is None or getattr(active, "allow_missing", False):
            return original(tasker, entry, override)
        started = perf_counter()
        stats = scope.stats
        stats[label] = stats.get(label, 0) + 1
        active._ladder_early_read = True
        try:
            return original(tasker, entry, delays)
        finally:
            del active._ladder_early_read
            stats[label + "Ms"] = stats.get(label + "Ms", 0) + round(1000 * (perf_counter() - started))

    run._ladder_details = True
    module.run_task = run


def _install_hand_guard(hand):
    """Allow one additional passive read if a just-opened hand panel is incomplete."""
    original = hand.HandRecognition.analyze
    if getattr(original, "_ladder_guard", False):
        return

    @wraps(original)
    def analyze(self, context, argv):
        result = original(self, context, argv)
        if (getattr(self, "_ladder_early_read", False)
                and getattr(argv, "node_name", None) == "Hand.ReadDetails"):
            self._ladder_early_read = False
            detail = getattr(result, "detail", None) or {}
            if not detail.get("id"):
                # The same native node retries with a fresh frame. No second
                # pick and no premature dismissal of an unreadable panel.
                stats = self.reader._ladder_inventory.stats
                stats["handRechecks"] = stats.get("handRechecks", 0) + 1
                return None
        return result

    analyze._ladder_guard = True
    hand.HandRecognition.analyze = analyze


def _install(holdings, equipment):
    # ArkHarness constructs requests inside scan_holdings. Its callbacks can
    # change threads, so scope by reader + exact frame, never a global session.
    if issubclass(holdings.HoldingsRead, _IncrementalRead):
        return

    class Request(_IncrementalRead, holdings.HoldingsRead):
        _holdings = holdings
        _equipment = equipment

    holdings.HoldingsRead = Request


def _install_inspections(board, hand):
    # Leave the board opening delay unchanged for the name/level animation.
    # The next pick already waits for the previous details to disappear.
    _install_hand_guard(hand)
    _install_details(board, "BoardRead.Inspect", "ArkBoardRead", "boardDetails",
                     {"BoardRead.ReadDetails": {"pre_delay": 0, "post_delay": 120}})
    _install_details(hand, "Hand.Inspect", "ArkHand", "handDetails",
                     {"Hand.Pick": {"post_delay": 320}})


class InventoryMixin:
    """Place before Live in the worker's method resolution order."""

    _inventory_verified = None
    _inventory_rewards = None

    def io_reward_submit(self, decision, consume_target):
        receipt = super().io_reward_submit(decision, consume_target)
        if (decision == "recruitment reward" and not consume_target and receipt
                and receipt.get("submitted") is True and receipt.get("kind") == "chess"
                and receipt.get("price") == 0 and receipt.get("round") == self.state.round
                and receipt.get("id") and receipt["id"] == self.offer["id"]):
            key = _key(self, self.observed)
            if not self._inventory_rewards or self._inventory_rewards.key != key:
                self._inventory_rewards = _Rewards(key)
            batch = self._inventory_rewards
            prior_slot = self.state.dirty_rack_slot
            batch.add(self, receipt["id"])
            missing = batch.areas.difference(self.state.dirty_areas)
            if missing:
                self.mark_holdings_dirty(*missing)
            if missing or prior_slot != self.state.dirty_rack_slot:
                self.save()
        return receipt

    def _inventory_scan(self, s, board, previous, plan, force, shop_view):
        me = s["self"]
        shop = me["shop"]
        obs, image = getattr(self.reader, "preparation_frame", (None, None))
        rnd = s["match"]["round"]
        if (force or shop_view is not None or obs is not s or getattr(image, "shape", ()) != (720, 1280, 3)
                or not shop.get("slots") or shop.get("rewardPending") or shop.get("rewardOffer")
                or self.state.round != rnd or getattr(self.state, "reconnecting", False)
                or (s.get("config") or {}).get("modeId") not in (None, self.state.mode_id)
                or self.state.holdings_round not in (rnd - 1, rnd) or previous != self.state.holdings_round
                or board["stageId"] != s["match"]["stageId"]
                or board.get("deployField", "normal") not in ("normal", "bossLeft", "bossRight")
                or any(type(me.get(k)) is not int for k in ("funds", "deployCount", "deployCap"))
                or me["funds"] < 0 or not 0 <= me["deployCount"] <= me["deployCap"] or any(self.track.temp[5:])
                or self.state.pending_action or self.state.layout_step or self.state.layout_before):
            return None
        clean = ("board" not in plan and "board" not in self.state.dirty_areas
                 and me["deployCount"] == self.track.deployed_chess_count())
        # Leader fields use different geometry. Keep native field and bench
        # recognition there, sharing only the timing of detail-panel reads.
        return _Scan(image, self.track, self._inventory_verified, clean,
                     detail_only=board.get("deployField", "normal") != "normal")

    def refresh_holdings(self, s, board, *, shop_view=None, read_plan=None, force=False):
        key = _key(self, s)
        verified = self._inventory_verified
        if (force or verified is None or verified.key[:-1] != key[:-1]
                or verified.key[-1] not in (key[-1], key[-1] - 1)):
            verified = self._inventory_verified = _Verified(key)
        batch = self._inventory_rewards
        if batch is not None and batch.key != key:
            batch = self._inventory_rewards = None
        plan = read_plan if read_plan is not None else self.holdings_plan(s, force=force)
        scope = self._inventory_scan(s, board, plan[0], plan[1], force, shop_view)
        stats = scope.stats if scope else {}
        allow_recheck=(getattr(self,"tasker",None) is not None
                       and str(self.state.mode_id).startswith("mode_single_")
                       and board.get("deployField","normal")=="normal"
                       and callable(getattr(self,"remaining_seconds",None)))
        if scope is not None or allow_recheck:
            from harness.screen import equipment_read, holdings
            _install(holdings, equipment_read)
        if allow_recheck:
            from harness.screen.board_read import inspect_board_positions
            def check(field):
                left=self.remaining_seconds()
                if (getattr(self,"_ladder_rechecked",None)==key or (left is not None and left<12)
                        or field.get("stageId")!=board["stageId"] or field.get("round")!=key[-1]
                        or field.get("funds")!=s["self"].get("funds")):
                    return
                def inspect(tiles,hud):
                    self._ladder_rechecked=key
                    stats["recheckTile"]=list(tiles[0])
                    return inspect_board_positions(self.tasker,self.reader,board,tiles,hud)
                if _recheck_identity(field,inspect):
                    stats["recheckedIdentity"]=True
            self.reader._ladder_check_board=check
        if scope is not None:
            if getattr(self, "tasker", None) is not None:
                from harness.screen import board_read, hand
                _install_inspections(board_read, hand)
            self.reader._ladder_inventory = scope
        try:
            result = super().refresh_holdings(s, board, shop_view=shop_view, read_plan=plan, force=force)
        except BaseException:
            self._inventory_verified = None
            raise
        finally:
            if scope is not None:
                del self.reader._ladder_inventory
            if allow_recheck:
                del self.reader._ladder_check_board
        if self.facts.get("holdingsApplied"):
            if verified.key != key:
                verified = self._inventory_verified = _Verified(key)
            verified.update(self.track, result["reads"], result.get("rackSlots"))
            if batch and batch.areas.issubset(result["reads"]):
                stats["recruitments"] = len(batch.ids)
                self._inventory_rewards = None
        else:
            self._inventory_verified = None
        if stats:
            result["inventory"] = stats
        return result
