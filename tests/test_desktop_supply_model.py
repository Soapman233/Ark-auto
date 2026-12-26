"""Replay the PC R10 supply interruption through the bundled AlphaArk card policy.

Read one archived image, then exercise only Live.io_supply_encode. No input,
no submission and no reconstruction of another player's turn.
"""
from copy import deepcopy
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import sys
from time import perf_counter
from types import SimpleNamespace as NS
import unittest

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
KIT = APP / ".runtime/ark-full/ArkHarness"
PC = ROOT / ".runtime/ark-full/ArkHarness/logs/live/alpha-ark"
GAME = PC / "game02"
FRAME = PC / "maa/on_error/2026.12.21-22.39.36.979942_DeviceCache.png"
EXPECTED = ["chess_item_" + code + "_e_a" for code in
            ("5_10", "3_11", "4_01", "4_13", "1_03", "6_01")]


def archived():
    rows = [json.loads(line) for line in (GAME/"decisions.jsonl").read_bytes().splitlines() if line]
    ready, battle, stop = rows[-3:]
    assert ready["decision"] == "prep" and ready["command"] == {"name":"ready"}
    assert ready["round"] == battle["round"] == 10 and battle["decision"] == "waiting for battle result"
    assert stop["screen"] == "equipmentSelection" and stop["decision"] == "stop"
    assert stop["screenshot"] == FRAME.relative_to(PC).as_posix()
    assert stop["error"] == "No equipment offer could be identified"
    return ready["state"]


def read_grid(doc):
    from desktop_fastview import _supply_frame
    from desktop_probe import decode_frame
    from maa.define import LoggingLevelEnum
    from maa.resource import Resource
    from maa.tasker import Tasker
    from harness.screen.device.hud import merge, read_json
    from harness.screen.native import OfflineController
    from harness.screen.read import CATALOG, Reader
    from harness.screen.session import SessionRecognizers

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    Tasker.set_log_dir("")
    Tasker.set_save_draw(False)
    Tasker.set_save_on_error(False)
    slots = merge(read_json(KIT/"calib/slots.json"), read_json(KIT/"calib/pc/slots.json"))
    reader = Reader(CATALOG, slots)
    reader.mode_id_hint = doc["state"]["mode_id"]
    reader.stage_hint = doc["state"]["stage_id"]
    reader.shop_level_hint = doc["state"]["shop_level"]
    controller = OfflineController(decode_frame(FRAME, True))
    assert controller.set_screenshot_use_raw_size(True)
    assert controller.post_connection().wait().succeeded
    resources = Resource()
    resources.use_cpu()
    for bundle in ("resource", "resource_pc"):
        assert resources.post_bundle(KIT/bundle).wait().succeeded
    tasker = Tasker()
    assert tasker.bind(resources, controller)
    tasker.screen_recognizers = SessionRecognizers(resources)
    sample = _supply_frame(NS(reader=reader, guard=NS(pc=True), tasker=tasker))
    assert sample["grid"] == {str(i): key for i, key in enumerate(EXPECTED)}
    return sample


def offers(grid, gd):
    """Convert the 2 x 3 evidence to the exact Reader.equipment_offer shape."""
    if not isinstance(grid, dict) or set(grid) != {str(i) for i in range(6)}:
        raise ValueError("Incomplete supply grid")
    result = []
    for i in range(6):
        key = grid[str(i)]
        item = gd.item(key) if isinstance(key, str) else None
        if (not item or item.get("isGolden") is not False or not item.get("name")
                or type(item.get("tier")) is not int or not 1 <= item["tier"] <= 6):
            raise ValueError("Unidentified or ambiguous equipment")
        result.append(dict(idx=i, id=key, kind=item.get("kind"), name=item["name"], tier=item["tier"]))
    return result


