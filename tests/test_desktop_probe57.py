"""One new process per archived image, just like the WPF read button."""
from hashlib import sha256
from pathlib import Path
import json
import os
import statistics
import subprocess
import sys
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
KIT = APP/".runtime/ark-full/ArkHarness"
REFERENCE = ROOT/"dist/ArkAuto-Joint056-Alliance13-win-x64"
EVIDENCE = Path(os.environ.get("ARK_EVIDENCE_OUTPUT", ROOT/"runs/desktop/assessment057"))/"probe"


def samples():
    old = json.loads((ROOT/"runs/desktop/assessment056/scan/bundle.json").read_bytes())
    for item in old["samples"]:
        pc = item["device"] == "pc"
        directory = ROOT/(".runtime/ark-full/ArkHarness/logs/live/alpha-ark/maa/on_error" if pc else ".runtime/trial10")
        path = directory/item["file"]
        assert path.parent == directory and sha256(path.read_bytes()).hexdigest() == item["sha256"]
        yield path, pc


def one(index):
    path, pc = list(samples())[index]
    sys.path[:0] = [str(APP/"tools"), str(KIT)]
    import desktop_probe
    assert desktop_probe.ROOT == APP
    # CLI --image never enters a device path. Make accidental device calls hard failures.
    def reject(*args, **kwargs):
        raise AssertionError("Device access in still-image replay")
    desktop_probe.devices = desktop_probe.pc_screenshot = desktop_probe.adb_screenshot = reject
    sys.argv = [str(APP/"tools/desktop_probe.py"), "--image", str(path)]
    if pc:
        sys.argv.append("--pc-image")
    result = desktop_probe.main()
    assert result["ok"] and result["source"] == "image" and result["ready"] is False
    print(json.dumps(dict(file=path.name, pc=pc, result=result, cpuMs=round(time.process_time()*1000, 2)),
                     ensure_ascii=False), flush=True)


def compare(rows, before):
    if len(rows) != 12 or len(rows) != len(before) or len({r["file"] for r in rows}) != len(rows):
        raise ValueError("Missing captures")
    for a, b in zip(rows, before):
        if any(a[k] != b[k] for k in ("file", "pc", "result")):
            raise ValueError("Different reading on " + a["file"])


def record(prior):
    if not __debug__ or prior and APP != REFERENCE:
        raise RuntimeError("Unexpected baseline")
    EVIDENCE.mkdir(exist_ok=True, parents=True)
    rows = []
    for i, (image, _) in enumerate(samples()):
        start = time.perf_counter()
        p = subprocess.run([str(KIT/"runtime/python.exe"), "-I", "-B", "-X", "utf8", __file__, "--one", str(i)],
                           cwd=APP, text=True, encoding="utf8", stdout=subprocess.PIPE, timeout=35, check=True)
        row = json.loads(p.stdout.strip().splitlines()[-1])
        row["elapsedMs"] = round((time.perf_counter() - start)*1000, 2)
        assert row["file"] == image.name
        rows.append(row)
        print(i, row["result"]["scene"], row["cpuMs"], row["elapsedMs"], flush=True)
    if not prior:
        base = json.loads((EVIDENCE/"prior.json").read_bytes())
        assert base["module"] == sha256((REFERENCE/"tools/desktop_probe.py").read_bytes()).hexdigest()
        compare(rows, base["rows"])
    doc = dict(offline=True, verifiedLive=False, deviceInputs=0, matched=0 if prior else len(rows),
               module=sha256((APP/"tools/desktop_probe.py").read_bytes()).hexdigest(),
               medianMs={k: round(statistics.median(r[k] for r in rows), 2) for k in ("cpuMs","elapsedMs")},
               cpuTotalMs=round(sum(r["cpuMs"] for r in rows),2), rows=rows)
    label = "prior" if prior else "source" if APP == ROOT else "bundle"
    (EVIDENCE/(label+".json")).write_text(json.dumps(doc,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    print(label, doc["medianMs"], doc["cpuTotalMs"])


class ProbeTests(unittest.TestCase):
    def test_identity_and_full_result_required(self):
        rows = [dict(file=str(i), pc=i<6, result={"owned": ["a"]}) for i in range(12)]
        compare(rows, rows)
        for change in (dict(file="1"), dict(pc=False), dict(result={"owned": ["b"]})):
            self.assertRaises(ValueError, compare, [dict(rows[0], **change), *rows[1:]], rows)
        self.assertRaises(ValueError, compare, rows[:-1], rows)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--one"]:
        one(int(sys.argv[2]))
    elif sys.argv[1:] in (["--prior"], ["--record"]):
        record("--prior" in sys.argv)
    else:
        unittest.main()
