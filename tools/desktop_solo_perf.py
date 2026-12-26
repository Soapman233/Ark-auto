"""Restricted recognition shortcuts for the one-session desktop worker.

Solo ADB may skip result OCR on a confirmed ordinary combat HUD. Joint
can skip one redundant check while a native waiting indicator persists. A refresh
only nominates a bond-grid layout for one subsequent shop frame. All modes
still read the current HUD, shop, names and layers with the native reader.
"""
from copy import copy
from functools import wraps
import json
from pathlib import Path
from time import monotonic


EXIT = "Desktop.SoloExit"
PROBE = "Desktop.ResultProbe"
TEAM_PROBE = "Desktop.TeamIdleProbe"
WAVE_PROBE = "Desktop.WaveIdleProbe"
RING = "Screen.BondRing"


def _battle_plan(battle, scene):
    import ladder_idle as idle

    # Only touch the exact pipeline we know, never mask new recovery branches.
    routes = ["Battle.RestAfterBattle", "Battle.BountyAfterBattle",
              "Battle.MatchEnded", "Battle.Disconnected"]
    native = scene.get("Scene.BattleExit", {})
    if (not {"next", "timeout", "rate_limit", "on_error"}.issubset(battle.get(idle.WAVE, {}))
            or not idle.overrides(battle, False)
            or native != dict(recognition="Or", any_of=routes, pre_delay=0, post_delay=0)
            or any(name in doc for name in (EXIT, PROBE) for doc in (battle, scene))):
        return {}
    wave = battle[idle.WAVE]["next"]
    # Do not slow the 650 ms stop, disconnect or next-round checks. Only
    # the two outcome panels are expensive and mutually exclusive with combat.
    gated = dict(recognition="And", all_of=[
        PROBE, dict(recognition="Or", any_of=routes[1:3])])
    return {
        idle.WAVE: {"next": [EXIT if name == "Scene.BattleExit" else name
                             for name in wave if name != "Battle.JointDefense"]},
        PROBE: dict(recognition="Custom", custom_recognition="ArkNavigation",
                    custom_recognition_param=PROBE, pre_delay=0, post_delay=0),
        EXIT: {**native, "any_of": [routes[0], gated, routes[-1]]},
    }


def _joint_plan(battle, scene):
    """Throttle one costly OCR branch per idle phase. Keep every native route."""
    wave, team = "Battle.Wave", "Battle.WaitingForTeam"
    if not _battle_plan(battle, scene):
        return {}
    wave_routes = battle[wave]["next"]
    team_routes = [*wave_routes[:3], wave, *wave_routes[3:]]
    if (battle.get(team, {}).get("next") != team_routes
            or battle[team].get("all_of") != ["Battle.MultiReadyWaiting"]
            or battle.get("Battle.MultiReadyWaiting", {}).get("all_of") != ["Rest.Text", "Battle.CancelReadyText"]
            or any(battle[node].get("rate_limit") != 650 for node in (wave, team))):
        return {}
    plan = {}
    native = scene["Scene.BattleExit"]
    # Waiting with Cancel Ready visible: the full Rest.Active reader is redundant.
    # During combat: only the end-of-match OCR waits. Reward/selection, disconnect,
    # joint defense, spectating, stop and all panel handlers run every 650 ms.
    for node, gate, branch in ((team, TEAM_PROBE, "Battle.RestAfterBattle"),
                               (wave, WAVE_PROBE, "Battle.MatchEnded")):
        exit_name = gate + "Exit"
        if any(key in doc for key in (gate, exit_name) for doc in (scene, battle)):
            return {}
        plan[node] = dict(next=[exit_name if route == "Scene.BattleExit" else route
                                for route in battle[node]["next"]])
        plan[gate] = dict(recognition="Custom", custom_recognition="ArkNavigation",
                          custom_recognition_param=gate, pre_delay=0, post_delay=0)
        guarded = dict(recognition="And", all_of=[gate, branch])
        plan[exit_name] = {**native, "any_of": [guarded if key == branch else key
                                              for key in native["any_of"]]}
    return plan


