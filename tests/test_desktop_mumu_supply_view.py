"""Read-only MuMu 道具补给 fixtures. --frames uses native OCR on local archives."""
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from time import perf_counter
from types import SimpleNamespace as NS
import unittest
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
KIT = APP / ".runtime/ark-full/ArkHarness"
sys.path[:0] = [str(APP/"tools"), str(KIT)]
import desktop_mumu_supply_view as view
import desktop_fastview as fast

NAMES = ("随身身份牌", "拟态物质", "伪装服", "乌萨斯呼吸器", "伪装服", "维式重锤")
IDS = tuple(f"chess_item_{key}_e_a" for key in ("1_04", "5_03", "4_03", "3_12", "4_03", "1_01"))


def check(snapshot, seconds, sold):
    assert set(snapshot) == {"title", "turn", "seconds", "canClick", "cards"}
    assert snapshot["title"] == "道具补给" and snapshot["turn"] == "other"
    assert snapshot["seconds"] == seconds and snapshot["canClick"] is False
    assert len(snapshot["cards"]) == 6
    for i, card in enumerate(snapshot["cards"]):
        assert set(card) == {"idx", "id", "name", "tier", "kind", "soldOut"}
        assert card["idx"] == i and card["soldOut"] is (i in sold)
        assert card["id"] == IDS[i] and card["name"] == NAMES[i]
        assert card["tier"] == int(IDS[i].split("_")[2])


class SupplyTests(unittest.TestCase):
    def setUp(self):
        self.labels = {166: "道具补给", 975: "正在决策…", 1207: "收起"}
        self.hits = {"Supply.Screen", "Bounty.MultiTaken0", "Bounty.MultiTaken3"}
        self.rois, self.names = {}, {}
        for i, label in enumerate(NAMES):
            dx, dy = i % 3 * 342, i // 3 * 297
            self.rois[f"Bounty.MultiName{i}"] = [277+dx, 127+dy, 180, 56]
            self.rois[f"Bounty.MultiTaken{i}"] = [281+dx, 185+dy, 148, 17]
            self.names[f"Bounty.MultiName{i}"] = label
        self.frame = NS(scene=lambda: "equipmentSelection", hit=self.hits.__contains__,
                        image=MagicMock(shape=(720, 1280, 3)), roi=self.rois.get, rows=self.rows)
        self.frame.image.dtype.name = "uint8"
        self.reader = NS(shop_names={s: [("item", key, dict(tier=int(key.split("_")[2])))]
                                     for s, key in zip(NAMES, IDS)})

    def rows(self, key, roi=None):
        text = self.names[key] if roi is None else self.labels.get(roi[0])
        return [NS(text=text, box=roi or self.rois[key], score=.99)] if text else []

    def read(self, seconds=15):
        # These fixtures exercise contracts without NumPy, assets or a game client.
        # --frames below runs both native readers and the actual pixel checks.
        with patch.object(view, "seconds", return_value=seconds), patch.object(view, "_matches_surface", return_value=True):
            return view.observe(self.frame, self.reader)

    def test_read_only_duplicate_names_and_gray_cards(self):
        check(self.read(), 15, {0, 3})
        self.hits.update(("Bounty.MultiTaken1", "Bounty.MultiTaken2"))
        self.assertIsNone(self.read())

    def test_other_turn_is_required_and_can_never_arm_input(self):
        for key in ("Bounty.MultiTurn", "Recovery.Notice", "Scene.Obstruction", "Result.EndPanel"):
            with self.subTest(key=key), patch.object(self.frame, "hit", lambda k: k in self.hits or k == key):
                self.assertIsNone(self.read())
        for x, text in ((166, "机密商店"), (166, "战术决策"), (975, "当前轮到你决策"),
                        (975, "正在决策中"), (975, ""), (1207, "展开")):
            with self.subTest(x=x, text=text), patch.dict(self.labels, {x: text}):
                self.assertIsNone(self.read())
        for n in (0, True, 1.0, None, -1, 31):
            self.assertIsNone(self.read(n))

    def test_reject_invalid_or_ambiguous_items_and_wrong_geometry(self):
        for i in range(6):
            with patch.dict(self.names, {f"Bounty.MultiName{i}": ""}):
                self.assertIsNone(self.read())
            with patch.dict(self.rois, {f"Bounty.MultiTaken{i}": [281, 185, 1, 1]}):
                self.assertIsNone(self.read())
        entry = self.reader.shop_names[NAMES[1]][0]
        for candidates in ([], [entry, entry], [("item", "", dict(tier=5))],
                           [("item", "gold", dict(isGolden=True, tier=1))],
                           [("item", "bad", dict(tier=True))], [("chess", "bad", dict(tier=1))]):
            with patch.dict(self.reader.shop_names, {NAMES[1]: candidates}):
                self.assertIsNone(self.read())


