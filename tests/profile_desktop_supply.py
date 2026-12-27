"""Profile the two PC six-card readers offline, with the default Maa provider.

Run with the local ArkHarness runtime and -B -X utf8. Requires the archived
PC frame and solo button fixture from test_desktop_supply_confirm. They stay
local even when ARK_DESKTOP_REPLAY_ROOT points at an extracted application.
The same image is read twice before a synthetic confirmation. The displayed
clock stays frozen. No policy, device input, live clock or receipts are tested.
"""
import hashlib
import json
import os
from pathlib import Path
import statistics
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
KIT = APP / ".runtime/ark-full/ArkHarness"
OUT = ROOT / "runs/desktop/assessment058/perf-review"
STEPS = ("read", "pick", "confirm")
SLOT = 2
PAIRS = 6


def summarize(samples):
    def describe(values):
        return dict(median=round(statistics.median(values), 2), mean=round(statistics.mean(values), 2))

    return {phase: {metric: describe([s[phase][metric] for s in samples])
                    for metric in ("wallMs", "cpuMs")} for phase in (*STEPS, "total")}


def main():
    if not __debug__:
        raise RuntimeError("Run without -O to check each observation")
    sys.path[:0] = [str(APP/"tools"), str(ROOT/"tests"), str(KIT)]
    os.environ.update(PATH=str(KIT/"runtime") + os.pathsep + os.environ["PATH"],
                      OMP_NUM_THREADS="2", MKL_NUM_THREADS="2", OPENBLAS_NUM_THREADS="1",
                      OMP_WAIT_POLICY="PASSIVE", KMP_BLOCKTIME="0", OPENCV_FOR_THREADS_NUM="1")
    os.chdir(KIT)
    from harness.screen.device.hud import merge, read_json
    from harness.screen.native import Frame, OfflineController
    from harness.screen.read import CATALOG, Reader
    from harness.screen.session import SessionRecognizers, task_recognition, run
    from maa.define import LoggingLevelEnum
    from maa.resource import Resource
    from maa.tasker import Tasker
    from desktop_probe import decode_frame
    import desktop_supply_confirm as confirm
    import desktop_supply_view as grid
    import ladder_vision
    from test_desktop_supply_confirm import SINGLE, synthetic
    from test_desktop_supply_view import FILE, EXPECTED

    for module in (grid, confirm, ladder_vision):
        assert Path(module.__file__).resolve().is_relative_to(APP/"tools")
    ladder_vision.install()
    first = decode_frame(FILE, True)
    images = (first, first, synthetic(first, SLOT))
    controller = OfflineController(first)
    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    Tasker.set_log_dir("")
    Tasker.set_save_draw(False)
    Tasker.set_save_on_error(False)
    assert controller.set_screenshot_use_raw_size(True) and controller.post_connection().wait().succeeded
    resources = Resource()  # PC default, no provider override
    for folder in ("resource", "resource_pc", "resource_pc_keys"):
        assert resources.post_bundle(KIT/folder).wait().succeeded
    tasker = Tasker()
    assert tasker.bind(resources, controller)
    tasker.screen_recognizers = SessionRecognizers(resources)
    slots = merge(read_json(KIT/"calib/slots.json"), read_json(KIT/"calib/pc/slots.json"))
    reader = Reader(CATALOG, slots)
    # Last archived round was 10. The grid alone may not expose round and stage.
    reader.mode_id_hint = "mode_multi_abyss"
    reader.stage_hint = "act3autochess_m06"
    reader.shop_level_hint = 5

    class CountedFrame(Frame):
        def rows(self, name, **options):
            if name.startswith("Bounty.MultiName") and (options.get("roi") or [])[2:] == [157, 37]:
                self.name_reads.append(int(name[-1]))
            return super().rows(name, **options)

    def measure(context, method):
        names, evidence, timings = [], {}, {}
        for phase, image in zip(STEPS, images):
            selected = SLOT if phase != "read" else None
            target = SLOT if phase == "confirm" else None
            start = time.perf_counter_ns()
            cpu = time.process_time_ns()
            frame = CountedFrame(context, image)
            frame.name_reads = []
            if method == "observe":
                page, boxes, button = confirm.observe(frame, reader, target, names=names, selected=selected)
            else:
                boxes = []
                page = grid.read_grid(frame, reader, boxes=boxes)
                button = confirm.no_confirm(frame) if target is None else confirm.confirm_box(frame, target)
            state = reader.read(frame) if phase == "read" else None
            seconds = grid.read_seconds(frame)
            spent = time.process_time_ns() - cpu
            elapsed = time.perf_counter_ns() - start
            timings[phase] = dict(wallMs=elapsed/1e6, cpuMs=spent/1e6, cardReads=frame.name_reads)
            assert page == EXPECTED and len(boxes) == 6 and seconds == 28, (method, phase)
            assert (button is True if target is None else button and len(button) == 4)
            expected_reads = [SLOT] if method == "observe" and selected is not None else list(range(6))
            assert frame.name_reads == expected_reads, (method, phase, frame.name_reads)
            if phase == "read":
                assert state["equipmentOffers"] == [] and state["config"]["modeId"] == reader.mode_id_hint
                assert state["match"]["round"] in (None, 11)
                assert state["match"]["stageId"] in (None, reader.stage_hint)
            evidence[phase] = dict(page=page, boxes=boxes, button=button, seconds=seconds, state=state)
        timings["total"] = {key: sum(timings[p][key] for p in STEPS) for key in ("wallMs", "cpuMs")}
        return evidence, timings

    class Probe:
        error = None
        pairs = []
        reference = None

        def analyze(self, context, args):
            try:
                # One complete unmeasured pair to load every OCR path.
                methods = ("full", "observe")
                for index in range(-1, PAIRS):
                    order = methods if index % 2 == 0 else methods[::-1]
                    pair = dict(order=order)
                    for method in order:
                        evidence, pair[method] = measure(context, method)
                        if self.reference is None:
                            self.reference = evidence
                        assert evidence == self.reference, (method, index, "observation mismatch")
                    if index >= 0:
                        self.pairs.append(pair)
            except Exception as exc:
                self.error = exc
            return (0, 0, 1, 1)

    probe = Probe()
    label = "Test.OfflineSupplyProfile"
    with task_recognition(tasker, "ArkNavigation", probe):
        job = run(tasker, label, {label: dict(recognition="Custom", custom_recognition="ArkNavigation",
                  custom_recognition_param=label, action="DoNothing", pre_delay=0, post_delay=0)})
    if probe.error:
        raise probe.error
    assert job.succeeded and len(probe.pairs) == PAIRS
    summary = {method: summarize([pair[method] for pair in probe.pairs]) for method in ("full", "observe")}
    source = "source" if APP == ROOT else "bundle"
    report = dict(offline=True, verifiedLive=False, deviceInputs=0, provider="default", source=source,
                  syntheticConfirmation=True, realGridFrames=1, clockProgression=False, selected=SLOT,
                  sha256=[hashlib.sha256(path.read_bytes()).hexdigest() for path in (FILE, SINGLE)],
                  identical=True, reference=probe.reference, pairs=probe.pairs, summary=summary)
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"supply-profile-{source}.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n", encoding="utf8")
    print(path)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