def _joint_probe(rec, frame, gate, now):
    # First sample in each state is native. Never skip two samples in a row or
    # defer a slow capture. No detector result is recycled across screenshots.
    previous, stamp = getattr(rec, "_desktop_joint_poll", (None, 0))
    if gate == previous and 0 <= now - stamp < 1.0:
        idle = (frame.hit("Battle.MultiReadyWaiting") if gate == TEAM_PROBE else
                frame.hit("Battle.BadgeTop") and frame.hit("Battle.BadgeBottom"))
        if idle:
            rec._desktop_joint_poll = (None, 0)
            return False
    rec._desktop_joint_poll = (gate, now)
    return True


def _install_wait(flow, plan):
    import ladder_idle as idle

    run, analyze = flow.run_task, flow.NavigationRecognition.analyze
    if not plan or getattr(run, "_desktop_solo_wait", False) is True:
        return False

    @wraps(run)
    def wait(tasker, entry, override=None):
        opts = override or {}
        if entry == idle.WAIT and not opts.keys() - {idle.WAIT}:
            override = {**opts, **plan}
        return run(tasker, entry, override)

    @wraps(analyze)
    def recognize(rec, context, argv):
        kind = json.loads(argv.custom_recognition_param) if rec.action == "wait-battle" else None
        if kind in (PROBE, TEAM_PROBE, WAVE_PROBE) and kind in plan:
            # Unknown geometry, timing and HUD loss all force a full check.
            hit = (0, 0, 1, 1)
            if rec.boss_timing is not None or argv.image.shape != (720, 1280, 3):
                return hit
            frame = flow.Frame(context, argv.image)
            if kind != PROBE:
                return hit if _joint_probe(rec, frame, kind, monotonic()) else None
            return hit if idle._probe(rec, frame, monotonic()) else None
        return analyze(rec, context, argv)

    wait._desktop_solo_wait = True
    flow.run_task = wait
    flow.NavigationRecognition.analyze = recognize
    return True


def install(req, kit):
    """Call once after selecting ArkHarness settings for a single game."""
    joint = req.get("mode") == "joint" and req.get("device") in ("adb", "pc")
    if not joint and (req.get("device") != "adb" or req.get("mode") != "solo"):
        return False
    folder = Path(kit) / "resource/pipeline"
    battle, scene = (json.loads((folder / name).read_text(encoding="utf-8-sig"))
                     for name in ("BATTLE.json", "SCENE.json"))
    from harness.screen import flow
    return _install_wait(flow, (_joint_plan if joint else _battle_plan)(battle, scene))


def _ids(bonds):
    if not bonds or not all(isinstance(b, dict) and isinstance(b.get("bondId"), str) for b in bonds):
        return ()
    ids = tuple(b["bondId"] for b in bonds)
    return ids if all(ids) and len(set(ids)) == len(ids) else ()


def _refresh_ticket(live, receipt):
    """The native 'after' is a price estimate, never proof of a refresh."""
    if (live.req.get("device") not in ("adb", "pc") or live.req.get("mode") not in ("solo", "joint")
            or (live.req["mode"] == "joint") != live.a.multi or not live.observed
            or receipt.get("action") != "refresh" or receipt.get("clicked") is not True):
        return None
    game = live.state
    base = live.observed
    own, match = base["self"], base["match"]
    shop = own["shop"]
    rnd = game.round
    before, after = receipt.get("before") or {}, receipt.get("after") or {}
    ids = _ids(own.get("bonds"))
    if (len(ids) < 2 or type(rnd) is not int or type(live.gd.boss_round) is not int
            or not 0 < rnd < live.gd.boss_round
            or rnd == live.gd.hidden_round or not game.mode_id or not game.stage_id
            or base["config"].get("modeId") != game.mode_id or match.get("stageId") != game.stage_id
            or match.get("round") != rnd or own.get("canReady") is not True
            or not shop.get("slots") or shop.get("rewardPending") or shop.get("rewardOffer")
            or shop.get("levelPreview") or shop.get("rewardPhase") is not False
            or type(shop.get("level")) is not int or type(own.get("funds")) is not int
            or before != dict(round=rnd, level=shop["level"], funds=own["funds"])
            or after.get("round") != rnd or after.get("level") != shop["level"]
            or type(after.get("funds")) is not int or not 0 <= after["funds"] <= before["funds"]):
        return None
    # _receipt increments actions once on completion. A failed submission or
    # intervening action cannot consume this ticket.
    return (base, game.game, game.actions + 1, after["funds"], ids)


