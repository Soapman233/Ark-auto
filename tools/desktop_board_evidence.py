"""Passive local observations from the existing joint BoardRead recognition.

A pick is a proposed click. A read is the resulting panel recognition, before
the close click. The next clean sample for that tile may be linked to the read,
but none of these events certifies action delivery or replaces a native check.
"""
from functools import wraps
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from queue import Full, Queue
import re
from threading import Thread
from time import monotonic
from weakref import ref

MAX_TILES = 384
MAX_BYTES = 8 * 1024 * 1024
QUEUE_SIZE = 16
_NODES = {"BoardRead.Anchor": "field", "BoardRead.Pick": "pick", "BoardRead.ReadDetails": "read"}
_DIRECTIONS = ("UP", "DOWN", "LEFT", "RIGHT")


class _Disabled:
    def __init__(self, reason):
        self.reason = reason

    def close(self):
        return dict(enabled=False, reason=self.reason)


def _identity(detail, reader):
    # Never serialize arbitrary recognition strings, candidate lists or OCR.
    key = detail.get("id")
    if (isinstance(key, str) and re.fullmatch(r"chess_char_[a-z0-9_]{1,48}", key)
            and detail.get("candidateIds") == [key]
            and any(k == "chess" and key == cid for k, cid, _ in reader.shop_names.get(detail.get("name"), ()))):
        return key
    return None


def _direction(value):
    return value if value in _DIRECTIONS else None


def _score(value):
    return value if type(value) in (float, int) and 0 <= value <= 1 else None


def _stopped(guard):
    return guard.event.is_set() or any(p.exists() for p in guard.markers)


def install(req, directory, guard):
    """Install last, after desktop_rank. No imports of the harness unless opted in."""
    if req.get("boardEvidence") is not True or req.get("mode") != "joint":
        return _Disabled("off")
    try:
        directory = Path(directory)
        if (directory.name != req.get("session") or directory.resolve(strict=True) != directory
                or directory / "STOP" not in guard.markers or _stopped(guard)
                or not guard.token or req.get("token") != guard.token
                or req.get("device") != ("pc" if guard.pc else "adb")):
            return _Disabled("session")
        from harness.screen import board_read
        from harness.core.modes import MULTI_MODES
        if getattr(board_read.BoardReadRecognition.analyze, "_desktop_board_evidence", False) is True:
            return _Disabled("installed")
        return _Recorder(req, directory, guard, board_read, MULTI_MODES)
    except Exception:
        # Diagnostics must never prevent a session from running.
        return _Disabled("unavailable")


