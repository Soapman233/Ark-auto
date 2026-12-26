"""Per-Frame recognition reuse for ArkHarness. No controller or file I/O.

After importing harness.screen.read, call hook = install() once in the worker.
hook.stats() reports new hits only, hook.uninstall() restores the stock methods.
Every callback gets a fresh Frame. Only bounded, byte-exact negative scene
evidence survives a callback. No recognition result or context is retained.
"""
import json
from functools import wraps
from time import monotonic


def _key(value):
    """Copy the actual JSON parameters including ROI, model and expected text."""
    try:
        return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False,
                          separators=(',', ':'))
    except (TypeError, ValueError, OverflowError, RecursionError):
        return None


class _FrameCache:
    def __init__(self, owner, frame):
        self.owner = owner
        self.context = frame.context
        self.image = frame.image
        self.results = frame.results
        self.snapshot = frame.image.copy()
        self.nodes = {}
        self.cards = {}
        self.nested = {}

    def matches(self, frame):
        # A controller may recycle a writable NumPy buffer. Never rely on
        # pointer equality, timestamps or a partial hash to identify a frame.
        import numpy as np
        image = frame.image
        if (self.context is not frame.context or self.image is not image
                or self.results is not frame.results or self.snapshot.dtype != image.dtype
                or self.snapshot.shape != image.shape):
            return False
        # Group adjacent bytes for fewer comparisons, still checking every
        # pixel exactly. The normal 1280x720x3 uint8 frame is divisible by 8.
        if image.dtype == np.uint8 and image.flags.c_contiguous and image.size % 8 == 0:
            return np.array_equal(self.snapshot.reshape(-1).view(np.uint64),
                                  image.reshape(-1).view(np.uint64))
        return np.array_equal(self.snapshot, image)


def _prep_labels(detail):
    """Retain only the named OCR leaves of the unmodified preparation HUD."""
    if detail is None:
        return
    todo = [detail]
    while todo:
        parent = todo.pop()
        if getattr(parent, 'name', None) in ('Rest.Text', 'Prep.ReadyText'):
            if getattr(parent, 'hit', False) and str(parent.algorithm) == 'OCR':
                yield parent
        else:
            todo.extend(getattr(getattr(parent, 'best_result', None), 'sub_results', ()))


def _children(detail):
    return getattr(getattr(detail, 'best_result', None), 'sub_results', ())


def _branch_key(frame, branch, resource):
    """Fingerprint the complete *active* recognition tree and all input bytes.

    Only pure, fixed-rectangle nodes qualify. References, including shared
    children, resolve against this callback's configuration, not a file.
    """
    rois, nodes = set(), {}

    def visit(ref, depth):
        if depth > 5:
            raise ValueError('unknown scene graph')
        node = frame.data(ref) if isinstance(ref, str) else ref
        if node.get('inverse') or not node.get('enabled', True):
            raise ValueError('modified recognition')
        rec = node['recognition']
        if isinstance(ref, str):
            nodes[ref] = rec
        kind, params = rec['type'], rec['param']
        if kind in ('And', 'Or'):
            subs = params['all_of' if kind == 'And' else 'any_of']
            if not isinstance(subs, list) or not 1 <= len(subs) <= 8:
                raise ValueError('unknown branch')
            for child in subs:
                visit(child, depth + 1)
            return
        if (kind not in ('OCR', 'TemplateMatch', 'ColorMatch') or params.get('color_filter')
                or params.get('condition') or params.get('order_by') == 'Random'
                or params.get('roi_offset') != [0, 0, 0, 0]):
            raise ValueError('non-local recognition')
        x, y, w, h = params['roi']
        if (not all(type(n) is int for n in (x, y, w, h)) or min(x, y) < 0
                or min(w, h) <= 0 or x+w > 1280 or y+h > 720):
            raise ValueError('non-static ROI')
        rois.add((x, y, w, h))

    visit(branch, 0)
    config = _key(nodes)
    if config is None or not rois or sum(w*h for _, _, w, h in rois) > 48000:
        raise ValueError('unsupported branch')
    pixels = tuple(frame.image[y:y+h, x:x+w].tobytes() for x, y, w, h in sorted(rois))
    return resource, config, pixels


