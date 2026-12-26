"""Offline fault injection at the native reward receipt boundary."""
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_desktop_reward_chain import APP, ROOT, Session, archive, paid


def neighbour(case, cases, *, wrong_selected=False):
    """Inject a single wrong card name on a stale page."""
    row, view = deepcopy(case)
    row["commandId"] = "new-observation"
    shop = view["self"]["shop"]
    slots = shop["slots"]
    selected = row["command"]["slot"]
    index = selected if wrong_selected else next(i for i, card in enumerate(slots) if card and i != selected)
    ids = {c["id"] for c in slots if c}
    other = next(c["id"] for _, v in cases for c in v["self"]["shop"]["slots"]
                 if c and c["id"] not in ids and c["id"].rsplit("_", 2)[0] == slots[index]["id"].rsplit("_", 2)[0])
    slots[index]["id"] = other
    row["state"]["self"]["shop"]["rewardOffer"]["slots"][index]["id"] = other
    return row, view


def selected_change(case, cases, *, switch=True, read=True, device="pc"):
    """A fresh policy decision may target a different, unchanged card."""
    from harness.core.actions import ACT
    app = Session(case, device)
    row, view = neighbour(case, cases, wrong_selected=True)
    shop = view["self"]["shop"]
    old = case[0]["command"]["slot"]
    target = next(i for i, card in enumerate(shop["slots"]) if card and i != old) if switch else old
    changed = shop["slots"][target]["id"]
    assert (case[1]["self"]["shop"]["slots"][target]["id"] == changed) == switch
    position, = [p for p in app.reader.shop_positions(app.gd.mode, shop["level"]) if p["engineIndex"] == target]
    row["command"]["slot"] = target
    row.update(actionId=ACT["REWARD"]+target, action=f"reward{target}")
    row["alphaArk"]["action"] = dict(kind="offer", idx=target)
    row["result"]["receipt"].update(slot=target, screenSlot=position["screenIndex"], id=changed)
    stopped = False
    with patch("harness.screen.shop.pick_reward") as send:
        app.submit(case, send)
        if read:
            app.read_next((view, 29))
        try:
            app.submit((row, view), send)
        except RuntimeError as error:
            if "换页" not in str(error):
                raise
            stopped = True
    assert send.call_count == app.log.call_count == app.record_gain.call_count == app.note_track_gifts.call_count
    assert app.state.pending_action is None and len(app._joint_reward_chain["pages"]) == send.call_count
    return dict(reads=app.reads, calls=send.call_count, stopped=stopped)


def receipt_fault(case, change):
    app = Session(case)
    receipt = dict(case[0]["result"]["receipt"], **change)
    with patch("harness.screen.shop.pick_reward") as send:
        try:
            app.submit(case, send, receipt)
        except RuntimeError as error:
            if "回执" not in str(error):
                raise
        else:
            raise AssertionError("Mismatched receipt accepted")
    return dict(calls=send.call_count, logged=app.log.call_count, gains=app.record_gain.call_count,
                gifts=app.note_track_gifts.call_count, dirty=app.state.dirty_areas,
                verified=app._joint_reward_chain["verified"])


def stale(case, cases):
    app = Session(case)
    second = neighbour(case, cases)
    stopped = False
    with patch("harness.screen.shop.pick_reward") as send:
        app.submit(case, send)
        try:
            app.read_next((second[1], 29), (second[1], 28))
            app.submit(second, send)
        except RuntimeError as error:
            if "换页" not in str(error):
                raise
            stopped = True
    return dict(reads=app.reads, calls=send.call_count, stopped=stopped)


