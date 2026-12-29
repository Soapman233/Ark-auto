"""Synthetic prep HUD trees. --replay also exercises the packaged Python Frame and phase reader."""
from itertools import count
import os
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
KIT = APP / ".runtime/ark-full/ArkHarness"
REPLAY = "--replay" in sys.argv
sys.path.insert(0, str(APP / "tools"))
import desktop_phase_watch as watch
import desktop_text
import ladder_vision as vision

SCENE, HUD = "Screen.Scene", "Screen.PrepHud"
REST, READY = "Rest.Text", "Prep.ReadyText"
HOT = "recognition/Or/c15a71ee-120d-43b4-a275-10aa49cb70a7"
IDS = count(1)


def leaf(name, hit=True, *, score=.99, text=None):
    box = [1, 2, 3, 4]
    value = text if text is not None else {REST: "休息一下", READY: "准备就绪"}.get(name, "其他")
    row = dict(text=value, score=score, box=box)
    rows = [row] if hit else []
    return NS(name=name, algorithm="OCR", hit=hit, reco_id=next(IDS),
              box=tuple(box) if hit else None, best_result=NS(**row) if hit else None,
              all_results=[NS(**r) for r in rows], filtered_results=[NS(**r) for r in rows],
              raw_detail={"all": rows, "filtered": rows, "best": row if hit else None})


def group(name, kind, hit, *kids):
    raw = [dict(name=k.name, algorithm=k.algorithm, reco_id=k.reco_id,
                box=list(k.box) if k.box else None) for k in kids]
    return NS(name=name, algorithm=kind, hit=hit, reco_id=next(IDS),
              box=(1, 2, 3, 4) if hit else None,
              best_result=NS(sub_results=list(kids)), raw_detail=raw)


def hud(*, funds=False, ready=None, rest=None):
    if funds:
        expanded = group("Shop.Expanded", "Or", True, leaf("Shop.RefreshText", text="刷新"))
        notice = group("Screen.ShopFundsNotice", "And", True, leaf("OCR", text="资金不足"), expanded)
        choice = group("Or", "Or", True, leaf(READY, False), notice)
    else:
        choice = group("Or", "Or", True, ready or leaf(READY))
    return group(HUD, "And", True, rest or leaf(REST), choice)


def scene(winner, earlier=None):
    panel = group("Command.Panel", "And", False, leaf("Command.View"), leaf("Command.Title", False))
    command = group("Screen.CommandDetails", "And", False, earlier or hud(), panel)
    prefix = [group(k, a, False) for k, a in (
        ("Screen.BondPanel", "TemplateMatch"), ("Screen.EnemyPanel", "Or"), ("Screen.Drag", "Or"),
        ("Bounty.Screen", "And"), ("Supply.Screen", "And"), ("Tactic.Screen", "And"))]
    return group(SCENE, "Or", True, *prefix, command, winner)


def labels(tree):
    return {x.name: x for x in vision._prep_labels(tree)}


class DataFrame:
    def __init__(self, results):
        self.image = np.zeros((4, 4, 3), dtype=np.uint8)
        self.context = object()
        self.results = {}
        self.responses = results
        self.calls = []

    def node(self, name, **overrides):
        if not overrides and name in self.results:
            return self.results[name]
        self.calls.append(name)
        result = self.responses.get(name, leaf(name, False))
        if not overrides:
            self.results[name] = result
        return result