def _direct_scene(context, image, names):
    # A direct, one-off Or never alters the current context's pipeline.
    from maa.pipeline import JOr, JRecognitionType
    return context.run_recognition_direct(JRecognitionType.Or, JOr(any_of=names), image)


def _confirmed_miss(frame, detail):
    """Don't infer absence from an interrupted or unstarted recognition."""
    if detail is None or detail.hit is not False or not _children(detail):
        return False
    rec = frame.data(detail.name)['recognition']
    children = _children(detail)
    if rec['type'] == 'And':
        return children[-1].hit is False
    if rec['type'] == 'Or':
        return ([c.name for c in children] == rec['param']['any_of']
                and all(c.hit is False for c in children))
    return False


class _SceneMisses:
    """Skip only confirmed absent overlays on unchanged pixels for up to 3 reads."""
    branches = ('Screen.EnemyPanel', 'Screen.CommandDetails', 'Bounty.Screen', 'Supply.Screen', 'Tactic.Screen')

    def __init__(self):
        self.misses = {}
        self.seq = 0
        self.skips = 0

    def read(self, frame, original):
        if frame.image.shape != (720, 1280, 3) or frame.image.dtype.name != 'uint8':
            return original(frame, 'Screen.Scene')
        try:
            scene = frame.data('Screen.Scene')
            names = scene['recognition']['param']['any_of']
            if (scene['recognition']['type'] != 'Or' or scene.get('inverse') or not scene.get('enabled', True)
                    or not all(isinstance(n, str) for n in names) or len(set(names)) != len(names)
                    or 'Screen.PrepHud' not in names):
                return original(frame, 'Screen.Scene')
            resource = frame.context.tasker.resource.hash
            if not isinstance(resource, str) or not resource:
                return original(frame, 'Screen.Scene')
        except (AttributeError, KeyError, RuntimeError, TypeError, ValueError):
            return original(frame, 'Screen.Scene')
        self.seq += 1
        now = monotonic()
        keys, skip = {}, set()
        for name in self.branches:
            if name not in names:
                continue
            target = name
            try:
                if name == 'Screen.CommandDetails':
                    # A miss here is reusable only if Command.Panel itself ran
                    # and missed. The HUD may change and must run every time.
                    node = frame.data(name)
                    rec = node['recognition']
                    if (node.get('inverse') or not node.get('enabled', True) or rec['type'] != 'And'
                            or rec['param']['all_of'] != ['Screen.PrepHud', 'Command.Panel']):
                        continue
                    target = 'Command.Panel'
                keys[name] = _branch_key(frame, target, resource)
            except (AttributeError, KeyError, RuntimeError, TypeError, ValueError):
                continue
            prev = self.misses.get(name)
            if prev and self.seq-prev[0] <= 3 and now-prev[1] <= 8 and keys[name] == prev[2]:
                skip.add(name)
        result = None
        if skip:
            try:
                result = _direct_scene(frame.context, frame.image, [n for n in names if n not in skip])
            except (ImportError, AttributeError, TypeError, RuntimeError, ValueError):
                pass
            if result and result.hit and any(c.hit and c.name == 'Screen.PrepHud' for c in _children(result)):
                self.skips += len(skip)
                frame.results['Screen.Scene'] = result
            else:
                result = None
        if result is None:
            result = original(frame, 'Screen.Scene')
        if not any(c.hit and c.name == 'Screen.PrepHud' for c in _children(result)):
            self.misses.clear()
            return result
        for child in _children(result):
            if child.name not in keys or child.hit:
                continue
            check = child
            if child.name == 'Screen.CommandDetails':
                check = next((c for c in _children(child) if c.name == 'Command.Panel'), None)
            if _confirmed_miss(frame, check):
                self.misses[child.name] = self.seq, now, keys[child.name]
        return result