def session(**kw):
    mode, band = view.STANDARD, "band_bonus"
    return NS(a=NS(multi=True), guard=NS(check=lambda: None, pc=False), log=lambda row: None,
              req=dict(device="adb", mode="joint", token="127.0.0.1:16384", modeId=mode,
                       session="offline", commander=band, start="jointBriefing"),
              state=NS(game=0, round=2, stage_id="act3autochess_m01", mode_id=mode, band_id=band,
                       pending_action=None, reconnecting=False),
              gd=NS(mode=dict(spRounds=[3, 9])), _ready_attempt=(0, 2), _desktop_verified_ready=(0, mode, 2),
              facts=dict(multi=True, screen="equipmentSelection"),
              report=NS(standard_wait=True, doc=dict(waitingBriefing=False, modeId=mode,
                       device="adb", mode="joint",
                       commander=band, start="jointBriefing", session="offline")), **kw)


def stop(live):
    try:
        view.handoff(live)
    except RuntimeError as exc:
        return dict(screen="equipmentSelection", decision="stop", error=str(exc))
    raise AssertionError("The diagnostic handoff did not stop the engine")


class HandoffEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.state = dict(config=dict(modeId=view.STANDARD), match=dict(round=None), equipmentOffers=[])

    def test_covered_hud_or_partial_ocr_allows_one_observation_without_turn_claim(self):
        for items in ([], [dict(idx=0, id="fixture")]):
            live = session()
            with patch.object(fast, "_supply_frame", return_value=dict(
                    state=dict(self.state, equipmentOffers=items), peerSupply=None, mumuSupplyTitle="道具补给")):
                row = stop(live)
            self.assertEqual(row["error"], view.HANDOFF)
            self.assertTrue(view.take_observation(live, row).fresh())
            self.assertIsNone(view.take_observation(live, row))

    def test_wrong_screen_mode_map_or_round_never_issues_proof(self):
        for data in (None, {}, dict(self.state, config=None), dict(self.state, config=dict(modeId="other")),
                     dict(self.state, match=dict(stageId="other")), dict(self.state, match=dict(round=3)),
                     dict(self.state, match=dict(round=2.0)), dict(self.state, match=None),
                     dict(self.state, equipmentOffers=None), dict(self.state, equipmentOffers=False),
                     dict(config=dict(modeId=view.STANDARD), match={})):
            with self.subTest(data=data), patch.object(fast, "_supply_frame", return_value=dict(
                    state=data, mumuSupplyTitle="道具补给")):
                live = session()
                self.assertIsNone(view.take_observation(live, stop(live)))

    def test_identity_conflicts_during_read_and_before_stop(self):
        for when in ("read", "stop"):
            for attr, value in (("game",1), ("round",3), ("band_id","different"), ("reconnecting",True),
                                ("stage_id","other"), ("mode_id","other"), ("pending_action",{})):
                live = session()
                def read(_):
                    if when == "read":
                        setattr(live.state, attr, value)
                    return dict(state=self.state, mumuSupplyTitle="道具补给")
                with self.subTest(when=when, attr=attr), patch.object(fast, "_supply_frame", side_effect=read):
                    row = stop(live)
                    if when == "stop":
                        setattr(live.state, attr, value)
                    self.assertIsNone(view.take_observation(live, row))

    def test_no_evidence_on_conflict_slow_ocr_or_failed_second_attempt(self):
        live = session()
        live.state.reconnecting = True
        with patch.object(fast, "_supply_frame") as read:
            self.assertIsNone(view.take_observation(live, stop(live)))
            read.assert_not_called()
        live.state.reconnecting = False
        with patch.object(fast, "_supply_frame", return_value=dict(state=self.state, mumuSupplyTitle="道具补给")), \
                patch.object(view, "perf_counter", side_effect=[0,2]):
            self.assertIsNone(view.take_observation(live, stop(live)))
        with patch.object(fast, "_supply_frame", side_effect=[
                dict(state=self.state, mumuSupplyTitle="道具补给"), ValueError("OCR")]):
            stop(live)
            self.assertIsNone(view.take_observation(live, stop(live)))

    def test_session_or_device_changed_after_scan(self):
        for key, value in (("session","other"), ("token","127.0.0.1:16416"), ("start","attach"),
                           ("commander","other"), ("modeId",None)):
            with self.subTest(key=key), patch.object(fast, "_supply_frame", return_value=dict(
                    state=self.state, mumuSupplyTitle="道具补给")):
                live = session()
                row = stop(live)
                live.req[key] = value
                self.assertIsNone(view.take_observation(live, row))


