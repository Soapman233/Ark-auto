"""Isolated protocol checks. Pixel values and native recognition are synthetic."""
from copy import deepcopy
import os
from pathlib import Path
import sys
from time import perf_counter
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path.insert(0, str(APP / "tools"))
import desktop_pc_shop_phase as phase
from desktop_shop_level import Upgrade

MODE = "mode_multi_abyss"


class Image:
    shape = (720, 1280, 3)
    dtype = NS(name="uint8")
    button = True
    blocked = False
    selected = None

    def __getitem__(self, key):
        # Pre-screen a single calibrated green confirmation strip.
        x = key[1].start + 50
        return ImageStrip(400 if self.selected == x else 0)


class ImageStrip:
    def __init__(self, pixels):
        self.pixels = pixels

    def __ge__(self, value):
        return NS(sum=lambda: self.pixels)


class Frame:
    def __init__(self):
        self.image = Image()
        self.context = self
        self.hits = {"Shop.Expanded":True, "Scene.RackVisible":True}
        self.labels = [NS(text="冻结", score=.99)]
        self.mode = [NS(text="终极模拟", score=.98)]
        self.rois = {"Screen.Funds":[1192,534,30,26], "Shop.FreezeText":[1003,463,128,44],
                     "Shop.ConfirmLevelText":[0,630,443,71]}

    def roi(self, key):
        return self.rois[key]

    def rows(self, key):
        return {"Shop.FreezeText":self.labels, "Screen.Mode":self.mode}[key]

    def hit(self, key):
        return self.hits.get(key, False)

    def node(self, key, **kw):
        if key == "InScene.PurchaseConfirmation":
            return NS(hit=kw["roi"][0]+50 == self.image.selected)
        if key == "Shop.ConfirmLevelText":
            assert kw.get("roi", self.roi(key)) == [0,630,540,71]
        return NS(hit=self.hit(key))


def session():
    layouts = {"a":[dict(center=[x,628]) for x in (312,458,604,749,895,1041)],
               "b":[dict(center=[x,625]) for x in (455,601,747,893,1037)]}
    state = NS(mode_id=MODE, stage_id="act3autochess_m01", band_id="band_amiya", round=7, game=1,
               actions=3, shop_level=1, clock_round=7, pending_upgrade_round=None,
               shop_level_uncertain=False, reconnecting=False)
    reader = NS(mode_id_hint=MODE, slots={"shop":{"layouts":layouts}}, shop_level_hint=1)
    return NS(req=dict(device="pc", mode="joint"), guard=NS(pc=True, check=lambda:None),
              reader=reader, state=state, facts={})


def upgrade(*, posted, price=0):
    s = session()
    s.observed = dict(config=dict(modeId=MODE), match=dict(round=7,stageId=s.state.stage_id),
                      self=dict(funds=7, shop=dict(level=1,upgradePrice=price,rewardPhase=False,
                                                   slots=[dict(id="A",kind="chess",sold=False,price=2)])))
    s.model_state = deepcopy(s.observed)
    s.command = dict(name="level")
    s.row = dict(commandId="a"*32, command=s.command, state=deepcopy(s.observed), reserveSec=12)
    s._desktop_shop_submitted = {s.row["commandId"]}
    s.tasker = NS(screen_recognizers=NS(desktop_wait_owner=s))
    s.clock, s.stop_event = object(), None
    deadline = perf_counter()+45
    s.prep_deadline = lambda: deadline
    ticket = s._level_ticket = Upgrade(s)
    ticket.phase = 4 if posted else 1
    if posted:
        s.state.shop_level_uncertain = True
        s.state.pending_upgrade_round = 7
        s.state.actions += 1
        s.reader.shop_level_hint = None
    else:
        s._level_order = ticket
    return s