class _Hook:
    def __init__(self, native, read):
        self.native = native
        self.read = read
        self.original = native.Frame.node
        self.identity = read.card_identity
        self.counts = dict(frames=0, invalidations=0, roiHits=0, cardHits=0, nestedHits=0)
        self.scenes = _SceneMisses()

    def stats(self):
        return {**self.counts, 'sceneBranchSkips': self.scenes.skips,
                'hits': sum(self.counts[k] for k in ('roiHits', 'cardHits', 'nestedHits'))}

    def cache(self, frame):
        memo = getattr(frame, '_ladder_vision', None)
        if memo is not None and memo.owner is self and memo.matches(frame):
            return memo
        if memo is not None:
            # Discard the framework's no-override results too when an old
            # Frame instance is explicitly repurposed for a new image.
            frame.results.clear()
            self.counts['invalidations'] += 1
        self.counts['frames'] += 1
        frame._ladder_vision = memo = _FrameCache(self, frame)
        return memo

    def node(self, frame, name, **override):
        # The stock Frame already memoizes calls without overrides. It does
        # not expose OCR nested under Screen.Scene -> Screen.PrepHud, and
        # bypasses caching altogether for any explicit ROI.
        memo = self.cache(frame)
        if not override:
            if name not in frame.results and name in memo.nested:
                self.counts['nestedHits'] += 1
                return memo.nested[name]
            if name == 'Shop.DismissibleDetails' and name not in frame.results:
                result = self.original(frame, name)
                for child in _children(result):
                    if child.name == 'Shop.ConfirmLevelText' and str(child.algorithm) == 'OCR':
                        memo.nested[child.name] = child
                return result
            if name in ('Screen.Scene', 'Screen.PrepHud') and name not in frame.results:
                result = self.scenes.read(frame, self.original) if name == 'Screen.Scene' else self.original(frame, name)
                for leaf in _prep_labels(result):
                    memo.nested.setdefault(leaf.name, leaf)
                return result
            return self.original(frame, name)
        params = _key(override)
        if params is None:
            return self.original(frame, name, **override)
        key = name, params
        if key in memo.nodes:
            self.counts['roiHits'] += 1
            return memo.nodes[key]
        result = self.original(frame, name, **override)
        # None means the recognition never started. It is not an OCR miss.
        if result is not None and str(result.algorithm) == 'OCR':
            memo.nodes[key] = result
        return result

    def card_identity(self, frame, name_roi, expected, *, face_roi, faces):
        # This helper calls Context.run_recognition directly instead of
        # Frame.node. Cache its immutable return only, never the live card
        # dict, the price or an entire previous shop.
        memo = self.cache(frame)
        key = _key((name_roi, expected, face_roi, faces))
        if key is not None and key in memo.cards:
            self.counts['cardHits'] += 1
            return memo.cards[key]
        result = self.identity(frame, name_roi, expected, face_roi=face_roi, faces=faces)
        if key is not None and (result[0] or result[1]):
            memo.cards[key] = result
        return result

    def attach(self):
        @wraps(self.original)
        def node(frame, name, **override):
            return self.node(frame, name, **override)

        @wraps(self.identity)
        def card(frame, name_roi, expected, *, face_roi, faces):
            return self.card_identity(frame, name_roi, expected, face_roi=face_roi, faces=faces)

        node._ladder_hook = self
        self.node_wrapper = self.native.Frame.node = node
        self.card_wrapper = self.read.card_identity = card
        return self

    def uninstall(self):
        if self.native.Frame.node is self.node_wrapper:
            self.native.Frame.node = self.original
        if self.read.card_identity is self.card_wrapper:
            self.read.card_identity = self.identity


def install():
    """Install once per worker after the portable runtime has been configured."""
    from harness.screen import native, read
    old = getattr(native.Frame.node, '_ladder_hook', None)
    return old if old is not None else _Hook(native, read).attach()
