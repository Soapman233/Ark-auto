"""Cross-check exported simulator timing against the actual packaged desktop clock."""
from collections import Counter
from pathlib import Path
import json
import sys


def check(bundle, folder):
    sys.path.insert(0, str(bundle / "tools"))
    from desktop_clock import PrepClock
    def read(f):
        return json.loads(f.read_text(encoding="utf8"))
    stats = Counter()
    samples = 0
    for batch in ("replay", "fresh"):
        for style, size in (("court", 36), ("leithanien", 24)):
            paths = sorted((folder / batch / style).glob("2*.json"))
            assert len(paths) == size
            for path in paths:
                record = read(path)
                for key in ("planned", "specialist"):
                    for r in record["games"][key]["logs"]:
                        c = PrepClock()
                        boss = r["reserve"] == 26
                        assert r["reserve"] == c.layout_reserve(0, boss=boss)
                        samples += 1
                        for a in r["actions"]:
                            name = a["name"]
                            if name not in ("equip", "sell"):
                                continue
                            uid = "itemUid" if name == "equip" else "uid"
                            own = {"temp" if name == "equip" else "board": [dict(uid=1, id=a["id"])]}
                            reserve = PrepClock().reserve({"name": name, uid: 1}, a["at"], rnd=r["round"],
                                                          boss=boss, view={"self": own})
                            assert reserve == round(r["reserve"] + a["budget"], 1), (record["seed"], key, r["round"], a)
                            stats[name] += 1
                        if r["exit"] == "early":
                            w = c.end_window(r["reserve"] + r["nextCost"], r["cap"], boss=boss)
                            assert w["endSec"] < r["beforeEnd"] <= w["nextSec"]
                            stats["early"] += 1
                        if r["steps"]:
                            assert r["beforeEnd"] - 6.8 >= c.layout_reserve(r["steps"], boss=boss)
                            stats["movement"] += 1
    return dict(offline=True, deviceInputs=0, arms=["planned","specialist"], rounds=samples, counts=dict(stats),
                scope="Cold sale and item classification from logged IDs, early exit and movement time boundaries only.")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("requires assertions")
    print(json.dumps(check(Path(sys.argv[1]), Path(sys.argv[2])), indent=2))