class PcShopPhaseTests(unittest.TestCase):
    def setUp(self):
        modules = {
            "harness.core.modes":NS(MODE_BY_LABEL={"终极模拟":MODE}),
            "harness.screen":NS(shop=NS(Frame=lambda context,image: context)),
            "harness.screen.read":NS(upgrade_index=lambda tier:2),
        }
        for p in (patch.dict(sys.modules, modules),
                  patch.object(phase, "_button", side_effect=lambda a:a.button),
                  patch.object(phase, "_blocked", side_effect=lambda a:a.blocked),
                  patch("desktop_spectator.require_own")):
            p.start()
            self.addCleanup(p.stop)

    def test_one_unknown_pc_phase_with_strict_same_frame_checks(self):
        s, f = session(), Frame()
        self.assertTrue(phase.confirmed(s, f))
        f.rois["Shop.ConfirmLevelText"] = [0,630,540,71]
        self.assertTrue(phase.confirmed(s, f))
        for key in ("Shop.FreezeDisabledColor", "Shop.FreezeEnabledColor", "Shop.Expanded",
                    "Scene.RackVisible", "Shop.ConfirmLevelText", "Multi.Spectating",
                    "Battle.CancelReadyText", "Screen.ReturnToDecision", "Scene.Obstruction",
                    "Screen.EnemyPanel", "Shop.DismissibleDetails", "Equip.DragHint"):
            with self.subTest(key=key):
                f = Frame()
                f.hits[key] = not f.hit(key)
                self.assertFalse(phase.confirmed(s, f))
        with patch("desktop_spectator.require_own", side_effect=RuntimeError):
            self.assertFalse(phase.confirmed(s, Frame()))

    def test_identity_rewards_and_layout(self):
        for change in (lambda s:s.req.update(device="adb"), lambda s:s.req.update(mode="solo"),
                       lambda s:s.req.update(modeId="mode_multi_funny"),
                       lambda s:setattr(s.guard, "pc", False), lambda s:setattr(s.reader, "mode_id_hint", None),
                       lambda s:setattr(s.state, "mode_id", "mode_multi_funny"),
                       lambda s:setattr(s.reader, "reward_kind_hint", "chess"),
                       lambda s:setattr(s.state, "pending_equipment_reward", {}),
                       lambda s:setattr(s.state, "pending_mimic_recruit", {}),
                       lambda s:setattr(s.state, "reconnecting", True),
                       lambda s:setattr(s.state, "pending_upgrade_round", 7),
                       lambda s:setattr(s.state, "shop_level_uncertain", True),
                       lambda s:s.reader.slots["shop"]["layouts"]["b"].pop()):
            s = session()
            change(s)
            self.assertFalse(phase.confirmed(s, Frame()))
        for name in ("rewardPending", "rewardVisible", "rewardOffer", "rewardKind", "levelPreview", "equipmentReward"):
            s = session()
            s.facts[name] = True
            self.assertFalse(phase.confirmed(s, Frame()))

    def test_wrong_caption_weak_mode_or_any_selected_slot(self):
        for change in (lambda f:f.labels.clear(), lambda f:f.labels.append(f.labels[0]),
                       lambda f:setattr(f.labels[0], "score", .949),
                       lambda f:setattr(f.labels[0], "text", "解冻"),
                       lambda f:setattr(f.mode[0], "score", .947903),
                       lambda f:setattr(f.mode[0], "text", "标准模拟"),
                       lambda f:setattr(f.image, "shape", (720,1280,4)),
                       lambda f:setattr(f.image, "button", False),
                       lambda f:setattr(f.image, "blocked", True),
                       lambda f:f.rois.pop("Shop.FreezeText"),
                       lambda f:f.hits.update({"Scene.Obstruction":None})):
            f = Frame()
            change(f)
            self.assertFalse(phase.confirmed(session(), f))
        for x in (312, 601, 1041):
            f = Frame()
            f.image.selected = x
            self.assertFalse(phase.confirmed(session(), f))

    def test_only_matching_posted_upgrade_read(self):
        self.assertTrue(phase.confirmed(upgrade(posted=True, price=3), Frame()))
        for change in (lambda s:setattr(s, "_level_ticket", None),
                       lambda s:setattr(s._level_ticket, "phase", 3),
                       lambda s:setattr(s.state, "pending_upgrade_round", 8),
                       lambda s:setattr(s.reader, "shop_level_hint", 2),
                       lambda s:setattr(s.state, "shop_level_uncertain", False),
                       lambda s:setattr(s.state, "shop_level", 2),
                       lambda s:s.row.update(commandId="b"*32),
                       lambda s:setattr(s, "_desktop_ready_epoch", 3),
                       lambda s:setattr(s._level_ticket, "invalidated", True)):
            s = upgrade(posted=True)
            change(s)
            self.assertFalse(phase.confirmed(s, Frame()))

    def test_free_first_upgrade_observation_has_its_own_binding(self):
        self.assertTrue(phase.confirmed(upgrade(posted=False), Frame()))
        self.assertFalse(phase.confirmed(upgrade(posted=False, price=1), Frame()))
        for change in (lambda s:setattr(s, "_level_order", None),
                       lambda s:setattr(s._level_ticket, "phase", 2),
                       lambda s:setattr(s._level_ticket, "_shop_owner", session()),
                       lambda s:setattr(s.state, "shop_level", 2),
                       lambda s:setattr(s.state, "pending_upgrade_round", 7),
                       lambda s:setattr(s.state, "shop_level_uncertain", True),
                       lambda s:setattr(s.state, "actions", 4),
                       lambda s:setattr(s._level_ticket, "deadline", 0)):
            s = upgrade(posted=False)
            change(s)
            self.assertFalse(phase.confirmed(s, Frame()))