class _Recorder:
    def __init__(self, req, directory, guard, board_read, modes):
        import numpy as np
        from PIL import Image
        self.np, self.Image = np, Image
        self.req, self.guard, self.session = req, guard, req["session"]
        self.modes, self.board_read = modes, board_read
        self.folder = directory / "board-evidence"
        self.folder.mkdir()  # Never append to another run or follow an existing link.
        self.closed = self.full = self.failed = False
        self.reader = self.scope = self.current = self.pick = self.after = None
        self.seq = self.scan = self.last_round = self.tiles = self.bytes = self.errors = self.dropped = 0
        self.started = monotonic()
        self.queue = Queue(QUEUE_SIZE)
        cls = board_read.BoardReadRecognition
        self.original = original = cls.analyze

        @wraps(original)
        def observe(rec, context, argv):
            result = original(rec, context, argv)
            if result is not None and not (self.closed or self.full or self.failed):
                try:
                    self._observe(rec, argv, result)
                except Exception:
                    self.pick = self.after = None
                    self.errors += 1
            return result

        observe._desktop_board_evidence = True
        self.writer = Thread(target=self._write, name="BoardEvidence", daemon=True)
        self.writer.start()
        self.wrapper = cls.analyze = observe

    def _active(self):
        req, guard = self.req, self.guard
        return (not guard.event.is_set() and req.get("boardEvidence") is True
                and req.get("session") == self.session and req.get("mode") == "joint"
                and req.get("device") == ("pc" if guard.pc else "adb") and req.get("token") == guard.token)

    def _observe(self, rec, argv, result):
        # The harness serializes bound recognition callbacks within one session.
        kind = _NODES.get(argv.node_name)
        task = argv.task_detail.task_id
        if (not kind or argv.custom_recognition_name != "ArkBoardRead"
                or type(task) is not int or task <= 0 or not self._active()):
            self.pick = self.after = None
            return
        params = json.loads(argv.custom_recognition_param)
        image, reader, board, stage = argv.image, rec.reader, rec.board, rec.stage
        mode, rnd = reader.mode_id_hint, rec.hud[0]
        if ((params.get("kind") if isinstance(params, dict) else params) != kind
                or rec.field != "normal" or not board or board.get("stageId") != stage
                or board.get("deployField", "normal") != "normal"
                or mode not in self.modes or self.req.get("modeId") != mode
                or self.req.get("stageId") not in (None, stage) or reader.stage_hint not in (None, stage)
                or not re.fullmatch(r"act3autochess_m\d{2}", stage)
                or stage not in reader.mode_records[mode]["stages"]
                or type(rnd) is not int or not 1 <= rnd <= 99 or rnd < self.last_round
                or rnd < (self.req.get("round") or 1)
                or (self.reader is not None and (self.reader is not reader or self.scope != (mode, stage)))
                or type(image) is not self.np.ndarray or image.shape != (720, 1280, 3)
                or image.dtype != self.np.uint8):
            self.pick = self.after = None
            return
        now = monotonic()
        if kind == "field":
            self.pick = self.current = None
            if result != (0, 0, 1, 1) or type(rec.deploy_cap) is not int or rec.deploy_cap < 1:
                return
            self.reader, self.scope, self.last_round = reader, (mode, stage), rnd
            self.current = (ref(rec), rec.hud)
            self.scan += 1
        elif not self.current or self.current[0]() is not rec or self.current[1] != rec.hud:
            self.pick = self.after = None
            return

        legal = self.board_read.deployment_tiles(reader.stages[stage], "normal")
        rows = {}
        if kind == "field":
            # Already produced by deployment_rows for this exact recognition.
            cache = reader.field_frame
            key = (stage, "normal", "normal", tuple(sorted(rec.points.items())))
            if cache is not None and cache[0] == key:
                rows = {(r["row"], r["col"]): r for r in cache[2]}
        tiles = list(rec.facings) if kind == "field" else [rec.tile]
        if kind == "field":
            # Save the most useful cells first under back pressure.
            tiles.sort(key=lambda t: bool(rec.facings[t] and rec.facings[t] == rec.saved_facings.get(t)))
        pending, self.pick = self.pick, None
        after, self.after = self.after, None
        if (kind == "pick" and after and after[0] == rec.hud and now - after[3] <= 3
                and after[1] != rec.tile):
            tiles.append(after[1])
        for tile in tiles:
            if tile not in legal or tile not in rec.facings or tile in rec.summons or tile in rec.uncertain_tiles:
                continue
            x, y = self.board_read.tile_point(board, *tile, view_name="normal")
            # field_infer._crop: 72x128 BGR pixels, anchored at the operator's feet.
            # Never include the player list, sidebars, hand, chat or outside the central board.
            if rec.points.get(tile) != (x, y) or not (436 <= x <= 1004 and 208 <= y <= 480):
                continue
            event = "after" if kind == "pick" and tile != rec.tile else kind
            detail = rec.field_pieces.get(tile, {}) if event == "field" else {}
            if event == "pick" and result != (x, y, 1, 1):
                continue
            if event == "read":
                if not pending or pending[:2] != (task, tile) or now - pending[3] > 3:
                    continue
                detail = result.detail
            identity = _identity(detail, reader)
            if event == "read" and not identity:
                continue
            patch = image[y-108:y+20, x-36:x+36]
            row = rows.get(tile, {})
            if row and not self.np.array_equal(patch, cache[1][y-108:y+20, x-36:x+36]):
                row = {}
            meta = dict(kind=event, stage=stage, mode=mode, round=rnd, task=task, scan=self.scan,
                        elapsedMs=round((now-self.started)*1000), tile=tile, point=(x, y), id=identity,
                        facing=_direction(rec.facings[tile]), savedFacing=_direction(rec.saved_facings.get(tile)))
            if row:
                meta.update(dir=_direction(row.get("dir")), dir_confidence=_score(row.get("dir_confidence")),
                            p_empty=_score(row.get("p_empty")))
            if event == "read":
                meta.update(pick=pending[2], rankResolved="rankProof" in detail)
            elif after and after[:2] == (rec.hud, tile) and now - after[3] <= 3:
                meta.update(afterRead=after[2])
            if self.seq >= MAX_TILES or self.queue.full():
                self.dropped += 1
                continue
            meta["seq"] = self.seq + 1
            try:
                self.queue.put_nowait((meta, patch.copy()))
            except Full:
                self.dropped += 1
                continue
            self.seq += 1
            if event == "pick":
                self.pick = (task, tile, self.seq, now)
            elif event == "read":
                self.after = (rec.hud, tile, self.seq, now)
            if self.seq == MAX_TILES:
                self.full = True

    def _write(self):
        try:
            with (self.folder / "manifest.jsonl").open("xb") as log:
                while True:
                    item = self.queue.get()
                    if item is None or _stopped(self.guard) or not self._active():
                        return
                    meta, bgr = item
                    out = BytesIO()
                    self.Image.fromarray(bgr[:, :, ::-1]).save(out, format="PNG", compress_level=1)
                    png = out.getvalue()
                    name = f"{meta['seq']:04d}.png"
                    line = (json.dumps(dict(meta, file=name, sha256=sha256(png).hexdigest()),
                                       separators=(",", ":")) + "\n").encode("ascii")
                    size = len(png) + len(line)
                    if self.bytes + size > MAX_BYTES:
                        self.full = True
                        return
                    with (self.folder / name).open("xb") as file:
                        file.write(png)
                    log.write(line)
                    log.flush()
                    self.bytes += size
                    self.tiles += 1
                    if self.closed and self.queue.empty():
                        return
        except Exception:
            self.errors += 1
            self.failed = True

    def close(self):
        if not self.closed:
            self.closed = True
            cls = self.board_read.BoardReadRecognition
            if cls.analyze is self.wrapper:
                cls.analyze = self.original
            try:
                self.queue.put_nowait(None)
            except Full:
                pass  # The writer exits on an empty queue after draining.
            self.writer.join(timeout=1.)
            self.reader = self.current = None
        return dict(enabled=True, tiles=self.tiles, bytes=self.bytes, errors=self.errors,
                    dropped=self.dropped + self.seq - self.tiles, limited=self.full,
                    pending=self.writer.is_alive(), path="board-evidence/manifest.jsonl")
