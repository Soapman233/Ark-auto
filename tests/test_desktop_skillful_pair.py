"""Offline R15 guard replay. The recorded action and the two injected removals stay separate."""
from collections import Counter
from copy import deepcopy
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
import sys
from time import perf_counter
import unittest

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path[:0] = [str(APP/"tools"), str(ROOT/"tests")]
from test_desktop_core_guard import (Fixture, GD, CHESS, KIT, Track, action_name, card, decode,
                                     derive_bonds, observe_core_guard, protect_core, ready)
from desktop_joint_audit import _core_evidence

ARCHIVE = ROOT/".runtime/ark-full/ArkHarness/logs/live/alpha-ark/game05/decisions.jsonl"
BOND = "skillfulShip"


def original():
    return [r for r in map(json.loads, ARCHIVE.read_bytes().splitlines())
            if r.get("decision") == "prep" and r.get("round") == 15]


def bond(own):
    return next(b for b in own["bonds"] if b.get("bondId") == BOND)


def derived(live, *, remove=False):
    own = live.model_state["self"]
    cards = [p for p in own["board"] if not remove or p["uid"] != live.command["uid"]]
    return next(b for b in derive_bonds(cards, live.gd, own["hand"]) if b["bondId"] == BOND)


def scenario(*, bench=False, field=True, seconds=80):
    # Use the archived board, operators, shop and balances. The archive buys
    # slot 5. Instead field the actual reserve operator into an empty ranged tile
    # and propose removing the only golden Pepe. Tracker UIDs are local.
    rows = original()
    row = rows[-2]
    assert rows[-3]["result"]["name"] == "承曦格雷伊" and row["command"] == {"name":"buy", "slot":5}
    view = row["state"]
    own = view["self"]
    gd = GD.for_mode(view["config"]["modeId"])
    assert gd.mode_id == "mode_multi_abyss" and own["bandId"] == "band_bonus"
    assert (own["deployCount"], own["deployCap"]) == (7,8)
    assert bond(own) == dict(bondId=BOND,count=2,active=True,tier=1,layers=153)
    ledger = Track(gd)
    ledger.calibrate(view)
    guest = ledger.to_screen()["self"]["hand"][5]
    assert CHESS[guest["id"]]["name"] == "至简" and own["deployTiles"]["12,6"] == "ranged"
    if field:
        assert "12,6" not in ledger.board and ledger.move(guest["uid"], (12,6), "RIGHT")
    own.update(ledger.to_screen(include_overflow=True)["self"])
    own["deployCount"] = ledger.deployed_chess_count()
    own["bonds"] = [dict(b, layers=153 if b["bondId"] == BOND else None)
                    for b in derive_bonds(own["board"], gd, own["hand"])]
    target, = [p for p in own["board"] if CHESS[p["id"]]["name"] == "佩佩"]
    assert gd.is_golden(target["id"])
    act = dict(kind="sell", uid=target["uid"])
    code, cmd = decode(act, own)
    row.update(commandId="offline-alternative", actionId=code, command=cmd, action=action_name(code),
               alphaArk=dict(ok=True,action=act,count=25))
    live = Fixture(row=row,style="court",joint=True)
    live.gd, live.track = gd, ledger
    live.state.band_id, live.state.holdings_round = own["bandId"], live.state.round
    live.state._deadline = perf_counter()+seconds
    if field:
        live.backend.fielded.add(guest["uid"])
    if bench:
        live.bench(target["uid"])
    return live