def obstruction_fixture():
    """Model the sub-result shapes only. These are not real PC resources."""
    g = phase.gate
    a, b = g.PREFIX[:2]
    tail = dict(recognition=dict(type="And", param=dict(all_of=[g.E, g.C])))
    cfg = {name: dict(recognition=dict(type="OCR")) for name in (a, b, g.E, g.C)}
    cfg[g.O] = dict(recognition=dict(type="Or", param=dict(any_of=[a, b, tail])))

    def leaf(name, index, hit=False):
        best = {} if hit else None
        found = [best] if hit else []
        return NS(name=name, reco_id=index, algorithm="OCR", hit=hit, box=[1, 2, 3, 4] if hit else None,
                  raw_detail=dict(all=found, filtered=found, best=best), filtered_results=found, best_result=best)

    def branch(name, kind, index, *children):
        raw = [dict(name=e.name, reco_id=e.reco_id, algorithm=e.algorithm, box=e.box) for e in children]
        return NS(name=name, reco_id=index, algorithm=kind, hit=False, box=None, raw_detail=raw,
                  best_result=NS(sub_results=list(children)))

    pair = branch("And", "And", 5, leaf(g.E, 3, True), leaf(g.C, 4))
    result = branch(g.O, "Or", 6, leaf(a, 1), leaf(b, 2), pair)
    return cfg, result