def verify(row, command, offer, cards, base):
    encoded = row["state"]["match"]
    assert row["decision"] == "supply draft" and row["screen"] == "equipmentSelection"
    assert row["round"] == encoded["round"] == 11 and encoded["spRound"] is True
    assert encoded["sp"] == dict(cards=[dict(c, kind="item", price=0) for c in cards], taken={})
    pred = row["alphaArk"]
    index = command["slot"]
    assert pred["ok"] is True and pred["count"] == sum(not c.get("soldOut") for c in cards)
    assert math.isfinite(pred["value"]) and 0 < pred["probability"] <= 1
    assert type(index) is int and 0 <= index < 6 and not cards[index].get("soldOut")
    assert pred["action"] == dict(kind="card", idx=index) and command == dict(name="card", slot=index)
    assert row["actionId"] == base + index and offer == encoded["sp"]["cards"][index]
    assert offer["idx"] == index and offer["id"] == cards[index]["id"]


def policy():
    if not __debug__:
        raise RuntimeError("Assertions required")
    sys.path[:0] = [str(APP/"tools"), str(KIT)]
    os.environ.update(PATH=str(KIT/"runtime") + os.pathsep + os.environ["PATH"],
                      OMP_NUM_THREADS="2", OPENBLAS_NUM_THREADS="2", MKL_NUM_THREADS="2")
    os.chdir(KIT)
    from desktop_candidates import DesktopSidecar
    from harness import live as native
    from harness.adapters.alpha import AlphaBackend, AlphaPolicy
    from harness.core.actions import ACT
    from harness.core.execution import equipment_execution

    ready = archived()
    doc = native.load_checkpoint(GAME/"state.json")
    st = doc["state"]
    assert st["game"] == 2 and st["round"] == st["preview_round"] == st["holdings_round"] == 10
    assert st["mode_id"] == ready["config"]["modeId"] == "mode_multi_abyss"
    assert st["stage_id"] == ready["match"]["stageId"] and st["band_id"] == ready["self"]["bandId"]
    assert not st["dirty_areas"] and not st["pending_action"] and not st["reconnecting"]
    sample = read_grid(doc)
    assert sample["state"]["config"]["modeId"] == st["mode_id"]
    assert sample["state"]["match"]["round"] is None

    class Replay(native.Live):
        # Do not call Live.__init__. There is no tasker or input device.
        def __init__(self, backend, sc):
            self.a = NS(multi=True)
            self.events, self.choice_source = native.Events(), None
            self.save = lambda: None
            self.state = native.GameState(**deepcopy(st))
            self.state.prep_expires_at = None
            self.backend, self.sc = backend, sc
            squad = sc.request("squadCatalog", {}, names=backend.capabilities.squad_picks)
            self.squad_records, self.squad_loadouts = squad["records"], squad["picks"]
            self.gd = native.load(native.NEWSIM_CATALOG).with_squad(self.squad_records).for_mode(st["mode_id"])
            self.track = native.Track(self.gd, legacy_equip_snapshot=False)
            assert native.restore_track(self.track, doc)
            backend.bind_engine(sc)

        def read(self):
            return dict(deepcopy(sample["state"]), equipmentOffers=deepcopy(self.cards))

    checkpoint = KIT/"models/alpha-ark/econ-v0.3.0"
    backend = AlphaBackend(AlphaPolicy(checkpoint))
    assert backend.capabilities.supply == "model"
    sc = DesktopSidecar(str(KIT/"engines/newsim-lifted"), version=native.NEWSIM_VERSION, **backend.engine_options)
    results = []
    try:
        live = Replay(backend, sc)
        previous = live.track.to_screen(include_overflow=True)["self"]
        assert all(previous[key] == ready["self"][key] for key in ("board", "hand", "temp"))
        original = offers(sample["grid"], live.gd)
        # Keep all six slots available in the first six cases. The next case
        # removes the top row from consideration without moving the bottom row.
        for rotation in range(7):
            lower = rotation == 6
            order = original[rotation:] + original[:rotation]
            live.cards = [dict(c, idx=i) for i, c in enumerate(order)]
            if lower:
                for c in live.cards[:3]:
                    c["soldOut"] = True
            started = perf_counter()
            live.io_supply_encode()
            elapsed = round(1000 * (perf_counter() - started), 2)
            row, command, card = live.row, live.command, live.offer
            verify(row, command, card, live.cards, ACT["CARD"])
            assert live.state.round == 10 and live.state.pending_action is None
            assert row["state"]["match"]["stageId"] == st["stage_id"] and live.state.clock_round == 11
            assert live.track.to_screen(include_overflow=True)["self"] == previous
            if lower:
                assert command["slot"] in (3, 4, 5)
            else:
                assert card["id"] == EXPECTED[2] and command["slot"] == (2-rotation) % 6
            pred = row["alphaArk"]
            results.append(dict(case="lowerOnly" if lower else "rotation" if rotation else "original",
                                slots=[c["id"] for c in live.cards], available=pred["count"],
                                decisionRound=row["round"], actionId=row["actionId"], command=command,
                                selected=card["name"], selectedId=card["id"], probability=pred["probability"],
                                inferMs=row["inferMs"], encodeMs=elapsed))
        assert equipment_execution(live.gd.item(EXPECTED[2])).reward == "chess"
    finally:
        sc.close()
        sc.p.wait(timeout=6)
        sc.p.stdin.close()
        sc.p.stdout.close()
    report = dict(offline=True, deviceInputs=0, verifiedLive=False, submitted=False, model=checkpoint.name,
                  sourceFrames=1, simulatedVariants=6, mode=st["mode_id"], stage=st["stage_id"],
                  lastPreparedRound=10, roundOnFrame=None, roundDerivedFromCheckpoint=11,
                  nativeReaderSlots=len(sample["state"]["equipmentOffers"]), equipment=original,
                  selectedOnOriginalUseOpens="chess", rows=results,
                  sourceHashes={p.relative_to(PC).as_posix(): sha256(p.read_bytes()).hexdigest()
                                for p in (FRAME, GAME/"decisions.jsonl", GAME/"state.json")},
                  moduleHashes={p.relative_to(APP).as_posix(): sha256(p.read_bytes()).hexdigest()
                                for p in (checkpoint, KIT/"harness/runtime/opening.py", KIT/"bridge/alpha_ark.mjs",
                                          APP/"tools/desktop_candidates.py", APP/"tools/desktop_fastview.py")})
    out = Path(os.environ.get("ARK_EVIDENCE_OUTPUT", ROOT/"runs/desktop/assessment058"))/"supply-model"
    out.mkdir(exist_ok=True, parents=True)
    name = "source" if APP == ROOT else "bundle"
    (out/(name+".json")).write_text(json.dumps(report, indent=2, ensure_ascii=False)+"\n", "utf8")
    print("PASS", name, checkpoint.name, "R11", [(r["available"],r["command"]["slot"]) for r in results])