class PrepCacheTests(unittest.TestCase):
    def setUp(self):
        self.hook = vision._Hook(NS(Frame=DataFrame), NS(card_identity=None))

    def test_direct_cold_and_reduced_or_select_final_hud_objects(self):
        for root in (HUD, SCENE, HOT):
            with self.subTest(root=root):
                winner = hud()
                tree = winner if root == HUD else scene(winner) if root == SCENE else group(root, "Or", True, winner)
                rest, choice = winner.best_result.sub_results
                ready = choice.best_result.sub_results[0]
                selected = labels(tree)
                self.assertEqual(set(selected), {REST, READY})
                self.assertIs(selected[REST], rest)
                self.assertIs(selected[READY], ready)
                f = DataFrame({SCENE: tree, HUD: winner})
                self.hook.node(f, HUD if root == HUD else SCENE)
                self.assertIs(self.hook.node(f, READY), ready)
                self.assertIs(self.hook.node(f, REST), rest)

    def test_conflicting_names_suppress_only_the_affected_field(self):
        for earlier, winner, remaining in (
                (hud(), hud(funds=True), REST),
                (hud(funds=True), hud(), REST),
                (hud(ready=leaf(READY, score=.97)), hud(), REST),
                (hud(rest=leaf(REST, score=.97)), hud(), READY)):
            with self.subTest(earlier=earlier.reco_id):
                self.assertEqual(set(labels(scene(winner, earlier))), {remaining})
        self.assertEqual(set(labels(hud(funds=True))), {REST})

    def test_tree_must_match_the_requested_node(self):
        for requested, result in ((HUD, scene(hud())), (SCENE, hud())):
            with self.subTest(requested=requested):
                f = DataFrame({requested: result})
                self.hook.node(f, requested)
                self.assertFalse(self.hook.node(f, READY).hit)
                self.assertFalse(self.hook.node(f, REST).hit)

    def test_no_winning_hud_or_untrusted_root(self):
        bad = [None, group("unknown", "Or", True, hud()), group("recognition/Or/", "Or", True, hud()),
               group(SCENE, "And", True, hud()), group(SCENE, "Or", False, hud()),
               group(SCENE, "Or", True, hud(), hud()), group(SCENE, "Or", True),
               group(SCENE, "Or", True, group("Screen.CommandDetails", "And", True, hud())),
               group(HUD, "And", True, leaf(REST)), group(HUD, "And", True, leaf(REST), leaf(READY))]
        for n, tree in enumerate(bad):
            with self.subTest(case=n):
                self.assertFalse(labels(tree))

    def test_unknown_malformed_or_unconfirmed_ready_is_not_reused(self):
        for fault in ("missing", "unknown", "algorithm", "raw", "text", "filtered", "best"):
            with self.subTest(fault=fault):
                r = leaf(READY)
                if fault == "missing":
                    del r.raw_detail
                elif fault == "unknown":
                    r.hit = None
                elif fault == "algorithm":
                    r.algorithm = "TemplateMatch"
                elif fault == "raw":
                    r.raw_detail = None
                elif fault == "text":
                    r = leaf(READY, text="取消准备")
                elif fault == "filtered":
                    r.raw_detail["filtered"] = []
                else:
                    r.raw_detail["best"] = None
                self.assertNotIn(READY, labels(hud(ready=r)))

    def test_unknown_sibling_or_bad_score_cannot_confirm_ready(self):
        for value in (None, False, .29, float("nan"), 1.01):
            with self.subTest(score=value):
                self.assertNotIn(READY, labels(hud(ready=leaf(READY, score=value))))
        earlier = leaf(READY)
        earlier.hit = None
        self.assertNotIn(READY, labels(scene(hud(), hud(ready=earlier))))
        winner = hud()
        unknown = group("Screen.CommandDetails", "And", None, hud())
        self.assertFalse(labels(group(SCENE, "Or", True, unknown, winner)))

    def test_cross_tree_disagreement_requires_direct_read_without_evicting_other_labels(self):
        for first, second in ((hud(), scene(hud(ready=leaf(READY, score=.95)), hud(ready=leaf(READY, score=.95)))),
                              (hud(funds=True), scene(hud()))):
            with self.subTest(first=first.reco_id):
                f = DataFrame({HUD: first, SCENE: second})
                self.hook.node(f, HUD)
                self.hook.node(f, SCENE)
                self.assertFalse(self.hook.node(f, READY).hit)
                self.assertTrue(self.hook.node(f, REST).hit)
                self.assertEqual(f.calls, [HUD, SCENE, READY])

    def test_new_tree_revokes_prior_nested_ready(self):
        for tree in (None, scene(hud(funds=True)), scene(hud(), hud(ready=leaf(READY, score=.98)))):
            with self.subTest(sceneId=getattr(tree, "reco_id", None)):
                f = DataFrame({HUD: hud(), SCENE: tree})
                self.hook.node(f, HUD)
                self.assertTrue(self.hook.node(f, READY).hit)
                self.hook.node(f, SCENE)
                self.assertFalse(self.hook.node(f, READY).hit)
                self.assertEqual(f.calls, [HUD, SCENE, READY])

    def test_direct_result_wins_and_roi_and_changed_pixels_still_recheck(self):
        f = DataFrame({SCENE: scene(hud())})
        direct = self.hook.node(f, READY)
        self.hook.node(f, SCENE)
        self.assertIs(self.hook.node(f, READY), direct)
        self.assertFalse(direct.hit)
        self.hook.node(f, REST, roi=[0, 0, 1, 1])
        self.assertTrue(self.hook.node(f, REST).hit)
        f.image[-1, -1, -1] = 1
        self.assertFalse(self.hook.node(f, REST).hit)
        self.assertEqual(f.calls, [READY, SCENE, REST, REST])

    @unittest.skipUnless(REPLAY, "optional packaged Python replay")
    def test_phase_watch_with_and_without_cache(self):
        self.assertEqual(Path(sys.executable).resolve(), (KIT / "runtime/python.exe").resolve())
        for module in (vision, watch):
            self.assertEqual(Path(module.__file__).resolve().parent, (APP / "tools").resolve())
        sys.path.insert(0, str(KIT))
        self.addCleanup(sys.path.remove, str(KIT))
        from harness.screen import native, state
        self.assertEqual(Path(native.__file__).resolve().parent, (KIT / "harness/screen").resolve())
        self.assertEqual(Path(state.__file__).resolve().parent, (KIT / "harness/screen").resolve())

        def replay(case, enabled):
            class LocalFrame(native.Frame):
                pass

            class Context:
                def get_node_data(self, name):
                    if name == "Screen.Funds":
                        return {"recognition": {"param": {"roi": [1, 2, 3, 4]}}}
                    return {}

                def run_recognition(self, name, image, *args):
                    calls.append(name)
                    if name == SCENE:
                        winner = hud(funds=case != "ready")
                        tree = scene(winner, hud(funds=case == "funds"))
                        tree.best_result = native.OrRecognitionResult(tree.best_result.sub_results)
                        return tree
                    text = {"Screen.Mode": "标准模拟", "Round.Number": "回合10", "Screen.PrepSeconds": "45"}
                    if name in text:
                        row = native.OCRResult(box=(1, 2, 3, 4), score=.99, text=text[name])
                        return NS(hit=True, algorithm="OCR", filtered_results=[row], best_result=row)
                    return leaf(name, name == REST or (name == READY and case == "ready"))

            calls = []
            if enabled:
                hook = vision._Hook(NS(Frame=LocalFrame), NS(card_identity=None)).attach()
                self.addCleanup(hook.uninstall)
            f = LocalFrame(Context(), np.zeros((720, 1280, 3), dtype=np.uint8))
            if case == "ready":
                self.assertEqual(watch._read(f, 10), dict(screen="preparation", round=10, canReady=True, prepSeconds=45))
            else:
                with self.assertRaisesRegex(RuntimeError, watch.UNKNOWN):
                    watch._read(f, 10)
            return calls.count(READY)

        for case in ("ready", "funds", "conflict"):
            with self.subTest(case=case):
                self.assertEqual(replay(case, False), 1)
                self.assertEqual(replay(case, True), 0 if case == "ready" else 1)