class PcShopReuseTests(unittest.TestCase):
    def setUp(self):
        self.g = phase.gate
        self.cfg, self.result = obstruction_fixture()
        self.frame = f = Frame()
        self.job = NS(job_id=1)
        self.resource = NS(hash="abc")
        f.context = NS(get_task_job=lambda: self.job, tasker=NS(resource=self.resource))
        f.results = {}
        image = f.image
        f._ladder_vision = NS(nested={}, matches=lambda x: x is f and x.image is image)
        self.calls = []
        self.enemy, self.details = False, True
        self.on_enemy = lambda: None

        def node(k):
            self.calls.append(k)
            if k == self.g.O:
                f.results[k] = self.result
                return self.result
            if k == "Screen.EnemyPanel":
                self.on_enemy()
                return NS(hit=self.enemy)
            self.assertEqual(k, self.g.D)
            return NS(hit=self.details)

        f.node = node
        for p in (patch.dict(sys.modules, {"harness.screen.native":NS(Frame=Frame)}),
                  patch.object(self.g, "active", side_effect=lambda ctx, pc: self.cfg if pc else None)):
            p.start()
            self.addCleanup(p.stop)

    def test_fresh_complete_misses_do_not_populate_detail_cache(self):
        self.assertTrue(phase._clear(self.frame))
        self.assertEqual(self.calls, [self.g.O, "Screen.EnemyPanel"])
        self.assertEqual(self.frame.results, {self.g.O:self.result})
        self.assertEqual(self.frame._ladder_vision.nested, {})
        # The next invocation may not reuse the previous observation.
        self.assertFalse(phase._clear(self.frame))
        self.assertEqual(self.calls[-1], self.g.D)

    def test_preexisting_results_and_unverified_resources_require_direct_detail(self):
        f = self.frame
        for cache in (f.results, f._ladder_vision.nested):
            for k in (self.g.O, self.g.D):
                f.results.clear()
                f._ladder_vision.nested.clear()
                cache[k] = object()
                self.assertFalse(phase._clear(f))
                self.assertEqual(self.calls[-1], self.g.D)
        f.results.clear()
        f._ladder_vision.nested.clear()
        self.cfg = None
        self.assertFalse(phase._clear(f))
        self.assertEqual(self.calls[-1], self.g.D)
        self.details = False
        f.results.clear()
        self.assertTrue(phase._clear(f))
        self.assertEqual(self.calls[-1], self.g.D)

    def test_positive_vetoes_still_short_circuit(self):
        self.result.hit = True
        self.assertFalse(phase._clear(self.frame))
        self.assertEqual(self.calls, [self.g.O])
        self.result.hit = False
        self.frame.results.clear()
        self.enemy = True
        self.assertFalse(phase._clear(self.frame))
        self.assertEqual(self.calls[-1], "Screen.EnemyPanel")

    def test_incomplete_or_contradictory_evidence_requires_original_check(self):
        for change in (lambda r, a, pair, c:r.raw_detail.pop(),
                       lambda r, a, pair, c:setattr(a, "reco_id", 33),
                       lambda r, a, pair, c:setattr(a, "hit", True),
                       lambda r, a, pair, c:setattr(pair, "best_result", None),
                       lambda r, a, pair, c:pair.best_result.sub_results.pop(),
                       lambda r, a, pair, c:c.raw_detail.update(all=[dict(text="确认升级", score=.9)]),
                       lambda r, a, pair, c:c.raw_detail.pop("filtered")):
            with self.subTest(change=change):
                self.frame.results.clear()
                self.cfg, self.result = obstruction_fixture()
                a, _, pair = self.g.children(self.result)
                change(self.result, a, pair, self.g.children(pair)[1])
                self.assertFalse(phase._clear(self.frame))
                self.assertEqual(self.calls[-1], self.g.D)

    def test_changed_job_resource_frame_or_context_rejects_even_if_detail_would_miss(self):
        f = self.frame
        self.details = False
        for obj, name, changed in ((self.job, "job_id", 2), (self.resource, "hash", "def"),
                                   (f, "image", Image()), (f, "context", object()),
                                   (f, "_ladder_vision", object()), (self, "cfg", None)):
            with self.subTest(name=name):
                f.results.clear()
                old = getattr(obj, name)
                self.on_enemy = lambda: setattr(obj, name, changed)
                self.assertFalse(phase._clear(f))
                self.assertEqual(self.calls[-1], "Screen.EnemyPanel")
                setattr(obj, name, old)

    def wide(self, step=1):
        f = self.frame
        f.rois[self.g.C] = [0, 630, 540, 71]
        f.results.clear()
        self.calls.clear()
        self.cfg, self.result = obstruction_fixture()
        f.results[self.g.C] = deepcopy(self.g.children(self.g.children(self.result)[-1])[-1])
        with patch.dict(sys.modules, {"harness.screen.read":NS(upgrade_index=lambda tier:2)}):
            s = upgrade(posted=False)
        for view in (s.observed, s.model_state, s.row["state"]):
            view["self"]["shop"]["rewardPhase"] = None
        s._pc_level_view = (s.observed, s.reader, s.state.actions, 0, (7, 1, 7),
                            deepcopy(s.observed["self"]["shop"]), False)
        s._level_order.blue = True
        s._level_order.phase = step
        if step == 0:
            s._level_ticket = None
        return s

    def test_wide_quote_and_first_observation_require_an_actual_free_order(self):
        with patch.object(phase, "_wide_profile", side_effect=lambda ctx:self.cfg):
            for step in (0, 1):
                s = self.wide(step)
                self.assertTrue(phase._clear(self.frame, s))
                self.assertNotIn(self.g.D, self.calls)
            for change in (lambda s:setattr(s, "_level_order", None),
                           lambda s:setattr(s, "_level_ticket", None),
                           lambda s:setattr(s._level_order, "blue", False),
                           lambda s:setattr(s._level_order, "price", 1),
                           lambda s:setattr(s._level_order, "phase", 3),
                           lambda s:setattr(s._level_order, "index", 0),
                           lambda s:self.frame.results.pop(self.g.C),
                           lambda s:self.frame.results[self.g.C].raw_detail.pop("filtered")):
                s = self.wide()
                change(s)
                self.assertFalse(phase._clear(self.frame, s))
                self.assertEqual(self.calls[-1], self.g.D)

    def test_wide_unpinned_resources_fall_back_and_drift_rejects(self):
        s = self.wide()
        with patch.object(phase, "_wide_profile", return_value=None):
            self.assertFalse(phase._clear(self.frame, s))
            self.assertEqual(self.calls[-1], self.g.D)
        s = self.wide()
        self.details = False
        with patch.object(phase, "_wide_profile", side_effect=[self.cfg, None]):
            self.assertFalse(phase._clear(self.frame, s))
            self.assertNotIn(self.g.D, self.calls)

    def test_wide_change_or_disagreeing_negative_ocr_blocks(self):
        self.details = False
        with patch.object(phase, "_wide_profile", side_effect=lambda ctx:self.cfg):
            for change in (lambda:setattr(s, "_level_order", None),
                           lambda:setattr(s._level_order, "phase", 2),
                           lambda:setattr(self.frame, "rois", {self.g.C:[0,630,443,71]}),
                           lambda:self.frame.results.update({self.g.C:deepcopy(self.frame.results[self.g.C])}),
                           lambda:self.frame.results[self.g.C].raw_detail.update(all=[dict(text="其它", score=.8)])):
                s = self.wide()
                self.on_enemy = change
                self.assertFalse(phase._clear(self.frame, s))
                self.assertNotIn(self.g.D, self.calls)


if __name__ == "__main__":
    unittest.main()
