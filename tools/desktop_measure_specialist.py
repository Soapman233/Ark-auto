"""Measure only the local frozen model. No input controller, engine, OCR or network."""
from pathlib import Path
from time import perf_counter_ns
import json
import math
import sys
import hashlib

ROOT = Path(__file__).resolve().parents[1]


def measure(folder):
    sys.path.insert(0, str(folder / "tools"))
    from desktop_specialist import OfflineSpecialist
    path = folder / "client/data/lab/model.json"
    fixture = folder / "client/data/lab/economy-checks.json"
    if folder == ROOT:
        path = ROOT / "runs/desktop-lab/squad-10/model.json"
        fixture = ROOT / "client/data/squad-10-economy-checks.json"
    data = json.loads(fixture.read_text(encoding="utf8"))
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    if data["live"] or data["modelSha256"] != sha or len(data["cases"]) < 1:
        raise ValueError("offline packet mismatch")
    model = OfflineSpecialist()
    started = perf_counter_ns()
    model.select(path)
    load_ms = (perf_counter_ns() - started) / 1e6
    cases = data["cases"]
    timings = []
    for repeat in range(101):
        for c in cases:
            before = perf_counter_ns()
            pred = model.probe(c["style"], c["x"])
            elapsed = (perf_counter_ns() - before) / 1e6
            if pred["take"] != c["take"] or abs(pred["score"] - c["score"]) >= 1e-8:
                raise ValueError("scoring mismatch")
            if repeat:
                timings.append(elapsed)
    timings.sort()
    def quantile(p):
        return round(timings[math.ceil(p * len(timings)) - 1], 4)
    return dict(offline=True, packaged=folder != ROOT, sha256=sha, deviceInputs=0,
                scope="Python probe with existing vectors. Excludes process launch, perception, planning and control.",
                cases=len(cases), above=sum(c["take"] for c in cases), probes=len(timings),
                loadMs=round(load_ms, 3), p50Ms=quantile(.5), p95Ms=quantile(.95), p99Ms=quantile(.99))


if __name__ == "__main__":
    print(json.dumps(measure(Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ROOT), indent=2))
