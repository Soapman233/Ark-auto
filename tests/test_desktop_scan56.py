"""PC and MuMu mode checks using the same unhinted OCR gates as the worker."""
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock
import os, sys, unittest

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
KIT = APP / ".runtime/ark-full/ArkHarness"
sys.path[:0] = [str(APP / "tools"), str(KIT)]
import desktop_recovery as recovery
from harness.core.modes import MODE_BY_LABEL


class JointTitle(unittest.TestCase):
    def test_pc_exact_once_for_all_modes(self):
        for label, mode in MODE_BY_LABEL.items():
            for pc in (True, False):
                frame=NS(roi=Mock(return_value=[1192,534,30,26] if pc else [1185,514,33,27]),
                         rows=Mock(return_value=[NS(text=label,score=.98)]))
                recovery._joint_mode(frame,mode)
                frame.roi.assert_called_once_with("Screen.Funds")
                if pc:
                    frame.rows.assert_called_once_with("Screen.Mode")
                else:
                    frame.rows.assert_called_once_with("Screen.Mode", roi=[140,16,94,35], only_rec=True)

    def test_no_guessing_or_fallback(self):
        high=NS(text="终极模拟",score=.99)
        for wrong in ([],[high,high],[NS(text="终极模拟",score=.949)],
                      [NS(text="冬极模拟",score=.9999)],[NS(text="标准模拟",score=1)],
                      [NS(text="入门协议",score=.999)],[NS(text="终极模拟",score=float("nan"))]):
            f=NS(roi=lambda _:[1192,534,30,26],rows=Mock(side_effect=[wrong,[high]]))
            with self.assertRaisesRegex(RuntimeError,"多人模式"):
                recovery._joint_mode(f,"mode_multi_abyss")
            f.rows.assert_called_once_with("Screen.Mode")


if __name__ == "__main__":
    if sys.argv[1:] == ["--frames"]:
        import runpy
        runpy.run_path(str(ROOT/"runs/desktop/assessment056/scan/archive.py"),run_name="__main__")
    else:
        unittest.main()
