"""PC joint digit warm-up only. No native runtime, device or images required."""
from contextlib import ExitStack
import os
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path.insert(0, str(APP / "tools"))
import desktop_text


class JointWarmTests(unittest.TestCase):
    keys = ("ORT_LOAD_CONFIG_FROM_MODEL", "ORT_INTRA_OP_NUM_THREADS", "ORT_INTER_OP_NUM_THREADS")

    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.dict(os.environ))
        for key in self.keys:
            os.environ.pop(key, None)
        stack.enter_context(patch.dict(sys.modules, {
            "maa.pipeline": NS(JOCR=NS, JNeuralNetworkClassify=NS),
            "numpy": NS(zeros=lambda shape, dtype: (shape, dtype), uint8="uint8")
        }))
        self.calls = []
        self.fail = None
        self.foreign = False
        self.nodes = {
            "Shop.Face": dict(recognition=dict(type="NeuralNetworkClassify",
                param=dict(model="shop_faces.onnx", labels=["background", "chess"]))),
            "Screen.PrepSeconds": dict(recognition=dict(type="OCR", param=dict(model="digits", only_rec=True)))
        }
        self.tasker = NS(screen_recognizers=NS(resource=NS(get_node_data=self.nodes.get)),
                         post_recognition=self.post)

    def post(self, kind, params, image):
        model = getattr(params, "model", "")
        current = lambda: tuple(os.environ.get(k) for k in self.keys)
        record = dict(kind=kind, model=model, image=image, params=vars(params), env=[current()])
        self.calls.append(record)

        def stage(name):
            record["env"].append(current())
            if model == "digits":
                if name == self.fail:
                    raise RuntimeError(name)
                if self.foreign:
                    os.environ[self.keys[1]] = "7"

        def wait():
            stage("wait")
            return job

        def get():
            stage("get")
            if self.fail == "empty" and model == "digits":
                return NS(nodes=[])
            return NS(nodes=[NS(recognition=True)])

        job = NS(wait=wait, get=get)
        stage("post")
        return job

    def test_only_pc_adds_digits_on_its_own_blank(self):
        result = desktop_text.warm_joint(self.tasker, pc=True)
        self.assertEqual(result, dict(shopWarm=True, nativeTextWarm=True, nativeDigitsWarm=True))
        self.assertEqual([r["model"] for r in self.calls], ["shop_faces.onnx", "", "digits"])
        for row, cfg in zip(self.calls, [(None, "1", None), ("1", "4", "1"), ("1", "1", "1")]):
            self.assertEqual(row["env"], [cfg]*4)
            self.assertEqual(row["image"], ((96, 96, 3), "uint8"))
        self.assertEqual(self.calls[-1]["kind"], "OCR")
        self.assertEqual(self.calls[-1]["params"], dict(roi=[0, 0, 64, 48], only_rec=True, model="digits"))
        self.assertFalse(any(k in os.environ for k in self.keys))

    def test_other_profiles_keep_their_original_models(self):
        for pc in (False, None, 1, "pc"):
            self.calls.clear()
            self.assertEqual(desktop_text.warm_joint(self.tasker, pc=pc),
                             dict(shopWarm=True, nativeTextWarm=True))
            self.assertEqual([r["model"] for r in self.calls], ["shop_faces.onnx", ""])

    def test_unknown_node_never_selects_another_model(self):
        rec = self.nodes["Screen.PrepSeconds"]["recognition"]
        for target, override in ((rec, dict(type="And")), (rec["param"], dict(model="custom")),
                                 (rec["param"], dict(only_rec=1)), (rec["param"], dict(only_rec=False)),
                                 (self.nodes, {"Screen.PrepSeconds": None})):
            with self.subTest(override=override), patch.dict(target, override):
                self.calls.clear()
                self.assertFalse(desktop_text.warm_joint(self.tasker, pc=True)["nativeDigitsWarm"])
                self.assertEqual(len(self.calls), 2)

    def test_failed_post_wait_or_read_restores_settings(self):
        for self.fail in ("post", "wait", "get", "empty"):
            with self.subTest(stage=self.fail):
                self.calls.clear()
                result = desktop_text.warm_joint(self.tasker, pc=True)
                self.assertEqual(result, dict(shopWarm=True, nativeTextWarm=True, nativeDigitsWarm=False))
                self.assertFalse(any(k in os.environ for k in self.keys))
                self.assertEqual(len(self.calls), 3)

    def test_inherited_and_replaced_settings_survive(self):
        for key in self.keys:
            with self.subTest(key=key), patch.dict(os.environ, {key: "6"}):
                self.calls.clear()
                result = desktop_text.warm_joint(self.tasker, pc=True)
                self.assertFalse(result["nativeTextWarm"] or result["nativeDigitsWarm"])
                self.assertFalse(any(c["kind"] == "OCR" for c in self.calls))
                self.assertEqual(os.environ[key], "6")
        self.foreign = True
        self.assertTrue(desktop_text.warm_joint(self.tasker, pc=True)["nativeDigitsWarm"])
        self.assertEqual([os.environ.get(k) for k in self.keys], [None, "7", None])


if __name__ == "__main__":
    unittest.main()
