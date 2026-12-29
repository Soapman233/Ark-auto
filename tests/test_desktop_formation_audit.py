"""Generate actual policy overrides, then replay them through the offline session audit."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parent))
import test_desktop_formation_guard as policy
import test_desktop_joint_audit as logs
import desktop_joint_audit as audit


def receipt(sid, direct=False, names=None):
    live = policy.roster(sid,names)
    live.state.stage_id = "map"
    for view in (live.model_state, live.observed):
        view["match"].update(round=14, stageId=live.state.stage_id)
        view["self"]["bandId"] = "band_bonus"
    live.state.round = live.state.prep_round = live.state.clock_round = live.row["round"] = 14
    live.backend.turn = (0, 14)
    live.facing_pending = direct
    assert policy.protect_core(live)
    row = live.receipt()
    if direct:
        row["result"] = row["result"]["ready"]
    assert policy.observe_core_guard(live, row)
    row["styleCheck"] = {"style": sid}
    return row


class FormationAudit(unittest.TestCase):
    def test_085_alias_cannot_bypass_formation_loss_check(self):
        for sid in ("xiexu","sargon"):
            row=receipt(sid)
            self.assertTrue(audit._core_evidence(row,[row],sid,policy.MODE,strict_core=True))
            for alias in ("mainTierLoss","completeCoreLoss"):
                row["coreGuard"]["reason"]=alias
                self.assertFalse(audit._core_evidence(row,[row],sid,policy.MODE,strict_core=True))

    def test_085_sale_and_bench_require_the_original_action_and_core(self):
        from test_desktop_elite_guard import roster
        for sid in ("court","leithanien"):
            for bench in (False,True):
                live=roster(policy.MODE,sid,True,[])
                if bench:
                    live.bench()
                self.assertTrue(policy.protect_core(live))
                row=live.receipt()
                self.assertTrue(policy.observe_core_guard(live,row))
                self.assertTrue(audit._core_evidence(row,[row],sid,policy.MODE,strict_core=True))
                for edit in (lambda r:r["coreGuard"].update(name="unknown"),
                             lambda r:r.update(proposedActionId=9999),
                             lambda r:r["state"]["self"].update(bonds=[]),
                             lambda r:r["state"]["match"].update(round=1),
                             lambda r:r["state"]["self"]["shop"].update(rewardPending=True),
                             lambda r:r["alphaArk"]["action"].update(uid=True)):
                    changed=deepcopy(row)
                    edit(changed)
                    self.assertFalse(audit._core_evidence(changed,[changed],sid,policy.MODE,strict_core=True))

    def setUp(self):
        self.fixture = logs.AuditTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)

    def build(self, sid, direct=False):
        s = self.fixture.protected(sid+"-"+str(direct),direct=direct)
        s.status["style"] = s.req["style"] = sid
        s.rows[-2].update(receipt(sid,direct))
        self.fixture.with_ready_identity(s,"v0.5.5")
        return s

    def test_eleven_presets_both_receipts_require_same_request_style(self):
        self.assertEqual(set(policy.CASES), policy.JOINT_STYLES)
        for sid in policy.CASES:
            for direct in (False,True):
                with self.subTest(sid=sid,direct=direct):
                    s = self.build(sid,direct)
                    r = s.run()
                    self.assertTrue(r["accepted"],(r["flags"],r["rounds"][-1]["flags"]))
                    self.assertTrue(r["rounds"][-1]["coreProtected"])
                    s.req["style"] = "court"
                    r = s.run()
                    self.assertFalse(r["accepted"])
                    self.assertIn("coreProtection",r["rounds"][-1]["flags"])

    def test_bind_identity_proposal_and_layers(self):
        row = receipt("sargon")
        self.assertTrue(audit._core_evidence(row,[row],"sargon",policy.MODE))
        self.assertFalse(audit._core_evidence(row,[row],None,policy.MODE))
        self.assertFalse(audit._core_evidence(row,[row],"sargon","mode_multi_hard"))
        for field,value in (("layers",0),("layers",False),("layers",None),("count",4),
                            ("tier",True),("tier",9),("active",False),("layerReadFailed",True)):
            with self.subTest(bond=field,value=value):
                r = deepcopy(row)
                main = next(b for b in r["state"]["self"]["bonds"] if b["bondId"]=="sargonShip")
                main[field] = value
                self.assertFalse(audit._core_evidence(r,[r],"sargon",policy.MODE))
        for change in (
                lambda r:r["styleCheck"].update(style="vision"),
                lambda r:r["coreGuard"].update(name="鸿雪"),
                lambda r:r["coreGuard"].update(id="chess_char_1_10_a"),
                lambda r:r["state"]["self"]["board"][0].update(id="unknown"),
                lambda r:r["state"]["self"]["board"][0].update(items=["chess_item_2_02_e_a"]),
                lambda r:r["state"]["self"]["board"][1].update(uid=1),
                lambda r:r["state"]["self"]["board"][1].update(col=2),
                lambda r:r["state"]["self"]["hand"].__setitem__(3,policy.card("鸿雪",11)),
                lambda r:r["state"]["self"].update(funds=3),
                lambda r:r["state"]["self"]["shop"].update(rewardPending=True),
                lambda r:r["result"]["rosterUids"].pop(),
                lambda r:r["alphaArk"]["action"].update(kind="bench"),
                lambda r:r["proposedCommand"].update(uid=2),
                lambda r:r.update(proposedActionId=99),
                lambda r:r.update(proposedAction="sell0"),
                lambda r:r["coreGuard"].update(reason="finalFormationLoss")):
            with self.subTest(case=change.__code__.co_firstlineno):
                r = deepcopy(row)
                change(r)
                self.assertFalse(audit._core_evidence(r,[r],"sargon",policy.MODE))

    def test_082_audit_recomputes_supporting_bond_loss(self):
        for direct in (True,False):
            row=receipt("xiexu",direct,"雪猎 角峰 哈洛德 拉普兰德 伺夜 斥罪")
            self.assertEqual(row["coreGuard"]["reason"],"jointBondLoss")
            self.assertTrue(audit._core_evidence(row,[row],"xiexu",policy.MODE))
            for edit in (lambda r:r["coreGuard"].update(reason="jointFormationLoss"),
                         lambda r:r["coreGuard"].update(name="角峰"),
                         lambda r:r["state"]["self"]["hand"].__setitem__(0,policy.card("极光",11))):
                changed=deepcopy(row)
                edit(changed)
                self.assertFalse(audit._core_evidence(changed,[changed],"xiexu",policy.MODE))
            core=receipt("xiexu",direct)
            core["coreGuard"]["reason"]="jointBondLoss"
            self.assertFalse(audit._core_evidence(core,[core],"xiexu",policy.MODE))

    def test_equal_name_and_correct_counts_are_insufficient_if_still_formed(self):
        # Removing Lappland still leaves two unique required operators and
        # an active Siracusa bond because Vigil is deployed too.
        r = receipt("siracusa")
        own = r["state"]["self"]
        own["board"].append(dict(policy.card("伺夜",4),row=9,col=5,dir="RIGHT"))
        own.update(deployCap=4,deployCount=4,
                   bonds=[dict(b,layers=87) for b in policy.derive_bonds(own["board"],policy.DATA)])
        r["result"]["rosterUids"].append(4)
        r["result"]["layout"]["board"].append({"uid":4})
        from desktop_core_guard import _formed
        remaining = own["board"][1:]
        active = {b["bondId"]:b for b in policy.derive_bonds(remaining,policy.DATA) if b["active"]}
        self.assertTrue(_formed(policy.STYLES_BY_ID["siracusa"],remaining,policy.DATA.raw["chess"],active))
        self.assertFalse(audit._core_evidence(r,[r],"siracusa",policy.MODE))


if __name__=="__main__":
    unittest.main()