class Receipt(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases, _ = archive()

    def test_invalid_receipt_never_reaches_accounting(self):
        for case in self.cases:
            original = case[0]["result"]["receipt"]
            for fault in (dict(submitted=False), dict(fundsBefore=original["fundsBefore"]+1),
                          dict(price=False), dict(id="another"), dict(slot=0), dict(round=0),
                          dict(screenSlot=0), dict(kind="item"), dict(shopLevel=-1)):
                with self.subTest(fault=fault, round=original["round"]):
                    self.assertEqual(receipt_fault(case, fault),
                                     dict(calls=1, logged=0, gains=0, gifts=0, dirty=["hand"], verified=False))

    def test_cancelled_changed_or_replaced_command_cannot_commit(self):
        case = self.cases[0]
        for change in ("stop", "round", "command", "selection", "mutated"):
            with self.subTest(change=change), patch("harness.screen.shop.pick_reward") as send:
                app = Session(case, "adb", initial=True)
                def intervene(*args, **kwargs):
                    if change == "stop":
                        app.guard.check.side_effect = RuntimeError("stop")
                    if change == "round":
                        app.state.round += 1
                    if change == "command":
                        app.row["commandId"] = "other"
                    if change == "selection":
                        app.reward_slot = 0
                    if change == "mutated":
                        app.command["slot"] = 0
                    return case[0]["result"]["receipt"]
                send.side_effect = intervene
                with self.assertRaises(RuntimeError):
                    app.submit(case, send)
                app.log.assert_not_called()
                app.record_gain.assert_not_called()
                app.note_track_gifts.assert_not_called()
                self.assertIsNone(app.state.pending_action)
                self.assertEqual(app.state.dirty_areas, ["hand"])
                self.assertFalse(app._joint_reward_chain["verified"])
                self.assertIsNone(app._desktop_reward)

    def test_dirty_board_and_unresolved_gain_keep_native_recovery(self):
        case = self.cases[0]
        for dirty in (False, True):
            app = Session(case)
            app.mark_holdings_dirty = Mock()
            app.record_gain.return_value = False
            if dirty:
                app.state.dirty_areas = ["board"]
            with patch("harness.screen.shop.pick_reward") as send:
                self.assertEqual(app.submit(case, send), case[0]["result"]["receipt"])
            self.assertEqual(app.record_gain.call_count, int(not dirty))
            app.mark_holdings_dirty.assert_called_once_with("hand")
            app.note_track_gifts.assert_called_once()
            app.log.assert_called_once()
            self.assertEqual(app.log.call_args.args[0]["result"], case[0]["result"])
            self.assertEqual(app.save.call_count, 2)
            self.assertIsNone(app.state.pending_action)

    def test_one_misread_cannot_reauthorise_the_same_card(self):
        for case in self.cases:
            self.assertEqual(stale(case, self.cases), dict(reads=2, calls=1, stopped=True))
            second = neighbour(case, self.cases)
            app = Session(case)
            with patch("harness.screen.shop.pick_reward") as send:
                app.submit(case, send)
                with self.assertRaisesRegex(RuntimeError, "换页"):
                    app.submit(second, send)
                send.assert_called_once()

    def test_transient_neighbour_error_resolves_without_a_second_click(self):
        for case in self.cases:
            app = Session(case)
            with patch("harness.screen.shop.pick_reward") as send:
                app.submit(case, send)
                after = paid(case[1])
                self.assertIs(app.read_next((neighbour(case, self.cases)[1], 29), (after, 28)), after)
                self.assertEqual(app.reads, 2)
                send.assert_called_once()

    def test_one_changed_selection_cannot_authorise_an_unchanged_neighbour(self):
        for case in self.cases:
            for device in ("pc", "adb"):
                for read in (False, True):
                    with self.subTest(device=device, read=read, round=case[0]["round"]):
                        self.assertEqual(selected_change(case, self.cases, device=device, read=read),
                                         dict(reads=int(read), calls=1, stopped=True))

    def test_same_slot_new_identity_still_requires_the_new_card_receipt(self):
        for case in self.cases:
            self.assertEqual(selected_change(case, self.cases, switch=False),
                             dict(reads=1, calls=2, stopped=False))

    def test_two_new_neighbours_or_new_selection_slot_still_pass(self):
        first, second = self.cases[:2]
        for keep in (True, False):
            current = deepcopy(second[1])
            shop = current["self"]["shop"]
            old = first[1]["self"]["shop"]["slots"]
            selected = first[0]["command"]["slot"]
            shop["slots"] = [a if (i == selected) == keep else b
                             for i, (a, b) in enumerate(zip(old, shop["slots"]))]
            shop["rewardOffer"]["slots"] = [p for p in shop["slots"] if p]
            app = Session(first)
            with patch("harness.screen.shop.pick_reward") as send:
                app.submit(first, send)
                self.assertIs(app.read_next((current, 29)), current)
                self.assertEqual(app.reads, 1)


def record(prior):
    if not __debug__:
        raise RuntimeError("Assertions required")
    if prior:
        assert APP == ROOT/"dist/ArkAuto-Joint056-Alliance13-win-x64"
    cases, sources = archive()
    rows = []
    for index, case in enumerate(cases):
        original = case[0]["result"]["receipt"]
        fault = receipt_fault(case, dict(fundsBefore=original["fundsBefore"]+1))
        assert fault == dict(calls=1, logged=int(prior), gains=int(prior), gifts=int(prior),
                             dirty=[] if prior else ["hand"], verified=False)
        repeated = stale(case, cases)
        assert repeated == dict(reads=1 if prior else 2, calls=2 if prior else 1, stopped=not prior)
        switched = selected_change(case, cases)
        assert switched == dict(reads=1, calls=2 if prior else 1, stopped=not prior)
        rows.append(dict(index=index, round=original["round"], fundsMismatch=fault, stale=repeated,
                         retargeted=switched))
    doc = dict(offline=True, deviceInputs=0, verifiedLive=False, prior=prior,
               notice="PC reward states. Simulated pick_reward responses and neighbouring card OCR errors.",
               sources=sources, modules={n:sha256((APP/"tools"/n).read_bytes()).hexdigest()
                                        for n in ("desktop_prep_link.py", "desktop_reward.py")},
               invalidSuccessLogs=sum(r["fundsMismatch"]["logged"] for r in rows),
               repeatedPicks=sum(r["stale"]["calls"]-1 for r in rows),
               retargetedPicks=sum(r["retargeted"]["calls"]-1 for r in rows), rows=rows)
    out = Path(os.environ.get("ARK_EVIDENCE_OUTPUT", ROOT/"runs/desktop/assessment057"))/"reward"
    out.mkdir(exist_ok=True, parents=True)
    name = "prior" if prior else "source" if APP == ROOT else "bundle"
    (out/("faults-"+name+".json")).write_text(json.dumps(doc, indent=2)+"\n", encoding="utf8")
    print("PASS", name, "invalid success logs", doc["invalidSuccessLogs"],
          "repeated picks", doc["repeatedPicks"], "retargeted picks", doc["retargetedPicks"])


if __name__ == "__main__":
    if sys.argv[1:] in (["--record"], ["--prior"]):
        record(sys.argv[1:] == ["--prior"])
    else:
        unittest.main()