class SupplyTests(unittest.TestCase):
    def test_incomplete_or_invalid_observation(self):
        data = dict(name="x", isGolden=False, tier=1)
        gd = NS(item=lambda x: data if x in EXPECTED else None)
        grid = {str(i): c for i,c in enumerate(EXPECTED)}
        self.assertEqual([c["idx"] for c in offers(grid, gd)], list(range(6)))
        for bad in ({}, dict(grid, **{"6": "extra"}), dict(grid, **{"1": "?"}), dict(grid, **{"4": None})):
            with self.assertRaises(ValueError):
                offers(bad, gd)
        data["isGolden"] = True
        with self.assertRaises(ValueError):
            offers(grid, gd)

    def test_card_binding_rejects_mismatched_bottom_slot(self):
        cards = [dict(idx=i, id=key, kind="item", price=0) for i,key in enumerate(EXPECTED)]
        match = dict(round=11, spRound=True, sp=dict(cards=cards, taken={}))
        row = dict(round=11, actionId=57, state=dict(match=match), screen="equipmentSelection",
                   decision="supply draft", alphaArk=dict(ok=True, count=6, value=1, probability=.6,
                                                         action=dict(kind="card", idx=5)))
        command = dict(name="card", slot=5)
        verify(row, command, cards[5], cards, 52)
        for offset in range(5):
            with self.assertRaises(AssertionError):
                verify(row, command, cards[offset], cards, 52)
            with self.assertRaises(AssertionError):
                verify(row, dict(command, slot=offset), cards[5], cards, 52)


if __name__ == "__main__":
    if sys.argv[1:] == ["--policy"]:
        policy()
    else:
        unittest.main()
