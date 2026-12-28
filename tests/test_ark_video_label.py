"""Local label editor tests. --smoke uses hidden Tk windows and generated PNG/JPG."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from ark_video_label import _time, review


class LabelTests(unittest.TestCase):
    def test_precise_time(self):
        self.assertEqual(_time(0), "00:00:00.000")
        self.assertEqual(_time(3_726_009), "01:02:06.009")

    def test_empty(self):
        with self.assertRaises(ValueError):
            review(Path("."), [], {}, self.fail, smoke=True)


if __name__ == "__main__" and "--smoke" in sys.argv:
    sys.argv.remove("--smoke")
    import tkinter as tk
    from tkinter import ttk
    import cv2
    import numpy as np

    class HiddenTests(unittest.TestCase):
        def setUp(self):
            tmp = TemporaryDirectory()
            self.addCleanup(tmp.cleanup)
            self.folder = Path(tmp.name)
            self.entries = []
            for i, ext in enumerate((".png", ".jpg", ".png")):
                name = f"复核 {i}{ext}"
                ok, raw = cv2.imencode(ext, np.zeros((36, 64, 3), dtype=np.uint8))
                self.assertTrue(ok)
                (self.folder / name).write_bytes(raw.tobytes())
                self.entries.append(dict(file=name, index=i, ms=i*750, hint="panel"))

        def test_smoke_never_saves(self):
            save = Mock()
            for n in (0, 1, 3):
                labels = {e["file"]: "unknown" for e in self.entries[:n]}
                before = labels.copy()
                review(self.folder, self.entries, labels, save, smoke=True)
                self.assertEqual(labels, before)
            save.assert_not_called()

        def test_manual_edits_and_failed_save(self):
            a, b, c = [e["file"] for e in self.entries]
            labels, saved = {a: "other"}, []

            def save(data):
                if data.get(b) == "rack":
                    raise OSError("read only")
                saved.append(data)

            def drive(win):
                self.assertFalse(win.winfo_ismapped())
                def buttons(node):
                    for child in node.winfo_children():
                        if isinstance(child, (ttk.Button, ttk.Radiobutton)):
                            yield child
                        yield from buttons(child)

                def press(prefix):
                    next(btn for btn in buttons(win) if btn["text"].startswith(prefix)).invoke()

                self.assertFalse(saved)
                press("3 ")
                self.assertEqual(labels, {a:"other", b:"self"})
                press("6 ")
                self.assertEqual(labels[b], "self")
                press("下一未标")
                press("7 ")
                self.assertEqual(labels[c], "unknown")
                press("←")
                press("0 ")
                self.assertEqual(labels, {a:"other", c:"unknown"})
                self.assertEqual(len(saved), 3)
                self.assertEqual(saved[0], {a:"other", b:"self"})

            with patch.object(tk.Tk, "deiconify", lambda win: None), patch.object(tk.Tk, "mainloop", drive):
                review(self.folder, self.entries, labels, save)


if __name__ == "__main__":
    unittest.main()