class ProbeWarmupTests(unittest.TestCase):
    keys = ("ORT_LOAD_CONFIG_FROM_MODEL", "ORT_INTRA_OP_NUM_THREADS", "ORT_INTER_OP_NUM_THREADS")

    def setUp(self):
        self.enterContext(patch.dict(os.environ))
        for key in self.keys:
            os.environ.pop(key, None)
        self.enterContext(patch.dict(sys.modules, {"maa.pipeline": NS(JOCR=NS, JNeuralNetworkClassify=NS)}))
        self.events = []
        self.failure = None
        self.tasker = NS(post_recognition=self.post)

    def record(self, name):
        self.events.append((name, tuple(os.environ.get(k) for k in self.keys)))
        if name == self.failure:
            raise RuntimeError(name)

    def post(self, kind, params, image):
        self.record("post")
        self.posted = kind, params, image

        def wait():
            self.record("wait")
            return job

        def get():
            self.record("get")
            return NS(nodes=[NS(recognition=True)])

        job = NS(wait=wait, get=get)
        return job

    def test_catalog_before_wait_no_probe_detail_or_capture(self):
        with desktop_text.probe_ocr(self.tasker) as evidence:
            self.assertIsNone(evidence)
            self.record("catalog")
        self.record("screen")
        cfg = ("1", "4", "1")
        self.assertEqual(self.events, [("post", cfg), ("catalog", cfg), ("wait", cfg), ("screen", (None,)*3)])
        kind, params, image = self.posted
        self.assertEqual((kind, vars(params)), ("OCR", dict(roi=[0, 0, 64, 48], only_rec=True)))
        self.assertEqual(image.shape, (96, 96, 3))
        self.assertEqual(image.dtype, np.uint8)
        self.assertFalse(image.any())

    def test_optional_failures_and_catalog_exception(self):
        for error in ("post", "wait", None):
            for broken in (False, True):
                with self.subTest(error=error, broken=broken):
                    self.failure = error
                    self.events.clear()

                    def build():
                        with desktop_text.probe_ocr(self.tasker):
                            self.record("catalog")
                            if broken:
                                raise ValueError("invalid catalog")

                    if broken:
                        self.assertRaisesRegex(ValueError, "invalid catalog", build)
                    else:
                        build()
                    self.assertEqual([name for name, _ in self.events],
                                     ["post", "catalog"] + ([] if error == "post" else ["wait"]))
                    self.assertFalse(any(k in os.environ for k in self.keys))

    def test_custom_env_skips_post_and_foreign_changes_survive(self):
        for key in self.keys:
            with self.subTest(key=key), patch.dict(os.environ, {key: "7"}):
                with desktop_text.probe_ocr(self.tasker):
                    self.assertEqual(os.environ[key], "7")
                self.assertEqual(os.environ[key], "7")
                self.assertEqual(self.events, [])
        with desktop_text.probe_ocr(self.tasker):
            os.environ[self.keys[1]] = "6"
        self.assertEqual([os.environ.get(k) for k in self.keys], [None, "6", None])

    def test_worker_and_tutorial_still_require_detail(self):
        self.assertTrue(desktop_text.warm(self.tasker, tutorial=True))
        self.assertEqual(self.events, [(k, ("1", "3", "1")) for k in ("post", "wait", "get")])
        self.events.clear()
        self.failure = "get"
        self.tasker.screen_recognizers = NS(resource=NS(get_node_data=lambda name: {
            "recognition": {"type": "NeuralNetworkClassify",
                            "param": {"model": "shop_faces.onnx", "labels": ["background"]}}}))
        self.assertEqual(desktop_text.warm_joint(self.tasker), dict(shopWarm=False, nativeTextWarm=False))
        self.assertEqual(self.events, [(k, cfg) for cfg in ((None, "1", None), ("1", "4", "1"))
                                       for k in ("post", "wait", "get")])
        self.assertFalse(any(k in os.environ for k in self.keys))


if __name__ == "__main__":
    unittest.main(argv=[arg for arg in sys.argv if arg != "--replay"])
