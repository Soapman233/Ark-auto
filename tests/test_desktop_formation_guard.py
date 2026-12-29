"""Derived local rosters. No account, device or game interactions."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parent))

from test_desktop_core_guard import (Fixture, GameData, NEWSIM_CATALOG, STYLES_BY_ID, card,
                                     derive_bonds, protect_core, observe_core_guard)
from desktop_core_guard import JOINT_STYLES, STYLES, reconnect_conflicts
from desktop_joint_audit import _formation_evidence
import desktop_final_guard as final
from desktop_recovery import _before_scan, _record_conflicts
from harness.core.modes import MULTI_MODES
from harness.planning.layout import layout_tiles

CASES={
    "sargon": "卡涅利安 鸿雪 森蚺 初雪",
    "victoria": "涤火杰西卡 水灯心 凯瑟琳 白铁 烛煌 哈洛德 青枳 霜叶",
    "xiexu": "角峰 拉普兰德 奥斯塔 复奏 初雪 雪猎",
    "precision": "伺夜 鸿雪 拉普兰德 复奏",
    "assist": "帕拉斯 白铁 佩佩",
    "iberia": "棘刺 溯光星源 流明 蓝毒",
    "ursus": "真理 奥尔佳 冻河 角峰 初雪 雪猎",
    "kjerag": "角峰 雪猎 初雪",
    "siracusa": "拉普兰德 复奏 奥斯塔",
    "vision": "空弦 凯瑟琳",
    "yan": "截云 仇白 黍"
}
MODE="mode_multi_abyss"
DATA=GameData(NEWSIM_CATALOG).for_mode(MODE)


def roster(sid,names=None):
    names=(names or CASES[sid]).split()
    live=Fixture(names[0],style=sid,joint=True)
    live.gd=DATA
    live.state.mode_id=live.model_state["config"]["modeId"]=MODE
    own=live.model_state["self"]
    board=[dict(card(n,i+1),row=9,col=i+2,dir="RIGHT") for i,n in enumerate(names)]
    own.update(board=board,deployCount=len(board),deployCap=len(board),funds=2,
               deployTiles={f"{p['row']},{p['col']}":"melee" for p in board},
               bonds=[dict(b,layers=87) for b in derive_bonds(board,DATA)])
    live.observed=deepcopy(live.model_state)
    return live


def hidden(spare="仇白", *, lock=False, bench=True, target=1):
    live=roster("assist","帕拉斯 白铁 卡达 镜匠 泡泡 初雪 角峰 至简")
    view=live.model_state
    own=view["self"]
    stage="act3autochess_m01"
    live.req.update(style="assist",commander=final.BAND,modeId=MODE)
    live.state.band_id=final.BAND
    live.state.stage_id=stage
    live.state.reconnecting=False
    view["match"].update(round=14,stageId=stage)
    tiles=layout_tiles(DATA.stage(stage),"bossLeft")
    for p,k in zip(own["board"],tiles):
        p["row"],p["col"]=map(int,k.split(","))
    own.update(deployTiles=tiles,deployField="bossLeft",lp=16,funds=5,bandId=final.BAND)
    own["hand"][9]=card(spare,9)
    prior=dict(decision="prep",command=dict(name="ready"),round=14,commandId="prev",state=deepcopy(view),
               result=dict(submitted=True,startedRound=14,readyProof=dict(
                   modeId=MODE,round=14,signal="Battle.LeaderActive",confirmedPrompt=False,clicks=1,
                   hudSeconds=[31,30],clickBudgetMs=29000)))
    live.state.round=14
    final.observe(live,prior)
    assert live._formed_last
    live.state.round=live.state.prep_round=live.state.holdings_round=live.state.clock_round=15
    live.backend.turn=(0,15)
    view["match"]["round"]=15
    live.row.update(round=15,timeLeftSec=110,reserveSec=65.7)
    live.observed=deepcopy(view)
    if lock:
        live.backend.benched.add(9)
    if bench:
        live.bench(target)
    return live,prior


class TestFormationGuard(unittest.TestCase):
    def test_coverage(self):
        self.assertEqual(set(CASES),JOINT_STYLES)
        self.assertEqual(STYLES|JOINT_STYLES,{k for k,v in STYLES_BY_ID.items() if v["status"]=="rules"})

    def test_same_round_rescan_blocks_disputed_core_sale_and_bench(self):
        for sid in sorted(STYLES|JOINT_STYLES):
            for mode in sorted(MULTI_MODES):
                with self.subTest(style=sid,mode=mode):
                    name=STYLES_BY_ID[sid]["core"][0]
                    live=Fixture(name,style=sid,joint=True)
                    live.state.band_id="band_bonus"
                    live.state.mode_id=live.model_state["config"]["modeId"]=mode
                    before=_before_scan(live)
                    # Simulate a new tracker. A single unchanged tile now
                    # names a non-core operator under a different local UID.
                    before["track"]["board"]["9,3"]["uid"]=41
                    live.model_state["self"]["board"][0].update(card("霜叶",1))
                    report={}
                    _record_conflicts(live,before,live.model_state,report)
                    self.assertEqual(report,{"coreConflicts":{1:name}})
                    for action in ("sell","bench"):
                        if action=="bench":
                            live.bench()
                        command=deepcopy(live.command)
                        with self.assertRaisesRegex(ValueError,"身份冲突"):
                            protect_core(live)
                        self.assertEqual(command,live.command)
                        live.guard.check.assert_not_called()

    def test_rescan_respects_mode_style_hand_and_unique_tile(self):
        for case in ("solo","unknown","study","disabled","mode","round","hand","tile","two","unchanged"):
            with self.subTest(case=case):
                sid="meter" if case=="study" else "sargon"
                live=Fixture(STYLES_BY_ID[sid]["core"][0],style=sid,joint=True)
                live.state.band_id="band_bonus"
                view=live.model_state
                own=view["self"]
                own["bandId"]=live.state.band_id
                style=dict(live.style)
                if case in ("solo","unknown"):
                    live.state.mode_id=view["config"]["modeId"]="mode_single_18" if case=="solo" else "mode_multi_future"
                before=_before_scan(live)
                if case!="unchanged":
                    own["board"][0].update(card("霜叶",1))
                if case=="mode": view["config"]["modeId"]=MODE
                elif case=="round": view["match"]["round"]+=1
                elif case=="hand": own["hand"][0]=card("白铁",10)
                elif case=="tile": own["board"][0]["row"]-=1
                elif case=="two": own["board"][1].update(card("白铁",2))
                elif case=="disabled": style["status"]="study"
                self.assertEqual(reconnect_conflicts(before,view,DATA.raw["chess"],style),{})

    def test_last_copy_receipt(self):
        for sid in CASES:
            with self.subTest(sid=sid):
                live=roster(sid)
                self.assertTrue(protect_core(live))
                self.assertEqual(live.row["coreGuard"]["reason"],"jointFormationLoss")
                self.assertEqual(live.row["proposedCommand"],dict(name="sell",uid=1))
                self.assertEqual(live.backend.counts["sells"],0)
                self.assertEqual(live.command,dict(name="end"))
                self.assertFalse(protect_core(live))
                event=live.receipt()
                self.assertTrue(observe_core_guard(live,event))
                self.assertEqual(event["coreGuard"]["status"],"confirmed")

    def test_last_distinct_bond_member_with_empty_bench(self):
        # Snow Hunter is not one of the four named core picks. Without her
        # these six operators lose the Kjerag half of the completed lineup.
        names="雪猎 角峰 哈洛德 拉普兰德 伺夜 斥罪"
        for golden in (False, True):
            for extra,expected in (("",True),(" 极光",False),(" 雪猎",False)):
                live=roster("xiexu",names+extra)
                self.assertNotIn("雪猎",live.style["core"])
                for view in (live.model_state,live.observed):
                    view["self"]["board"][0].update(card("雪猎",1,golden))
                with self.subTest(golden=golden,extra=extra):
                    self.assertEqual(protect_core(live),expected)
                    self.assertEqual(live.backend.counts["sells"],int(not expected))
                    if expected:
                        self.assertEqual(live.row["coreGuard"]["reason"],"jointBondLoss")
                        self.assertTrue(observe_core_guard(live,live.receipt()))

    def test_non_core_member_does_not_override_unknown_or_recoverable_sales(self):
        for case in ("spare","items","stale","boolean","conflict","funds","spareBench"):
            live=roster("xiexu","雪猎 角峰 哈洛德 拉普兰德 伺夜 斥罪")
            own=live.model_state["self"]
            if case=="spare": own["hand"][0]=card("极光",10)
            if case=="items": own["board"][3]["items"]=["item"]
            if case=="funds": own["funds"]=3
            if case=="stale": next(b for b in own["bonds"] if b["active"])["tier"]=99
            if case=="boolean":
                next(b for b in own["bonds"] if b["active"])["active"]=1
            if case=="spareBench":
                own["hand"][3]=card("极光",10)
                live.bench()
            with self.subTest(case=case):
                original=deepcopy(live.command)
                self.assertFalse(protect_core(live,conflicts={3:"哈洛德"} if case=="conflict" else {}))
                self.assertEqual(live.command,original)

    def test_no_interference(self):
        for sid in CASES:
            for reason in ("spare","benchFielded","waiting","funds","reconnect","off","incomplete","bad_count",
                           "dirty","unknown","empty","other","solo","item","no_layer","earlier","malformed"):
                with self.subTest(sid=sid,reason=reason):
                    live=roster(sid)
                    own=live.model_state["self"]
                    main=next(b for b in own["bonds"] if b["bondId"]==live.style["main"])
                    if reason=="spare": own["hand"][1]=card(CASES[sid].split()[0],11)
                    elif reason=="benchFielded":
                        live.bench()
                        live.backend.fielded.add(1)
                    elif reason=="waiting": live.state.pending_action="ongoing"
                    elif reason=="funds": own["funds"]=live.observed["self"]["funds"]=3
                    elif reason=="reconnect": live.state.reconnecting=True
                    elif reason=="off": main["active"]=False
                    elif reason=="incomplete": own["deployCap"]+=1
                    elif reason=="bad_count": main["count"]+=1
                    elif reason=="dirty": live.state.dirty_areas={"hand"}
                    elif reason=="unknown": main["layerReadFailed"]=True
                    elif reason=="empty": own["board"].pop()
                    elif reason=="other": live.req["mode"]="solo"
                    elif reason=="solo": live.a.multi=False
                    elif reason=="item": own["board"][0]["items"]=["test"]
                    elif reason=="no_layer": main["layers"]=0
                    elif reason=="earlier": live.state.round=9
                    elif reason=="malformed": own["board"][0]["id"]="unknown"
                    cmd=deepcopy(live.command)
                    self.assertFalse(protect_core(live))
                    self.assertEqual(live.command,cmd)
                    self.assertEqual(live.backend.counts["sells"],1)

    def test_withdrawal_recomputes_field_and_hand(self):
        cases=[(sid,None,"jointFormationLoss") for sid in CASES]
        cases.append(("xiexu","雪猎 角峰 哈洛德 拉普兰德 伺夜 斥罪","jointBondLoss"))
        for sid,names,reason in cases:
            with self.subTest(sid=sid,names=names):
                live=roster(sid,names)
                live.bench()
                live.backend.benched.add(99)
                before=deepcopy(live.model_state)
                # Vision keeps both members and the bond after withdrawal.
                if sid=="vision":
                    self.assertFalse(protect_core(live))
                    self.assertEqual(live.backend.benched,{1,99})
                    continue
                self.assertTrue(protect_core(live))
                self.assertEqual(live.row["coreGuard"]["reason"],reason)
                self.assertEqual(live.backend.benched,{99})
                self.assertEqual(live.backend.counts["sells"],1)
                self.assertEqual(before,live.model_state)
                row=live.receipt()
                self.assertTrue(observe_core_guard(live,row))
                self.assertTrue(_formation_evidence(row,[row],sid,MODE))
                for change in (lambda r:r["proposedCommand"].update(uid=2),
                               lambda r:r["proposedCommand"].update(dir="LEFT"),
                               lambda r:r["alphaArk"]["action"]["to"].update(idx=1),
                               lambda r:r["coreGuard"].update(reason="finalFormationLoss")):
                    bad=deepcopy(row)
                    change(bad)
                    self.assertFalse(_formation_evidence(bad,[bad],sid,MODE))

    def test_hidden_legal_refill_and_withdrawal_proof(self):
        for spare,target,expected in (("仇白",1,True),("帕拉斯",1,False),("迷迭香",1,True),
                                      ("迷迭香",2,False),("仇白",2,True)):
            with self.subTest(spare=spare,target=target):
                live,prior=hidden(spare,target=target)
                self.assertEqual(protect_core(live),expected)
                if not expected:
                    self.assertEqual(live.command["name"],"move")
                    continue
                row=live.receipt()
                self.assertTrue(observe_core_guard(live,row))
                self.assertTrue(_formation_evidence(row,[prior,row],"assist",MODE))
                for change in (lambda r:r["proposedCommand"].update(uid=9),
                               lambda r:r["proposedCommand"].update(dir="DOWN"),
                               lambda r:r["alphaArk"]["action"]["to"].update(idx=1),
                               lambda r:r["coreGuard"].update(reason="jointFormationLoss"),
                               lambda r:r.update(timeLeftSec=71),
                               lambda r:r["state"]["self"].update(deployTiles={})):
                    bad=deepcopy(row)
                    change(bad)
                    self.assertFalse(_formation_evidence(bad,[prior,bad],"assist",MODE))

    def test_full_xiexu_formation_needs_current_turn_withdrawal_of_exact_twin(self):
        def instance():
            live=roster("xiexu")
            own=live.model_state["self"]
            own["bandId"]=live.state.band_id="band_bond"
            live.state.stage_id=live.model_state["match"]["stageId"]="act3autochess_m01"
            tiles=layout_tiles(DATA.stage(live.state.stage_id),"normal")
            for p,k in zip(own["board"],tiles):
                p["row"],p["col"]=map(int,k.split(","))
            own.update(deployField="normal",deployTiles=tiles)
            own["hand"][9]=card("角峰",9)
            live.observed=deepcopy(live.model_state)
            live.backend.benched.add(9)
            live.row["replacementWindow"]=dict(uid=1,count=len(own["board"]),cap=len(own["board"]),
                                               source="sell",spare=False)
            return live

        live=instance()
        self.assertTrue(protect_core(live))
        self.assertEqual(live.backend.counts["sells"],0)
        self.assertEqual(live.command,dict(name="end"))
        row=live.receipt()
        self.assertTrue(observe_core_guard(live,row))
        prev=deepcopy(row["state"])
        pos=prev["self"]["board"][-1]
        pos.update(prev["self"]["hand"][9])
        prev["self"]["hand"][9]=None
        to=dict(area="hand",idx=0)
        move=dict(decision="prep",round=11,commandId="withdraw",state=prev,
                  command=dict(name="move",uid=9,to=to,dir="RIGHT"),
                  alphaArk=dict(ok=True,action=dict(kind="bench",uid=9,to=to)),
                  result=dict(submitted=True,stageId=prev["match"]["stageId"],name="角峰",
                              row=pos["row"],col=pos["col"],handSlot=9))
        self.assertTrue(_formation_evidence(row,[move,row],"xiexu",MODE))
        for earlier in ([],[move,dict(decision="reconnect",round=11)],[dict(move,round=10)],
                        [dict(move,result=dict(move["result"],handSlot=0))]):
            self.assertFalse(_formation_evidence(row,earlier+[row],"xiexu",MODE))
        for change in (lambda x:x.backend.benched.clear(),
                       lambda x:x.row["replacementWindow"].update(spare=True),
                       lambda x:x.model_state["self"].update(funds=5),
                       lambda x:x.model_state["self"]["hand"][9].update(card("初雪",9)),
                       lambda x:x.model_state["self"]["hand"][9].update(items=["item"])):
            candidate=instance()
            change(candidate)
            candidate.observed=deepcopy(candidate.model_state)
            self.assertFalse(protect_core(candidate))

    def test_hidden_same_turn_locked_copy_requires_independent_receipt(self):
        for bench in (False,True):
            live,prior=hidden("帕拉斯",lock=True,bench=bench)
            self.assertTrue(protect_core(live))
            self.assertEqual(live.backend.benched,{9})
            self.assertEqual(live.backend.counts["sells"],int(bench))
            row=live.receipt()
            self.assertTrue(observe_core_guard(live,row))
            self.assertFalse(_formation_evidence(row,[prior,row],"assist",MODE))
            prev=deepcopy(row["state"])
            own=prev["self"]
            pos=own["board"][-1]
            pos.update(own["hand"][9])
            own["hand"][9]=None
            to=dict(area="hand",idx=0)
            move=dict(decision="prep",round=15,commandId="withdraw",state=prev,
                      command=dict(name="move",uid=9,to=to,dir="RIGHT"),
                      alphaArk=dict(ok=True,action=dict(kind="bench",uid=9,to=to)),
                      result=dict(submitted=True,stageId=prev["match"]["stageId"],name="帕拉斯",
                                  row=pos["row"],col=pos["col"],handSlot=9))
            self.assertTrue(_formation_evidence(row,[prior,move,row],"assist",MODE))
            for change in (lambda r:r["result"].update(handSlot=0),
                           lambda r:r["result"].update(submitted=False),
                           lambda r:r["command"].update(uid=8),
                           lambda r:r.update(round=14),
                           lambda r:r["state"]["self"]["board"][-1].update(id=card("白铁",9)["id"])):
                bad=deepcopy(move)
                change(bad)
                self.assertFalse(_formation_evidence(row,[prior,bad,row],"assist",MODE))

    def test_last_seven_seconds_above_reserve_allow_only_direct_ready(self):
        from test_desktop_core_guard import ready
        from desktop_joint_audit import _core_evidence
        for bench in (True,False):
            for left in (65.71,69,72.69):
                with self.subTest(bench=bench,left=left):
                    live,prior=hidden(bench=bench)
                    live.row.update(timeLeftSec=left)
                    self.assertTrue(protect_core(live))
                    self.assertEqual(live.command,{"name":"ready"})
                    row=dict(live.row,result=ready(15))
                    self.assertTrue(observe_core_guard(live,row))
                    self.assertTrue(_core_evidence(row,[prior,row],"assist",MODE))
                    for change in (lambda r:r.update(command={"name":"end"}),
                                   lambda r:r.update(timeLeftSec=65.7),
                                   lambda r:r.update(reserveSec=False),
                                   lambda r:r.update(timeLeftSec=float("nan"))):
                        bad=deepcopy(row)
                        change(bad)
                        self.assertFalse(_formation_evidence(bad,[prior,bad],"assist",MODE))
                    if bench:
                        bad=deepcopy(row)
                        bad["proposedCommand"]["to"]["idx"]=False
                        self.assertFalse(_formation_evidence(bad,[prior,bad],"assist",MODE))
            live,_=hidden("帕拉斯",bench=bench)
            live.row.update(timeLeftSec=69)
            self.assertFalse(protect_core(live))
        self.assertFalse(final.ready_only(dict(timeLeftSec=72.7,reserveSec=65.7)))

    def test_hidden_ambiguous_or_expired_withdrawal_unchanged(self):
        for change in (lambda l:setattr(l,"_formed_last",None),
                       lambda l:setattr(l.backend,"turn",(0,14)),
                       lambda l:l.row.update(timeLeftSec=65.7),
                       lambda l:l.backend.fielded.add(1),
                       lambda l:l.observed["self"].update(bonds=[]),
                       lambda l:l.model_state["self"].update(deployTiles={})):
            live,_=hidden()
            change(live)
            self.assertFalse(protect_core(live))
            self.assertEqual(live.command["name"],"move")
            self.assertEqual(live.backend.benched,{1})

    def test_no_break_or_not_yet_formed(self):
        for sid,names in [("sargon","鸿雪 森蚺 佩佩"),
                          ("siracusa","奥斯塔 复奏 拉普兰德 伺夜"),
                          ("xiexu","奥斯塔 拉普兰德 复奏 角峰"),
                          ("victoria","涤火杰西卡 水灯心 凯瑟琳 白铁 烛煌 哈洛德 青枳"),
                          ("yan","仇白 截云 黍 烛煌")]:
            with self.subTest(sid=sid):
                self.assertFalse(protect_core(roster(sid,names)))


if __name__=="__main__":
    unittest.main()
