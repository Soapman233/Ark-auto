"""Same-frame scores for the final HandSale.Click veto and its audit trail.

The unfiltered-name request, catalog-constrained name and level are separate
OCR reads. They share an image and must not be treated as independent votes.
No score here authorizes input. Never backfill a missing score by reading again.
"""
from contextlib import contextmanager
from math import isfinite
from weakref import ref


REQUIRED = (("titleScore", "干员姓名"), ("catalogNameScore", "目录姓名"),
            ("levelScore", "等级"), ("buttonScore", "出售按钮"),
            ("roundScore", "回合"), ("timerScore", "倒计时"))


def unverified(scores):
    """One weak or unavailable observation vetoes an irreversible hand sale."""
    for key, label in REQUIRED:
        value = scores.get(key) if type(scores) is dict else None
        if type(value) not in (int, float) or not .95 <= value <= 1:
            return label
    return None


def _clean(text):
    return "".join(text.split()).replace("：", ":")


def _single(rows, expected=None):
    try:
        if not isinstance(rows, (list, tuple)) or len(rows) != 1:
            return None
        row = rows[0]
        text, score = _clean(row.text), row.score
        if not text or type(score) not in (float, int) or not isfinite(score) or not 0 <= score <= 1:
            return None
        if expected is None:
            if not text.isascii() or not text.isdecimal():
                return None
        elif text != _clean(expected):
            return None
        return float(score)
    except Exception:
        return None


def _cached(frame, key, expected=None):
    try:
        result = frame.results.get(key)
        if result.name != key or str(result.algorithm) != "OCR" or result.hit is not True:
            return None
        return _single(result.filtered_results, expected)
    except Exception:
        return None


@contextmanager
def _observe(instance, key, collect):
    """Scope the observer to one synchronous call on one reader instance."""
    try:
        attrs = vars(instance)
        missing = object()
        previous = attrs.get(key, missing)
        method = getattr(instance, key, None)
        if type(attrs) is not dict or not callable(method):
            raise TypeError

        def observed(*args, **kwargs):
            value = method(*args, **kwargs)
            try:
                collect(value, *args, **kwargs)
            except Exception:
                pass
            return value

        attrs[key] = observed
    except Exception:
        yield
        return
    try:
        yield
    finally:
        if attrs.get(key) is observed:
            if previous is missing:
                del attrs[key]
            else:
                attrs[key] = previous


class Capture:
    """One observer per sell callback. Keep only weak bindings and numeric fields."""
    def __init__(self, ctx, image):
        self._step = 0
        self._title = None
        self._scores = dict.fromkeys(key for key, _ in REQUIRED)
        try:
            self._context, self._image = ref(ctx), ref(image)
        except TypeError:
            self._step = -1

    def _same(self, ctx, image):
        if (self._step >= 0 and ctx is not None and image is not None
                and self._context() is ctx and self._image() is image):
            return True
        self._step = -1
        return False

    def _frame(self, frame, step):
        try:
            if self._step == step and self._same(frame.context, frame.image):
                return True
        except Exception:
            pass
        self._step = -1
        return False

    def original(self, recognition, original, ctx, args):
        """Observe the raw title and button on the upstream reader's own Frame."""
        try:
            bound = self._step == 0 and self._same(ctx, args.image)
        except Exception:
            bound = False
        if not bound:
            self._step = -1
            return original(ctx, args)
        seen = False

        def button(value, frame, buttons):
            nonlocal seen
            if seen:
                self._step = -1
            seen = True
            if self._frame(frame, 0) and value is not None:
                self._title = _clean(recognition.name)
                self._scores["titleScore"] = _cached(frame, "Board.CarriedName", recognition.name)
                if len(buttons) == 1 and tuple(buttons[0].box) == tuple(value):
                    self._scores["buttonScore"] = _single(buttons, "出售")

        with _observe(recognition, "sell_button", button):
            result = original(ctx, args)
        self._step = 1 if self._step == 0 and result is not None else -1
        return result

    def hud(self, frame, rnd, seconds):
        """Only credit directly read digits agreeing with the guard's final value."""
        if self._frame(frame, 1):
            self._step = 2
            if type(rnd) is int and rnd > 0:
                self._scores["roundScore"] = _cached(frame, "Round.Number", f"回合{rnd}")
            if type(seconds) is int and seconds > 0:
                self._scores["timerScore"] = _cached(frame, "Screen.PrepSeconds", str(seconds))

    def identity(self, read, reader, frame):
        """The expected-name override bypasses Frame.results. Observe it in flight."""
        if not self._frame(frame, 2):
            return read(reader, frame)
        names = []

        def catalog(rows, key, **kw):
            if key == "Board.CarriedName" and kw.get("expected") is not None:
                names.append(rows)

        with _observe(frame, "rows", catalog):
            identity = read(reader, frame)
        try:
            if (self._frame(frame, 2) and identity.get("id")
                    and identity.get("candidateIds") == [identity["id"]]):
                if (len(names) == 1 and self._title == _clean(identity["name"])):
                    self._scores["catalogNameScore"] = _single(names[0], identity["name"])
                self._scores["levelScore"] = _cached(frame, "Board.OperatorLevel")
                self._step = 3
        except Exception:
            self._step = -1
        return identity

    def scores(self):
        """The caller has verified the exact selected ID and all input conditions."""
        if self._step == 3 and any(v is not None for v in self._scores.values()):
            return self._scores.copy()
        return None