def attached(first=1, after=2, **kw):
    live = session(**kw)
    del live.req["start"]
    live.req.update(round=first, stageId=view.STAGE, style="leithanien")
    live._verified_band = live.state.band_id
    live.style = dict(id=live.req["style"])
    live.report.standard_wait = False
    live.report.doc = {k: live.req[k] for k in ("session", "style", "mode", "device")}
    live.gd = NS(mode=dict(spRounds=[3, 9]))
    live.facts.update(screen="preparation", start="current")
    live.state.round = first
    view.bind_attachment(live)
    live.state.round = after
    live._ready_attempt = (0, after)
    live._desktop_verified_ready = (0, view.STANDARD, after)
    live.facts["screen"] = "equipmentSelection"
    return live


class AttachedObservationTests(unittest.TestCase):
    frame = dict(mumuSupplyTitle="道具补给",
                 state=dict(config=dict(modeId=view.STANDARD), match=dict(round=None), equipmentOffers=[]))

    def test_attachment_consumed_once_even_if_stop_log_cleared_ready(self):
        for first, after in ((1, 2), (2, 2), (3, 8), (8, 8)):
            live = attached(first, after)
            with patch.object(fast, "_supply_frame", return_value=self.frame):
                row = stop(live)
            live._desktop_verified_ready = None
            observed = view.take_observation(live, row)
            self.assertEqual((observed.attached.first, observed.key[1]), (first, after))
            self.assertIsNone(view.take_observation(live, row))

    def test_no_ready_or_unsupported_schedule_cannot_issue_receipt(self):
        for rnd, schedule in ((2, []), (8, [3]), (3, [4]), (9, [10]), (1, [2])):
            live = attached(after=rnd)
            live.gd.mode["spRounds"] = schedule
            with patch.object(fast, "_supply_frame", return_value=self.frame):
                self.assertIsNone(view.take_observation(live, stop(live)))
        for name in ("_ready_attempt", "_desktop_verified_ready", "_supply_attached"):
            live = attached()
            def read(_):
                setattr(live, name, None)
                return self.frame
            with patch.object(fast, "_supply_frame", side_effect=read):
                self.assertIsNone(view.take_observation(live, stop(live)))

    def test_attachment_changed_between_observation_and_stop(self):
        for invalidate in (lambda x: x.req.update(token="127.0.0.1:16416"),
                           lambda x: x.req.update(stageId="different"),
                           lambda x: x.req.update(captureAfterSupply=True),
                           lambda x: x.report.doc.update(commander="different"),
                           lambda x: x.report.doc.update(squad10Enabled=True),
                           lambda x: x.report.doc.update(session="different"),
                           lambda x: setattr(x, "_supply_attached", attached()._supply_attached)):
            live = attached()
            with patch.object(fast, "_supply_frame", return_value=self.frame):
                row = stop(live)
            invalidate(live)
            self.assertIsNone(view.take_observation(live, row))


