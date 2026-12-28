"""Offline UI checks. --smoke keeps Tk hidden and never opens a source or writes a model."""
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import ark_video_window as app


FIELDS = dict(video="example.mp4", creator="anon1", match="game1", mode="标准模拟",
              start="22.5", end="", fps="3", crop="16， 20, 1280 720")


class ConfigTests(unittest.TestCase):
    def test_options(self):
        self.assertEqual(app.options(FIELDS), dict(creator="anon1",match="game1",mode="standard",
                         start=22.5,end=None,fps=3,crop=(16,20,1280,720)))
        for bad in (dict(video=""), dict(start="x"), dict(end="?" ), dict(crop="1 2 3")):
            with self.assertRaises(ValueError):
                app.options(dict(FIELDS,**bad))

    def test_missing(self):
        report = app.summary(dict(name="demo", missing=["self","rack"], counts={"peer":2}, heldOutFrames=0))
        self.assertIn("本人待选",report)
        self.assertIn("装备栏可见",report)
        self.assertIn("尚未验证",report)


if __name__ == "__main__" and "--smoke" in sys.argv:
    sys.argv.remove("--smoke")

    class HiddenTests(unittest.TestCase):
        def setUp(self):
            self.root = app.tk.Tk()
            self.root.withdraw()
            self.addCleanup(self.root.destroy)
            self.api = Mock()
            self.win = app.Window(self.root,self.api,smoke=True)
            self.win.refresh = Mock()
            self.win.populate(["a","b"],"a")

        def finish(self):
            self.assertTrue(self.win.busy)
            self.assertTrue(all(b.instate(["disabled"]) for b in self.win.buttons))
            def check():
                if self.win.busy:
                    self.root.after(20,check)
                else:
                    self.root.quit()
            self.root.after(20,check)
            timeout = self.root.after(3000,self.root.quit)
            self.root.mainloop()
            self.root.after_cancel(timeout)
            self.assertFalse(self.win.busy)
            self.assertFalse(self.root.winfo_ismapped())
            self.assertTrue(all(not b.instate(["disabled"]) for b in self.win.buttons))

        def test_scan_once(self):
            for key, value in FIELDS.items():
                self.win.values[key].set(value)
            self.win.values["name"].set("new")
            self.win.dense.set(True)
            self.api.identifier.return_value = "new"
            workers = []
            def scan(*args, **kwargs):
                workers.append(threading.get_ident())
                return dict(saved=5)
            self.api.scan.side_effect = scan
            self.win.scan()
            self.win.scan()
            self.finish()
            self.assertNotEqual(workers[0],threading.get_ident())
            self.api.scan.assert_called_once_with("new","example.mp4",dense=True,**app.options(FIELDS))
            self.win.refresh.assert_called_once_with("new")

        def test_review_training_failure_and_retry(self):
            with patch.object(app,"review",return_value="ok") as review:
                self.win.edit()
                self.finish()
                review.assert_called_once_with("a")
            self.win.values["model"].set("model1")
            left,right = self.win.groups
            left.selection_set(0)
            right.selection_set(0)
            self.win.train()
            self.api.train.assert_not_called()
            right.selection_clear(0)
            right.selection_set(1)
            self.api.train.side_effect = [ValueError("不同模拟模式"),dict(
                name="model1", counts={"peer":1,"other":1}, missing=["self"], heldOutFrames=2)]
            self.win.train()
            self.finish()
            self.assertIn("不同模拟模式",self.win.status.get())
            self.win.train()
            self.finish()
            self.api.train.assert_called_with("model1",["a"],["b"])
            self.assertIn("独立测试 2 帧",self.win.status.get())


if __name__ == "__main__":
    unittest.main()
