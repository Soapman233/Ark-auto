"""Fit a small PC timer classifier from a private, fixed 1 Hz development archive."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import desktop_pc_clock as clock

ARCHIVE = Path(__file__).resolve().parents[1]/"runs/vision/joint077/44208031153"
INDEX = "7db4577bbd1eec3b748125594b01f840b48a5ab698ad36bb8a399dbce810c243"
# First and last frame, then the zero point agreed by the neighbouring
# digits and tick cadence. These are weak training labels, never test truth.
WINDOWS = (
    (136,145,188), (180,208,235), (267,312,327), (359,433,444), (531,604,615),
    (692,753,781), (839,923,934), (995,1079,1090), (1172,1276,1289), (1376,1478,1489),
    (1604,1709,1720), (1843,1944,1955), (2067,2194,2205), (2285,2454,2465), (2545,2734,2745),
)


def fit(samples):
    import numpy as np
    rows = []
    for value in range(clock.FIRST,clock.LAST+1):
        values = samples.get(value,[])
        if values:
            descriptor = np.median(np.stack(values),axis=0).astype("uint8")
        else:
            descriptor = np.zeros((2,clock.CELLS),"uint8")
        rows.append(bytes([len(values)])+descriptor.tobytes())
    return b"".join(rows)


def collect():
    import io
    import numpy as np
    from PIL import Image
    from desktop_pc_timer import _badge

    index = (ARCHIVE/"index.jsonl").read_bytes()
    if sha256(index).hexdigest() != INDEX:
        raise ValueError("Unexpected development archive")
    rows = index.splitlines()
    samples = {}
    for first,last,zero in WINDOWS:
        for second in range(first,last+1):
            data = (ARCHIVE/f"{second:05}.jpg").read_bytes()
            if sha256(data).hexdigest() != json.loads(rows[second])["sha256"]:
                raise ValueError(f"Frame mismatch at {second}")
            with Image.open(io.BytesIO(data)) as pic:
                image = np.asarray(pic.convert("RGB"))[:,:,::-1].copy()
            if _badge(image):
                samples.setdefault(zero-second,[]).append(clock.features(image))
    return samples


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path,help="New file, never overwrites a deployed model")
    args = parser.parse_args()
    data = collect()
    raw = fit(data)
    with args.output.open("xb") as f:
        f.write(raw)
    print(json.dumps(dict(sha256=sha256(raw).hexdigest(),samples=sum(map(len,data.values())),
                          represented=len(data),repeated=sum(len(v)>1 for v in data.values()),
                          bytes=len(raw),source=INDEX)))