def frames():
    if not __debug__ or Path(view.__file__).resolve().parent != APP/"tools":
        raise RuntimeError("Run the selected observer with assertions enabled")
    out = Path(os.environ.get("ARK_EVIDENCE_OUTPUT", ROOT/"runs/desktop/assessment059")).resolve()/"mumu-supply"
    os.environ["PATH"] = str(KIT/"runtime") + os.pathsep + os.environ["PATH"]
    os.chdir(KIT)
    from desktop_probe import decode_frame
    from desktop_fastview import _supply_frame
    from harness.screen.native import Frame, OfflineController
    from harness.screen.session import SessionRecognizers, run, task_recognition
    from harness.screen.device.hud import read_json
    from harness.screen.read import CATALOG, Reader
    from maa.define import LoggingLevelEnum
    from maa.resource import Resource
    from maa.tasker import Tasker

    class Passive(OfflineController):
        inputs = 0

        def refuse(self, *_):
            self.inputs += 1
            return False

        click = touch_down = touch_move = touch_up = swipe = press_key = refuse

    class Scan:
        result = error = None
        calls = 0

        def analyze(self, context, argv):
            self.calls += 1
            try:
                frame = Frame(context, argv.image)
                started = perf_counter()
                self.result = view.observe(frame, reader)
                self.elapsed = round((perf_counter()-started)*1000)
                if self.result:
                    # Deliberate ColorMatch polarity conflicts on both gray and dark cards.
                    for target in ("Bounty.MultiTaken0", "Bounty.MultiTaken2"):
                        hit = frame.hit
                        with patch.object(frame, "hit", lambda key: not hit(key) if key == target else hit(key)):
                            assert view.observe(frame, reader) is None
            except Exception as exc:
                self.error = exc
            return (0, 0, 1, 1)

    trial = ROOT/".runtime/trial10"
    sources = [trial/f"joint034-{key}.png" for key in ("r3", "pick")]
    negatives = [trial/f"joint034-{key}.png" for key in ("9check", "pick2", "11a")]
    negatives += [ROOT/".runtime/court-mumu-01/1797769468396.png",
                  ROOT/".runtime/ark-full/ArkHarness/logs/live/alpha-ark/maa/on_error/2026.12.21-22.39.36.979942_DeviceCache.png"]
    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    Tasker.set_log_dir("")
    Tasker.set_save_draw(False)
    Tasker.set_save_on_error(False)
    controller = Passive(decode_frame(sources[0]))
    assert controller.set_screenshot_use_raw_size(True) and controller.post_connection().wait().succeeded
    resources = Resource()
    assert resources.use_cpu() and resources.post_bundle(KIT/"resource").wait().succeeded
    tasker = Tasker()
    assert tasker.bind(resources, controller)
    tasker.screen_recognizers = SessionRecognizers(resources)
    reader = Reader(CATALOG, read_json(KIT/"calib/slots.json"))
    reader.mode_id_hint = "mode_multi_funny"
    reader.stage_hint = "act3autochess_m01"
    name = "Desktop.ReadMuMuSupply"
    node = dict(recognition="Custom", custom_recognition="ArkNavigation", custom_recognition_param=name,
                action="DoNothing", pre_delay=0, post_delay=0, next=[])

    def scan(image):
        controller.image = image
        callback = Scan()
        with task_recognition(tasker, "ArkNavigation", callback):
            assert run(tasker, name, {name: node}).finished(name)
        if callback.error:
            raise callback.error
        assert callback.calls == 1
        return callback

    observations, times, confirmed, partial = [], [], 0, 0
    for file, timer, sold in zip(sources, (20, 15), (set(), {0, 3})):
        image = decode_frame(file)
        callback = scan(image)
        check(callback.result, timer, sold)
        # Verify the same image at the worker's actual second-read boundary.
        retry = _supply_frame(NS(tasker=tasker,reader=reader,guard=NS(pc=False)))
        assert retry["state"]["equipmentOffers"] == [] and not retry["grid"]
        assert retry["mumuSupplyTitle"] == "道具补给"
        assert retry["peerSupply"] == callback.result
        live = session(tasker=tasker, reader=reader)
        row = stop(live)
        assert row["error"].startswith("道具补给由队友决策中") and view.take_observation(live, row).fresh()
        # The two original images are peer turns. Only the attach/ready context is synthetic.
        resumed = attached(tasker=tasker, reader=reader)
        receipt = stop(resumed)
        assert receipt["error"] == row["error"]
        assert view.take_observation(resumed, receipt).attached.first == 1
        assert view.take_observation(resumed, receipt) is None
        confirmed += 1
        observations.append(callback.result)
        times.append(callback.elapsed)
        for y, x, h, w in ((20, 166, 65, 183), (42, 975, 31, 107), (20, 1130, 60, 75),
                           (109, 184, 84, 86), (424, 961, 56, 180), (185, 281, 17, 148)):
            hidden = image.copy()
            hidden[y:y+h, x:x+w] = 0
            assert scan(hidden).result is None, (file.name, y, x)
            if (y, x) == (424, 961):  # One unreadable name on the original six-card page.
                row = stop(live)
                assert row["error"] == view.HANDOFF and view.take_observation(live, row).fresh()
                partial += 1
    for file in negatives:
        assert scan(decode_frame(file, pc=file == negatives[-1])).result is None, file.name
        if file == negatives[-1]:  # PC 机密商店 also hits the native Supply.Screen node.
            live = session(tasker=tasker, reader=reader)
            assert view.take_observation(live, stop(live)) is None
    assert controller.inputs == 0
    report = dict(offline=True, verifiedLive=False, deviceInputs=controller.inputs, canClick=False,
                  observations=observations, observedMs=times, rejectedFrames=len(negatives),
                  confirmedHandoffs=confirmed, partialOcrHandoffs=partial, simulatedAttachHandoffs=confirmed,
                  rejectedOcclusions=12, rejectedPolarityConflicts=4,
                  sourceHashes={f.name: sha256(f.read_bytes()).hexdigest() for f in sources+negatives})
    out.mkdir(parents=True, exist_ok=True)
    label = "source" if APP == ROOT else "bundle"
    (out/(label+".json")).write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n", encoding="utf8")
    print("PASS", label, "MuMu equipment draft, observed 2 peer turns, inputs 0", times)


if __name__ == "__main__":
    if sys.argv[1:] == ["--frames"]:
        frames()
    else:
        unittest.main()