def _current(live, ticket):
    base, game_no, actions, _, _ = ticket
    game = live.state
    return (live.observed is base and game.game == game_no and game.actions == actions
            and game.round == base["match"]["round"] and game.mode_id == base["config"]["modeId"]
            and game.stage_id == base["match"]["stageId"] and live._shop_open and live._collapsed is None
            and game.shop_level == base["self"]["shop"]["level"]
            and live.track.deployed_chess_count() == base["self"]["deployCount"]
            and not (game.dirty_areas or game.shop_level_uncertain or game.reconnecting)
            and all(v is None for v in (game.pending_action, game.pending_equipment_reward,
                                        game.pending_mimic_recruit, game.layout_before, game.layout_step,
                                        game.end_round, game.pending_upgrade_round)))


def _grid(rows, layout, count):
    """Weak template hits may suggest crops, never an identity or layer value."""
    xs = sorted({box[0] for box, score in rows if score >= .65})
    pitch, box = layout.get("pitch"), layout.get("box")
    if (len(xs) != count or count < 2 or type(pitch) is not int or pitch <= 0
            or not isinstance(box, list) or len(box) != 3 or not all(type(n) is int and n > 0 for n in box)
            or any(abs(b - a - pitch) > 3 for a, b in zip(xs, xs[1:]))):
        return None
    return [[x, *box] for x in xs]


def _fresh(frame, ticket):
    from harness.screen.read import screen_integer
    return (frame.scene() == "preparation" and frame.hit("Rest.Text") and frame.hit("Shop.Expanded")
            and not any(frame.hit(k) for k in ("Shop.DismissibleDetails", "Shop.ConfirmLevelText", "Recovery.Notice"))
            and screen_integer(frame, "Round.Number", r"回合([0-9]+)") == ticket[0]["match"]["round"]
            and screen_integer(frame, "Screen.Funds") == ticket[3])


def _read_grid(original, frame, ids):
    result = frame.node(RING)
    if not result or not result.hit:
        return None
    boxes = _grid(((r.box, r.score) for r in result.all_results), frame.attach(RING), len(ids))
    if not boxes:
        return None
    # The regular reader re-runs every individual name and layer check on
    # this frame. It never receives the previous frame's bond data.
    view = copy(frame)
    view.bond_boxes = lambda **kw: boxes
    current = original(view, "preparation", leader=False)
    if (_ids(current) == ids and all(type(b.get("layers")) is int and not b.get("layerReadFailed")
                                     for b in current)):
        return current
    return None


class SoloPerf:
    """Place before FastView. Only the refresh shortcut is shared with joint."""

    _grid_ticket = None
    _grid_reads = 0
    _grid_hits = 0

    def _refresh(self, action, st):
        self._grid_ticket = None
        receipt = super()._refresh(action, st)
        self._grid_ticket = _refresh_ticket(self, receipt)
        return receipt

    def read_observation(self, *, screen_tasks=None, entry="ReadScreen"):
        ticket, self._grid_ticket = self._grid_ticket, None
        read = super().read_observation
        if not ticket or entry != "Screen.ReadPreparation" or not _current(self, ticket):
            return read(screen_tasks=screen_tasks, entry=entry)
        self.guard.check()
        reader = self.reader
        original = reader.read_bonds
        local = "read_bonds" in vars(reader)
        used = False
        self._grid_reads += 1

        def bonds(frame, scene, *, leader=False):
            nonlocal used
            if not used and not leader and scene == "preparation" and _current(self, ticket):
                used = True
                if _fresh(frame, ticket):
                    current = _read_grid(original, frame, ticket[-1])
                    if current is not None:
                        self._grid_hits += 1
                        return current
            return original(frame, scene, leader=leader)

        reader.read_bonds = bonds
        try:
            state = read(screen_tasks=screen_tasks, entry=entry)
        finally:
            if local:
                reader.read_bonds = original
            else:
                del reader.read_bonds
        self.guard.check()
        return state

    def log(self, row):
        if row.get("decision") == "starting battle":
            row["refreshGrid"] = {"attempts": self._grid_reads, "hits": self._grid_hits}
            self._grid_reads = self._grid_hits = 0
        return super().log(row)
