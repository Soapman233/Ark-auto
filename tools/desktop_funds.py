"""Cross-check a previously observed zero under the solo operator detail overlay.

Keep the ordinary ArkHarness reader and its HUD comparison. No shop, inventory,
PC, or global OCR thresholds are changed by this adapter.
"""

from contextvars import ContextVar
from functools import wraps


_FUNDS = "Screen.Funds"
_ADB_ROI = [1185, 514, 33, 27]
_DETAIL = ContextVar("ark_board_detail", default=None)


def _confirmed_zero(frame, rnd, read_integer):
    if (frame.roi(_FUNDS) != _ADB_ROI or not frame.hit("Screen.OperatorDetailsVisible")
            or read_integer(frame, "Round.Number", r"回合([0-9]+)") != rnd):
        return False
    # An unreadable or conflicting original result is not evidence for zero.
    # Only corroborate a lone, low-confidence zero rejected by the normal path.
    raw = frame.rows(_FUNDS, fallback_unfiltered=True)
    if len(raw) != 1 or raw[0].text.strip() != "0":
        return False
    # Cross-check two crops independently: natural colours without the right
    # badge edge, then the tighter gold-text mask. Never accept a single vote.
    return (frame.text(_FUNDS, roi=[1185, 515, 30, 26], color_filter="", min_score=0.90) == "0"
            and frame.text(_FUNDS, roi=[1187, 516, 25, 24], min_score=0.90) == "0")


def _install(board):
    analyze = board.BoardReadRecognition.analyze
    if getattr(analyze, "_desktop_funds", False):
        return
    read_integer = board.screen_integer

    @wraps(analyze)
    def inspect(self, context, argv):
        hud = self.hud
        if (argv.node_name != "BoardRead.ReadDetails" or not hud
                or type(hud[0]) is not int or hud[0] < 1 or type(hud[1]) is not int or hud[1] != 0
                or not (self.reader.mode_id_hint or "").startswith("mode_single_")):
            return analyze(self, context, argv)
        # Bind only this panel read to the HUD from the prior board scan.
        token = _DETAIL.set((argv.image, hud[0]))
        try:
            return analyze(self, context, argv)
        finally:
            _DETAIL.reset(token)

    @wraps(read_integer)
    def integer(frame, node, *args, **kwargs):
        value = read_integer(frame, node, *args, **kwargs)
        if value is None and node == _FUNDS and not args and not kwargs:
            scope = _DETAIL.get()
            if scope and scope[0] is frame.image and _confirmed_zero(frame, scope[1], read_integer):
                return 0
        return value

    inspect._desktop_funds = True
    board.screen_integer = integer
    board.BoardReadRecognition.analyze = inspect


def install():
    from harness.screen import board_read
    _install(board_read)