class SkillfulPairTests(unittest.TestCase):
    def test_sole_golden_core_can_be_critical_before_three_cores(self):
        for bench in (False, True):
            live = scenario(bench=bench)
            before = deepcopy(live.model_state)
            uid = live.command["uid"]
            self.assertEqual(derived(live)["count"],2)
            self.assertEqual(derived(live,remove=True)["tier"],0)
            self.assertTrue(protect_core(live))
            self.assertEqual(live.command,{"name":"end"})
            self.assertEqual(live.row["coreGuard"],dict(uid=uid,name="佩佩",reason="mainTierLoss",status="pending"))
            self.assertNotIn(uid,live.backend.benched)
            self.assertEqual(live.backend.counts["sells"],int(bench))
            self.assertEqual(live.model_state,before)
            event = live.receipt()
            self.assertTrue(observe_core_guard(live,event))
            self.assertTrue(_core_evidence(event))
            self.assertFalse(observe_core_guard(live,event))

    def test_short_budget_direct_ready_is_one_shot(self):
        live = scenario(seconds=24)
        self.assertTrue(protect_core(live))
        self.assertEqual(live.command,{"name":"ready"})
        event = dict(live.row,result=ready(15))
        self.assertTrue(observe_core_guard(live,event))
        self.assertTrue(_core_evidence(event))
        second = scenario()
        second._core_guard = live._core_guard
        with self.assertRaisesRegex(ValueError,"重复执行"):
            protect_core(second)

    def test_wrong_round_and_changed_roster_do_not_confirm(self):
        for fault in ("roster","round"):
            live = scenario()
            self.assertTrue(protect_core(live))
            event = live.receipt()
            if fault == "roster":
                event["result"]["rosterUids"].pop()
            else:
                event["result"]["ready"]["readyProof"]["round"] = 14
            self.assertFalse(observe_core_guard(live,event))
            self.assertFalse(_core_evidence(event))

    def test_hud_can_omit_derived_values_but_not_layers(self):
        live = scenario()
        bond(live.observed["self"]).update(active=None,count=None,tier=None)
        self.assertTrue(protect_core(live))
        for patch in (dict(layers=None), dict(layers=154), dict(count=3), dict(tier=0),
                      dict(active=False), dict(layerReadFailed=True)):
            live = scenario()
            bond(live.observed["self"]).update(patch)
            self.assertFalse(protect_core(live),patch)

    def test_layer_threshold_and_card_identity(self):
        for n,expected in ((39,False),(40,True),(None,False),(True,False)):
            live = scenario()
            for view in (live.observed,live.model_state):
                bond(view["self"])["layers"] = n
            self.assertEqual(protect_core(live),expected)
        for replacement in ("佩佩","Mon3tr"):
            live = scenario()
            own = live.model_state["self"]
            uid = live.command["uid"]
            next(p for p in own["board"] if p["uid"] == uid).update(card(replacement,uid))
            live.track.to_screen = lambda **kw: {"self":deepcopy(own)}
            live.observed = deepcopy(live.model_state)
            self.assertFalse(protect_core(live))

    def test_reserve_member_or_duplicate_keeps_original_decision(self):
        for replacement in ("佩佩","凛御银灰","承曦格雷伊"):
            live = scenario()
            own = live.model_state["self"]
            own["hand"][9].update(card(replacement,own["hand"][9]["uid"]))
            live.track.to_screen = lambda **kw: {"self":deepcopy(own)}
            live.observed = deepcopy(live.model_state)
            self.assertFalse(protect_core(live),replacement)
            self.assertEqual(live.command["name"],"sell")

    def test_non_joint_or_inconsistent_context_stays_unchanged(self):
        self.assertFalse(protect_core(scenario(field=False)))
        for mutate in (lambda l:setattr(l.a,"multi",False),lambda l:l.req.update(mode="solo"),
                       lambda l:l.req.update(commander="other"),lambda l:l.req.update(modeId="mode_multi_normal"),
                       lambda l:l.req.update(finishLayoutOnly=True),lambda l:l.facts.update(ending=True),
                       lambda l:l.facts.update(rewardPending=True),lambda l:l.state.dirty_areas.add("board"),
                       lambda l:setattr(l.state,"clock_round",14),lambda l:setattr(l.state,"holdings_round",14),
                       lambda l:setattr(l.state,"_deadline",None),lambda l:setattr(l.state,"band_id","other"),
                       lambda l:setattr(l,"_ready_attempt",(l.state.game,15)),lambda l:setattr(l,"core_conflicts",{999:"佩佩"}),
                       lambda l:l.observed["self"].update(canReady=False),lambda l:l.observed["self"].update(bandId="other"),
                       lambda l:l.model_state["self"]["hand"].__setitem__(9,None)):
            live = scenario()
            mutate(live)
            self.assertFalse(protect_core(live))
            self.assertEqual(live.backend.counts["sells"],1)
            self.assertEqual(live.command["name"],"sell")
            self.assertNotIn("coreGuard",live.row)

    def test_unchanged_recorded_actions(self):
        for row in original():
            live = Fixture(row=row,style="court",joint=True)
            live.gd = GD.for_mode(live.state.mode_id)
            live.state.band_id,live.state.holdings_round = "band_bonus",15
            self.assertFalse(protect_core(live))
            self.assertEqual(live.command,row["command"])


