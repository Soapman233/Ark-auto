"""Capture/review contract using only disposable files and an in-memory source."""
from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
from shutil import copyfile
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path.insert(0, str(APP / "tools"))
import desktop_supply_capture as capture
import desktop_supply_review as review

SID, OTHER = "a" * 32, "b" * 32
HANDOFF = "20260101-130000-aabbcc"
WINDOW = b"mCurrentFocus=Window{abc u0 com.hypergryph.arknights/main}"


class Clock:
    t = 0.
    stopped = False

    def __call__(self):
        return self.t

    def wait(self, duration):
        self.t += duration

    def is_set(self):
        return self.stopped


class SupplyProvenance(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        bind = stack.enter_context
        self.root = Path(bind(TemporaryDirectory())).resolve()
        bind(patch.object(review, "ROOT", self.root))
        bind(patch.object(capture, "stamp", return_value=None))
        bind(patch.object(capture, "LocalReader", side_effect=AssertionError("device access")))
        bind(patch.object(capture, "validated_size", return_value=(1280, 720)))
        bind(patch.object(review, "checked_pixels", return_value=b"pixels"))
        self.reader = bind(patch.object(review, "offline_reader", side_effect=AssertionError("unexpected OCR")))

    def record(self, sid=SID, frames=(b"A", b"A", b"B"), *, session=None, abort=False, root=None):
        folder = (root or self.root) / "runs/desktop/supply-samples" / sid
        folder.mkdir(parents=True)
        clock = Clock()
        queue = iter(frames)
        def source(command):
            if command == capture.FOCUS:
                return WINDOW
            self.assertEqual(command, capture.FRAME)
            if abort and clock.t >= .5:
                clock.stopped = True
            return next(queue)
        def progress(status):
            if status["reads"] == len(frames):
                clock.stopped = True
        result = capture.collect(folder, None, source, clock, progress, clock=clock,
                                 guard=(lambda: None) if session else None, handoff_session=session)
        self.assertEqual(result, json.loads((folder / "sample.json").read_bytes()))
        self.assertEqual((result["deviceInputs"], result["verifiedLive"]), (0, False))
        return folder

    def reject(self, folder):
        sid = folder.name
        self.assertFalse(next(x for x in review.listing()["samples"] if x["id"] == sid)["valid"])
        digest = sha256((folder / "frame-000.png").read_bytes()).hexdigest()
        for check in (lambda: review.manifest(sid), lambda: review.preview(sid, "frame-000.png", digest),
                      lambda: review.analyze(sid), lambda: review.import_session(str(folder / "sample.json"))):
            with self.assertRaises(review.Invalid):
                check()
        self.reader.assert_not_called()

    def test_manual_session_round_trip_and_repeat_indices(self):
        folder = self.record()
        _, info, rows = review.manifest(SID)
        self.assertEqual((info["reads"], info["saved"], info["partial"]), (3, 2, False))
        self.assertEqual([r["index"] for r in rows], [1, 3])
        self.assertTrue(all("captureTag" not in r for r in rows))
        self.assertNotIn("provenance", info)
        self.assertEqual(review.preview(SID, rows[1]["file"], rows[1]["sha256"])["manifestSha"], info["manifestSha"])
        self.reader.side_effect = None
        self.reader.return_value = lambda _: dict(phase="unknown", label="待核对", seconds=None, taken=[], promptHint=False)
        full = review.analyze(SID, manifest_sha=info["manifestSha"])
        self.assertEqual((full["reviewed"], full["scanMode"]), (2, "all"))
        other = self.root / "portable"
        other.mkdir()
        with patch.object(review, "ROOT", other):
            src = str(folder / "sample.json")
            self.assertTrue(review.import_session(src)["imported"])
            self.assertFalse(review.import_session(src)["imported"])
            self.assertEqual(review.manifest(SID)[1:], (info, rows))

    def test_replacing_timeline_and_images_or_copying_entire_folder_to_another_id(self):
        first = self.record()
        second = self.record(OTHER, (b"B", b"B", b"A"))
        for name in ("frames.jsonl", "frame-000.png", "frame-001.png"):
            copyfile(second / name, first / name)
        self.reject(first)
        copyfile(second / "sample.json", first / "sample.json")
        self.reject(first)
        self.assertEqual(review.manifest(OTHER)[1]["saved"], 2)

    def test_same_capture_reordered_with_correct_image_hashes_and_valid_timing(self):
        folder = self.record()
        for i, data in enumerate((b"B", b"A")):
            (folder / f"frame-{i:03d}.png").write_bytes(data)
        events = folder / "frames.jsonl"
        lines = [json.loads(line) for line in events.read_bytes().splitlines()]
        for row in lines:
            row["sha256"] = sha256((folder / row["file"]).read_bytes()).hexdigest()
        events.write_bytes(b"".join((json.dumps(row)+"\n").encode() for row in lines))
        self.reject(folder)

    def test_handoff_tied_to_sample_without_parent_identifier_in_export(self):
        folder = self.record(session=HANDOFF)
        summary = folder / "sample.json"
        blob = (folder / "frames.jsonl").read_bytes()
        self.assertNotIn(HANDOFF.encode(), summary.read_bytes() + blob)
        details = json.loads(summary.read_bytes())
        self.assertTrue(review.manifest(SID)[1]["saved"])
        for handoff in (None, HANDOFF[:-1]+"0"):
            other = self.record(session=handoff, root=self.root / (handoff or "manual"))
            proof = json.loads((other / "sample.json").read_bytes())["provenance"]
            details["provenance"]["handoffSha256"] = proof["handoffSha256"]
            summary.write_text(json.dumps(details), encoding="utf8")
            self.reject(folder)

    def test_a_duplicate_read_is_bound_even_if_the_timeline_hash_is_recomputed(self):
        folder = self.record()
        events = folder / "frames.jsonl"
        lines = [json.loads(line) for line in events.read_bytes().splitlines()]
        lines[1]["captureTag"] = capture.capture_tag(OTHER, None)
        events.write_bytes(b"".join((json.dumps(row)+"\n").encode() for row in lines))
        summary = folder / "sample.json"
        info = json.loads(summary.read_bytes())
        info["provenance"]["timelineSha256"] = sha256(events.read_bytes()).hexdigest()
        summary.write_text(json.dumps(info), encoding="utf8")
        self.reject(folder)

    def test_one_sided_downgrade_or_malformed_binding_is_invalid(self):
        folder = self.record()
        summary = folder / "sample.json"
        info = json.loads(summary.read_bytes())
        proof = info["provenance"]
        for value in (None, {}, dict(proof, version=True), dict(proof, version=2),
                      dict(proof, handoffSha256="bad"), dict(proof, extra=True)):
            summary.write_text(json.dumps(dict(info, provenance=value)), encoding="utf8")
            self.reject(folder)
        info.pop("provenance")
        summary.write_text(json.dumps(info), encoding="utf8")
        self.reject(folder)

    def test_cancel_during_repeat_preserves_only_committed_reads(self):
        folder = self.record(abort=True)
        _, info, rows = review.manifest(SID)
        self.assertEqual((info["reads"], info["saved"], info["partial"]), (2, 1, True))
        self.assertEqual([r["index"] for r in rows], [1])
        summary = json.loads((folder / "sample.json").read_bytes())
        self.assertEqual(summary["recorded"], 1)
        self.assertEqual(summary["provenance"]["timelineSha256"], sha256((folder / "frames.jsonl").read_bytes()).hexdigest())

    def test_legacy_unbound_samples_and_discarded_last_read_remain_readable(self):
        folder = self.record()
        summary, events = folder / "sample.json", folder / "frames.jsonl"
        info = json.loads(summary.read_bytes())
        info.pop("provenance")
        lines = [json.loads(line) for line in events.read_bytes().splitlines()]
        for row in lines:
            del row["captureTag"]
        events.write_bytes(b"".join((json.dumps(row)+"\r\n").encode() for row in lines))
        for partial in (False, True):
            if partial:
                info.pop("recorded")
                info["reads"] += 1
            summary.write_text(json.dumps(info), encoding="utf8")
            _, status, rows = review.manifest(SID)
            self.assertEqual((status["partial"], len(rows)), (partial, 2))

    def test_no_handoff_claim_without_a_guard(self):
        with self.assertRaises(ValueError):
            capture.collect(self.root, None, None, None, None, handoff_session=HANDOFF)

    def test_entrypoint_binds_the_approved_handoff_and_keeps_manual_mode_separate(self):
        for sid, session in ((SID, HANDOFF), (OTHER, None)):
            clock, output = Clock(), []
            argv = ["capture", sid] + (["--handoff", session] if session else [])
            def emit(row):
                output.append(row)
                if row.get("reads"):
                    clock.stopped = True
            def source(command):
                self.assertIn(command, (capture.FOCUS, capture.FRAME))
                return WINDOW if command == capture.FOCUS else b"A"
            def approve(read):
                self.assertEqual(output, [dict(awaitingPermit=True, session=session, sample=sid)] if session else [])
                return clock
            with (patch.object(sys, "argv", argv), patch.object(capture, "ROOT", self.root),
                  patch("desktop_control.claim"), patch.object(capture, "confirmation", side_effect=approve),
                  patch.object(capture, "emit", side_effect=emit), patch.object(capture, "LocalReader", return_value=source),
                  patch.object(capture, "handoff_check", return_value=lambda: None) as guard):
                capture.main()
            self.assertEqual(guard.call_count, int(session is not None))
            folder, info, _ = review.manifest(sid)
            self.assertEqual(info["saved"], 1)
            self.assertEqual(output[-1], json.loads((folder / "sample.json").read_bytes()))
            self.assertEqual(output[-1]["provenance"]["handoffSha256"] is None, session is None)


if __name__ == "__main__":
    unittest.main()
