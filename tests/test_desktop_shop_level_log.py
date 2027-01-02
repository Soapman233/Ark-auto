"""Replay the ordered shop upgrade proof from source and extracted releases."""
from copy import deepcopy
import os
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT",ROOT))/"tools"))
from desktop_shop_level import VERIFIED, audit

MODE = "mode_multi_abyss"


def sequence(price=7):
    before = dict(round=8,funds=9,level=4)
    after = dict(round=8,funds=9-price,level=5)
    shop = dict(rewardPhase=False,slots=[{}],level=4,upgradePrice=price)
    view = dict(config=dict(modeId=MODE),match=dict(round=8,stageId="m1"),self=dict(funds=9,shop=shop))
    order = dict(decision="prep",commandId="a",command=dict(name="level"),round=8,t=2,state=view,
                 result=dict(action="level",clicked=True,estimated=True,before=before,after=after))
    proof = dict(decision=VERIFIED,screen="preparation",round=8,t=3,
                 result=dict(sourceCommandId="a",modeId=MODE,stageId="m1",price=price,
                             actions=12,reads=2,after=deepcopy(after)))
    return [order,proof]


class Proof(unittest.TestCase):
    def test_verified(self):
        self.assertTrue(audit(sequence(),MODE,4))
        self.assertTrue(audit(sequence(0),MODE,4))
        self.assertTrue(audit([],MODE,4))

    def test_pc_proof_has_to_match_the_source(self):
        a,b = sequence()
        a["state"]["self"]["shop"]["rewardPhase"] = None
        a["levelSource"] = "pc-blue-level-v1"
        self.assertFalse(audit([a,b],MODE,4,"pc"))
        b["result"]["levelSource"] = b["result"]["afterSource"] = a["levelSource"]
        self.assertTrue(audit([a,b],MODE,4,"pc"))
        self.assertFalse(audit([a,b],MODE,4,"adb"))
        self.assertFalse(audit([a,b],MODE,4))
        b["result"]["freeObserved"] = True
        self.assertFalse(audit([a,b],MODE,4,"pc"))
        a,b = sequence(0)
        a["state"]["self"]["shop"]["level"] = a["result"]["before"]["level"] = 1
        a["result"]["after"]["level"] = b["result"]["after"]["level"] = 2
        b["result"]["freeObserved"] = True
        self.assertTrue(audit([a,b],MODE,4,"pc"))
        self.assertFalse(audit([a,b],MODE,4,"adb"))

    def test_zero_and_tier_are_specific_to_their_frames(self):
        a,b = sequence(0)
        a["levelSource"] = "pc-blue-level-v1"
        a["state"]["self"]["shop"]["rewardPhase"] = None
        a["state"]["self"]["shop"]["level"] = a["result"]["before"]["level"] = 1
        a["result"]["after"]["level"] = b["result"]["after"]["level"] = 2
        tier = "pc-blue-tier-II-v1"
        b["result"].update(freeObserved=True,levelSource=a["levelSource"],afterSource=a["levelSource"],
                           freeTierSource=tier,afterTierSource=tier,priceSource="pc-blue-free-I-v1")
        self.assertTrue(audit([a,b],MODE,4,"pc"))
        b["result"]["freeRetry"] = True
        self.assertTrue(audit([a,b],MODE,4,"pc"))
        for bad in (1,None,False,"True"):
            end = deepcopy(b)
            end["result"]["freeRetry"] = bad
            self.assertFalse(audit([a,end],MODE,4,"pc"))
        for key in ("afterSource","levelSource","freeObserved"):
            end = deepcopy(b)
            del end["result"][key]
            self.assertFalse(audit([a,end],MODE,4,"pc"))
        for bad in (dict(beforeTierSource=tier),dict(quoteTierSource=tier),dict(priceSource=tier)):
            end = deepcopy(b)
            end["result"].update(bad)
            self.assertFalse(audit([a,end],MODE,4,"pc"))
        a,b = sequence(4)
        a["levelSource"] = "pc-blue-level-v1"
        a["state"]["self"]["shop"]["rewardPhase"] = None
        a["state"]["self"]["shop"]["level"] = a["result"]["before"]["level"] = 2
        a["result"]["after"]["level"] = b["result"]["after"]["level"] = 3
        b["result"].update(levelSource=a["levelSource"],beforeTierSource=tier,quoteTierSource=tier)
        self.assertTrue(audit([a,b],MODE,4,"pc"))
        b["result"]["afterTierSource"] = tier
        self.assertFalse(audit([a,b],MODE,4,"pc"))

    def test_pc_preview_is_bound_to_this_tier_and_order(self):
        a,b = sequence()
        a["pcConfirmTier"] = 5
        a["pcConfirmRetry"] = True
        b["result"].update(pcConfirmTier=5,pcConfirmRetry=True)
        self.assertTrue(audit([a,b],MODE,4,"pc"))
        self.assertFalse(audit([a,b],MODE,4,"adb"))
        for wrong in (dict(pcConfirmTier=4),dict(pcConfirmTier=True),dict(pcConfirmRetry=1),
                      dict(pcConfirmRetry=False),dict(freeObserved=True)):
            end = deepcopy(b)
            end["result"].update(wrong)
            self.assertFalse(audit([a,end],MODE,4,"pc"))
        for row in (0,1):
            start,end = deepcopy([a,b])
            del (start if row==0 else end["result"])["pcConfirmTier"]
            self.assertFalse(audit([start,end],MODE,4,"pc"))
            start,end = deepcopy([a,b])
            del (start if row==0 else end["result"])["pcConfirmRetry"]
            self.assertFalse(audit([start,end],MODE,4,"pc"))
        self.assertFalse(audit([dict(a,pcConfirmRetry=1),b],MODE,4,"pc"))
        del a["pcConfirmRetry"],b["result"]["pcConfirmRetry"]
        self.assertTrue(audit([a,b],MODE,4,"pc"))
        a["pcConfirmTier"] = b["result"]["pcConfirmTier"] = 2
        self.assertFalse(audit([a,b],MODE,4,"pc"))

    def test_proof_is_unique_and_ordered(self):
        a,b = sequence()
        for rows in ([a],[b],[b,a],[a,b,b],[a,b,a,b],[a,a,b],
                     [a,dict(round=8,t=2.4,decision="reconnect",screen="preparation"),b],
                     [a,dict(round=8,t=2.6,decision="prep",screen="preparation"),b]):
            self.assertFalse(audit(rows,MODE,4))
        self.assertFalse(audit([a,b],MODE,2.9))
        self.assertFalse(audit([a,b],"mode_multi_funny",4))
        self.assertFalse(audit([dict(decision="shop level recovery")],MODE,4))

    def test_binding(self):
        for i,path,value in ((0,"state.self.shop.rewardPhase",True),(0,"state.self.shop.levelPreview",True),
                             (0,"result.before.funds",10),(0,"result.clicked",1),(0,"result.estimated",False),
                             (0,"state.self.shop.upgradePrice",6),(1,"result.modeId","other"),
                             (1,"result.sourceCommandId","b"),(1,"result.after.level",4),
                             (1,"result.after.funds",9),(1,"result.price",8),(1,"result.reads",True),
                             (1,"result.reads",3),(1,"round",9),(1,"t",1),(1,"result.stageId","m2")):
            data = sequence()
            keys = path.split(".")
            obj = data[i]
            for k in keys[:-1]:
                obj = obj[k]
            obj[keys[-1]] = value
            self.assertFalse(audit(data,MODE,4),path)


if __name__=="__main__":
    unittest.main()