def replay():
    from harness.decision import checkpoint_backend
    from harness.config import settings
    from harness.catalog import NEWSIM_VERSION
    from desktop_candidates import DesktopSidecar
    rows = original()
    full = scenario()
    before = derived(full)
    after = derived(full,remove=True)
    assert before["tier"] == 1 and after["tier"] == 0
    previous = [r["alphaArk"]["action"] for r in rows[:-2]]
    counts = Counter(a["kind"] for a in previous)
    opts = dict(stats=dict(buys=counts["buy"],sells=counts["sell"],refreshes=counts["refresh"],steps=len(previous)+1),
                frozen=False,fielded=sorted(full.backend.fielded),benched=[])
    backend = checkpoint_backend(KIT/"models/alpha-ark/econ-v0.3.0")
    sc = DesktopSidecar(str(settings("paths").newsim_engine),version=NEWSIM_VERSION,**backend.engine_options)
    try:
        natural = backend.policy.predict(sc,full.model_state,"econ",**opts)
    finally:
        sc.close()
        sc.p.wait(timeout=10)
        sc.p.stdin.close()
        sc.p.stdout.close()
    assert natural["action"] == {"kind":"buy","idx":5} and natural["count"] == 25, natural
    assert not protect_core(scenario(field=False))
    cases=[]
    old = ROOT/"dist/ArkAuto-Joint047-win-x64/tools/desktop_core_guard.py"
    prior = None
    if old.is_file():
        spec = importlib.util.spec_from_file_location("prior_desktop_core_guard",old)
        prior = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(prior)
    for bench in (False,True):
        for seconds in (80,24):
            if prior:
                old_live = scenario(bench=bench,seconds=seconds)
                assert not prior.protect_core(old_live)
            live = scenario(bench=bench,seconds=seconds)
            action = live.row["alphaArk"]["action"]
            assert protect_core(live)
            assert live.command == {"name":"end" if seconds == 80 else "ready"}
            event = live.receipt() if seconds == 80 else dict(live.row,result=ready(15))
            assert observe_core_guard(live,event) and _core_evidence(event)
            cases.append(dict(replacement=live.command["name"],injected=action,seconds=seconds,
                              priorGuard=False if prior else None,syntheticReceipt=event["coreGuard"]))
    report=dict(offline=True,deviceInputs=0,liveProof=False,
                archive=str(ARCHIVE.relative_to(ROOT)),sha256=sha256(ARCHIVE.read_bytes()).hexdigest(),
                actual=dict(sold=rows[-3]["result"]["name"],action=rows[-2]["command"],
                            bond=bond(rows[-2]["state"]["self"]),deployed=7,cap=8),
                alternative=dict(field="至简",tile=[12,6],deployed=8,trackerReassignedUids=True,
                                 bondBefore=before,bondAfterRemoval=after,naturalAlphaArk=natural,
                                 proposalsAndReceiptsInjected=True,cases=cases))
    folder=Path(os.environ.get("ARK_REPLAY_OUTPUT",ROOT/"runs/desktop/assessment048"))/"skillful-pair"
    folder.mkdir(parents=True,exist_ok=True)
    path=folder/("source.json" if ROOT==APP else "bundle.json")
    path.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    print(path,natural["action"],len(cases),"injected cases, zero device inputs")


if __name__=="__main__":
    if sys.argv[1:]==["--frames"]:
        sys.argv=sys.argv[:1]
        replay()
    else:
        unittest.main()
