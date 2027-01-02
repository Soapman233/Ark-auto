"""Offline PC/ADB upgrade checks. The native callbacks and OCR results are synthetic."""
from contextlib import contextmanager
from copy import deepcopy
import json
import os
from pathlib import Path
import sys
from time import perf_counter
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path.insert(0, str(APP / "tools"))
import desktop_shop_debit as debit
import desktop_shop_level as level
from desktop_shop_recovery import ShopRecovery

PREP = "Screen.ReadPreparation"
MODE = "mode_multi_abyss"
STAGE = "act3autochess_m01"
DEVICES = ("pc", "adb")


def view(tier, funds, price):
    card = dict(kind="chess", id="A", sold=False, price=2)
    return dict(match=dict(round=7, stageId=STAGE), config=dict(modeId=MODE),
                self=dict(bandId="band_amiya", funds=funds, deployCount=3,
                          shop=dict(level=tier, upgradePrice=price, rewardPhase=False, slots=[card])))


def button(tier):
    return 2 if tier == 1 else 1 if tier <= 3 else 0


class Frame:
    shape = (720, 1280, 3)

    def __init__(self, tier, price, center=None):
        self.status = (7, tier, 10)
        self.priced_tier = tier
        self.price, self.reward = price, False
        self.confirm = [] if center is None else [NS(box=(center-20, 650, 40, 22))]
        self.seconds = "42" if center is None else "41"
        self.title = "终极模拟"

    def rows(self, key, **kw):
        if key == "Screen.Mode":
            return [NS(text=self.title, score=.99)]
        assert key == "Shop.ConfirmLevelText"
        if kw.get("roi")==[0,630,540,71]:
            return getattr(self,"extended",self.confirm)
        return self.confirm

    def text(self, key, *, min_score):
        assert key == "Screen.PrepSeconds" and min_score >= .95
        return self.seconds


@contextmanager
def recognition(tasker, name, gate):
    assert name == "ArkShopControl"
    tasker.gate = gate
    try:
        yield
    finally:
        tasker.gate = None


class Native:
    """Only replace the upstream task, receipt and passive screen read."""
    def io_level(self):
        level.level_task(self, self.task, self.tasker, self.entry, self.override)
        self.state.shop_level_uncertain = True
        self.state.pending_upgrade_round = self.state.round
        self.reader.shop_level_hint = None
        self._receipt(self.receipt)

    def task(self, tasker, entry, options):
        self.options = options
        first = options[f"Shop.UpgradeKnown.{self.index}"]
        quote = first["all_of"][-1]
        confirm, *observed, reject = first["next"]
        def check(node, frame):
            arg = NS(custom_recognition_param=json.dumps(options[node]["custom_recognition_param"]),
                     image=frame)
            return tasker.gate.analyze(None, arg)
        for node, frame in ((quote, self.first), (confirm, self.confirm)):
            if not check(node, frame):
                if node==confirm and observed and check(observed[0],frame):
                    if observed[0]==level._PAID_WAIT:
                        wait = options[observed[0]]
                        assert "action" not in wait and wait["max_hit"]==1
                        assert wait["next"]==[confirm,reject] and wait["post_delay"]==200
                        self.waited()
                        if check(confirm,self.next_frame):
                            self.approved.append(confirm)
                        else:
                            assert check(reject,self.next_frame)
                        return
                    self.assert_no_input = "action" not in options[observed[0]]
                    assert options[observed[0]]["next"] == ["Shop.Submitted"]
                    return
                if node==confirm and len(observed)==2 and check(observed[1],frame):
                    wait = options[observed[1]]
                    retry,stop = wait["next"]
                    assert stop==reject and wait["post_delay"]==540
                    assert options[retry]["next"]==["Shop.Submitted"]
                    assert all("action" not in item and item["max_hit"]==1 for item in (wait,options[retry]))
                    self.waited()
                    if check(retry,self.next_frame):
                        return
                assert options[reject]["action"] == "StopTask" and check(reject, frame)
                return
            self.approved.append(node)
            if len(self.approved) == 1:
                self.between()

    def _receipt(self, result):
        self.state.actions += 1

    def io_read(self, entry):
        assert entry == PREP
        self.reads += 1
        self.observed = self.frames.pop(0)
        self.before_apply()
        self.state.shop_level = self.reader.shop_level_hint = self.observed["self"]["shop"]["level"]
        self.state.shop_level_round = self.observed["match"]["round"]
        self.state.pending_upgrade_round = None
        self.state.shop_level_uncertain = False
        self.after_read()
        return self.reads


class Session(ShopRecovery, Native):
    def __init__(self, device, tier=4, price=3, name="level"):
        self.a, self.req = NS(multi=True), dict(device=device, mode="joint")
        self.state = NS(game=1, round=7, clock_round=7, prep_round=7, holdings_round=7,
                        dirty_areas=set(), actions=2, mode_id=MODE, stage_id=STAGE, band_id="band_amiya",
                        shop_level=tier, shop_level_round=7, shop_level_uncertain=False,
                        reconnecting=False, pending_upgrade_round=None, _deadline=perf_counter()+50)
        self.gd = NS(mode={"rounds":{"7":{"prepTime":90}}}, boss_round=14, hidden_round=15)
        self.guard = NS(check=lambda: None, pc=device=="pc")
        self.clock = NS(layout_reserve=lambda *a, **kw: 12)
        self.stop_event = None
        self.reader = NS(mode_id_hint=MODE, shop_level_hint=tier)
        self.track = NS(deployed_chess_count=lambda: 3)
        self.facts = dict(multi=True, screen="preparation", command=name)
        self.command = dict(name=name)
        self.observed = view(tier, 10, price)
        self.model_state = deepcopy(self.observed)
        self.row = dict(decision="prep", commandId="a"*32, round=7, command=dict(self.command),
                        state=deepcopy(self.model_state), timeLeftSec=50, reserveSec=12)
        self.receipt = dict(action="level", clicked=True, estimated=True,
                            before=dict(round=7, level=tier, funds=10),
                            after=dict(round=7, level=tier+1, funds=10-price))
        self.links = [dict(name="Scene.Command", anchor=True)]
        resource = NS(get_node_data=lambda node: {"next":self.links})
        self.tasker = NS(screen_recognizers=NS(desktop_wait_owner=self, resource=resource))
        self.index = button(tier)
        self.entry, self.override = f"Shop.RequestUpgrade.{self.index}", None
        center = {"pc":(182,328,474), "adb":(63,225,387)}[device][self.index]
        self.first, self.confirm = Frame(tier, price), Frame(tier, price, center)
        self.frames = [view(tier+1, 10-price, 5)]
        self.approved, self.logs, self.reads = [], [], 0
        self.between = self.before_apply = self.after_read = lambda: None

    def prep_deadline(self):
        return self.state._deadline

    def start_prep_timer(self, rnd, now, seconds):
        assert rnd == self.state.round
        self.state._deadline = min(self.state._deadline, now+seconds)

    def log(self, row):
        self.logs.append(row)


class ShopLevelTests(unittest.TestCase):
    def setUp(self):
        modules = {
            "harness.core.modes": NS(MODE_BY_LABEL={"终极模拟":MODE}),
            "harness.screen.read": NS(upgrade_index=button, shop_reward_phase=lambda f: f.reward,
                                      shop_upgrade_price=lambda f, level: f.price if level == f.priced_tier else None),
            "harness.screen.native": NS(Frame=lambda context, image: image),
            "harness.screen.session": NS(task_recognition=recognition),
            "harness.screen.shop": NS(shop_status=lambda f, hint: f.status),
        }
        stub = patch.dict(sys.modules, modules)
        stub.start()
        self.addCleanup(stub.stop)

    def test_exact_debit_and_fresh_tier_required_on_both_devices(self):
        for device in DEVICES:
            for tier, price, name in ((1, 0, "level"), (2, 3, "g.levelUp"), (5, 10, "level")):
                with self.subTest(device=device, tier=tier):
                    s = Session(device, tier, price, name)
                    s.io_level()
                    self.assertEqual(len(s.approved), 2)
                    self.assertLessEqual(s.prep_deadline()-perf_counter(), 41)
                    self.assertEqual(s.logs, [])
                    with self.assertRaises(RuntimeError):
                        debit.require_clear(s)
                    self.assertEqual(s.io_read(PREP), 1)
                    debit.require_clear(s)
                    self.assertEqual(s.logs[0]["decision"], level.VERIFIED)
                    proof = s.logs[0]["result"]
                    self.assertEqual(proof["after"], s.receipt["after"])
                    self.assertEqual((proof["price"], proof["reads"], proof["actions"]), (price, 1, 3))
                    self.assertEqual(proof["sourceCommandId"], s.row["commandId"])
                    if tier == 1 and device == "pc":
                        self.assertEqual(s.options["Shop.ConfirmLevelText"]["roi"], [0,630,540,71])

    def test_free_tier_two_does_not_confirm_a_second_time(self):
        s = Session("pc",1,0)
        s.confirm = Frame(2,8)
        s.io_level()
        self.assertEqual(len(s.approved),1)
        self.assertTrue(s.assert_no_input)
        self.assertEqual(s.logs,[])
        s.io_read(PREP)
        self.assertTrue(s.logs[0]["result"]["freeObserved"])
        for device,tier,price,hud in (("pc",1,0,(7,2,9)),("pc",1,0,(7,3,10)),("pc",1,0,(6,2,10)),
                                      ("adb",1,0,(7,2,10)),("pc",1,2,(7,2,8)),("pc",2,0,(7,3,10))):
            s = Session(device,tier,price)
            s.confirm = Frame(hud[1],8)
            s.confirm.status = hud
            with self.assertRaises(RuntimeError):
                s.io_level()
            self.assertEqual(len(s.approved),1)
            self.assertFalse(s.logs)

    def test_blue_quote_and_post_read_bound_to_own_observation(self):
        def sample():
            s = Session("pc")
            for state in (s.observed,s.model_state,s.row["state"],s.frames[0]):
                state["self"]["shop"]["rewardPhase"] = None
            s.first.reward = None
            def read_shop(frame,shop):
                return True
            s.reader.read_shop = read_shop
            def before(entry):
                s.reader.read_shop(s.first,s.observed["self"]["shop"])
            level.observe(s,PREP,before)
            self.assertIs(s.reader.read_shop,read_shop)
            return s
        with patch("desktop_pc_shop_phase.confirmed",return_value=True):
            s = sample()
            s.io_level()
            self.assertEqual(len(s.approved),2)
            def after():
                frame = Frame(5,5)
                frame.status = (7,5,7)
                s.reader.read_shop(frame,s.observed["self"]["shop"])
            s.after_read = after
            s.io_read(PREP)
            proof = s.logs[0]["result"]
            self.assertEqual(proof["levelSource"],"pc-blue-level-v1")
            self.assertEqual(proof["afterSource"],proof["levelSource"])
            for change in (lambda s:setattr(s,"observed",deepcopy(s.observed)),
                           lambda s:setattr(s,"_desktop_ready_epoch",1),
                           lambda s:s.observed["self"]["shop"]["slots"].clear(),
                           lambda s:setattr(s.state,"actions",3)):
                s = sample()
                change(s)
                with self.assertRaises(RuntimeError):
                    s.io_level()
                self.assertFalse(s.approved)

    def test_blue_free_and_printed_tier_need_three_fresh_reads(self):
        def sample():
            s = Session("pc",1,0)
            for state in (s.observed,s.model_state,s.row["state"],s.frames[0]):
                state["self"]["shop"]["rewardPhase"] = None
            s.first.reward = s.first.price = None
            s.confirm = Frame(2,8)
            s.confirm.reward = None
            def original(frame,shop,*,verified_level=None):
                if frame is not s.first:
                    self.assertEqual(verified_level,2)
                return True
            s.reader.read_shop = original
            level.observe(s,PREP,lambda entry:s.reader.read_shop(s.first,s.observed["self"]["shop"]))
            return s
        def status(f,hint):
            return None if f.status[1]==2 and hint is None else f.status
        with patch("desktop_pc_shop_phase.confirmed",return_value=True), \
             patch("desktop_pc_shop_zero.free_price",return_value=True) as zero, \
             patch("desktop_pc_shop_tier.tier",return_value=2) as tier, \
             patch.object(sys.modules["harness.screen.shop"],"shop_status",side_effect=status):
            s = sample()
            s.io_level()
            self.assertEqual(len(s.approved),1)
            self.assertEqual(tier.call_count,1)
            self.assertEqual(zero.call_count,1)
            post = Frame(2,8)
            post.reward = None
            s.before_apply = lambda:s.reader.read_shop(post,s.observed["self"]["shop"])
            s.io_read(PREP)
            self.assertEqual(tier.call_count,2)
            proof = s.logs[0]["result"]
            self.assertEqual(proof["priceSource"],"pc-blue-free-I-v1")
            self.assertEqual(proof["freeTierSource"],"pc-blue-tier-II-v1")
            self.assertEqual(proof["afterTierSource"],proof["freeTierSource"])
            for price in (1,False):
                s = sample()
                s.first.price = price
                with self.assertRaises(RuntimeError):
                    s.io_level()
                self.assertFalse(s.approved)
            self.assertEqual(zero.call_count,1)
            s = sample()
            s.confirm.status = (7,3,10)
            with self.assertRaises(RuntimeError):
                s.io_level()
            self.assertEqual(tier.call_count,2)
            self.assertEqual(len(s.approved),1)
            s = sample()
            s.io_level()
            tier.return_value = None
            s.before_apply = lambda:s.reader.read_shop(post,s.observed["self"]["shop"])
            s.reader.read_shop = lambda *a,**kw: True
            with self.assertRaises(RuntimeError):
                s.io_read(PREP)
            self.assertFalse(s.logs)

    def test_free_flash_one_read_no_second_key(self):
        def sample():
            s = Session("pc",1,0)
            for state in (s.observed,s.model_state,s.row["state"],s.frames[0]):
                state["self"]["shop"]["rewardPhase"] = None
            s.confirm,s.next_frame = Frame(None,None),Frame(2,8)
            s.first.reward = s.confirm.reward = s.next_frame.reward = None
            s.reader.read_shop = lambda *a,**k:True
            s.waited = lambda:None
            level.observe(s,PREP,lambda _:s.reader.read_shop(s.first,s.observed["self"]["shop"]))
            s.before_apply = lambda:s.reader.read_shop(s.next_frame,s.observed["self"]["shop"])
            return s
        def status(frame,hint):
            r,t,g = frame.status
            return frame.status if t else ((r,hint,g) if hint else None)
        with patch("desktop_pc_shop_phase.confirmed",return_value=True), \
             patch("desktop_pc_shop_tier.tier",return_value=None), \
             patch.object(level,"_flash",return_value=True) as flash, \
             patch.object(sys.modules["harness.screen.shop"],"shop_status",side_effect=status):
            s = sample()
            s.io_level()
            self.assertEqual(len(s.approved),1)
            self.assertFalse(s.logs)
            s.io_read(PREP)
            self.assertIs(s.logs[0]["result"]["freeRetry"],True)
            self.assertIs(s.logs[0]["result"]["freeObserved"],True)
            for change in (lambda s:setattr(s.confirm,"status",(7,3,10)),
                           lambda s:setattr(s.confirm,"status",(7,None,8)),
                           lambda s:setattr(s.confirm,"seconds","13"),
                           lambda s:setattr(s,"next_frame",s.confirm),
                           lambda s:setattr(s.next_frame,"status",(7,2,9)),
                           lambda s:setattr(s.next_frame,"status",(8,2,10)),
                           lambda s:setattr(s.next_frame,"status",(7,3,10)),
                           lambda s:setattr(s.next_frame,"seconds","43"),
                           lambda s:setattr(s.next_frame,"reward",False),
                           lambda s:setattr(s.next_frame,"confirm",[NS(box=(455,650,40,22))]),
                           lambda s:setattr(s,"waited",lambda:s.row.update(commandId="different")),
                           lambda s:setattr(s,"waited",lambda:setattr(s.state,"_deadline",0))):
                s = sample()
                change(s)
                with self.assertRaises(RuntimeError):
                    s.io_level()
                self.assertEqual(len(s.approved),1)
                self.assertFalse(s.logs)
            s = sample()
            flash.return_value = False
            with self.assertRaises(RuntimeError):
                s.io_level()
            self.assertEqual(len(s.approved),1)

    def test_paid_confirmation_reads_the_actual_tier_and_both_prompt_regions(self):
        for target in (2,3,1,4,True):
            s = Session("pc",2,8)
            s.confirm.status = (7,target,10)
            if target in (2,3):
                s.io_level()
                s.io_read(PREP)
                self.assertEqual(s.logs[0]["result"]["pcConfirmTier"],target)
                self.assertEqual(s.row["pcConfirmTier"],target)
                self.assertEqual(len(s.approved),2)
            else:
                with self.assertRaises(RuntimeError):
                    s.io_level()
                self.assertEqual(len(s.approved),1)
        right = NS(box=(454,650,40,22))
        for image in ("first","confirm"):
            for preserve in (True,False):
                s = Session("pc",2,8)
                frame = getattr(s,image)
                frame.extended = (frame.confirm if preserve else [])+[right]
                with self.assertRaises(RuntimeError):
                    s.io_level()
                self.assertEqual(len(s.approved),int(image=="confirm"))
                self.assertFalse(s.logs)

    def test_paid_preview_retry_requires_fresh_tier_owner_and_budget(self):
        def status(frame,hint):
            r,t,g = frame.status
            return None if t is None and hint is None else (r,hint if hint is not None else t,g)
        def sample():
            s = Session("pc",2,8)
            s.next_frame = deepcopy(s.confirm)
            s.next_frame.status = (7,3,10)
            s.confirm.status = (7,None,10)
            s.waited = lambda:None
            return s
        with patch.object(sys.modules["harness.screen.shop"],"shop_status",side_effect=status):
            s = sample()
            s.io_level()
            self.assertEqual(len(s.approved),2)
            self.assertFalse(s.logs)
            s.io_read(PREP)
            self.assertIs(s.logs[0]["result"]["pcConfirmRetry"],True)
            self.assertIs(s.row["pcConfirmRetry"],True)
            self.assertEqual(s.logs[0]["result"]["pcConfirmTier"],3)
            for change in (lambda s:setattr(s.confirm,"status",(7,5,10)),
                           lambda s:setattr(s.confirm,"seconds","13"),
                           lambda s:setattr(s.confirm,"price",7),
                           lambda s:setattr(s.confirm,"status",(7,None,8)),
                           lambda s:setattr(s,"next_frame",s.confirm),
                           lambda s:setattr(s.next_frame,"status",(7,5,10)),
                           lambda s:setattr(s.next_frame,"status",(7,3,9)),
                           lambda s:setattr(s.next_frame,"price",7),
                           lambda s:setattr(s.next_frame,"seconds","42"),
                           lambda s:setattr(s.next_frame,"seconds","9"),
                           lambda s:setattr(s.next_frame,"confirm",[]),
                           lambda s:setattr(s,"waited",lambda:setattr(s,"_desktop_ready_epoch",1))):
                s = sample()
                change(s)
                with self.assertRaises(RuntimeError):
                    s.io_level()
                self.assertEqual(len(s.approved),1)
                self.assertFalse(s.logs)

    def test_bad_quote_rejected_before_input(self):
        for device in DEVICES:
            for change in (lambda s: s.observed.update(unread=["self.shop.upgradePrice"]),
                           lambda s: s.observed["self"]["shop"].update(upgradePrice=11),
                           lambda s: s.model_state["self"]["shop"].update(upgradePrice=True),
                           lambda s: s.row["state"]["self"].update(funds=9),
                           lambda s: s.observed["self"]["shop"].update(rewardPhase=True),
                           lambda s: s.links.clear(),
                           lambda s: setattr(s, "entry", "Shop.RequestUpgrade.2"),
                           lambda s: setattr(s, "override", {"extra":True})):
                with self.subTest(device=device, change=change):
                    s = Session(device)
                    change(s)
                    with self.assertRaises(RuntimeError):
                        s.io_level()
                    self.assertEqual(s.approved, [])

    def test_native_frames_must_match_the_order_and_clock(self):
        for device in DEVICES:
            for step in ("first", "confirm"):
                # PC confirmation may already show V for the IV -> V order.
                wrong = 6 if device=="pc" and step=="confirm" else 5
                cases = [dict(status=(8,4,10)), dict(status=(7,4,9)), dict(status=(7,wrong,10)),
                         dict(priced_tier=5),
                         dict(price=2), dict(title="独立模拟"), dict(seconds="12"),
                         dict(seconds="?"), dict(shape=(720,1280,4))]
                if step == "first":
                    cases += [dict(reward=True), dict(confirm=[NS(box=(160,650,40,22))])]
                else:
                    cases += [dict(seconds="43"), dict(confirm=[]), dict(confirm=[NS(box=(455,650,40,22))]),
                              dict(confirm=[NS(box=(160,650,40,22))]*2)]
                for change in cases:
                    with self.subTest(device=device, step=step, change=change):
                        s = Session(device)
                        vars(getattr(s, step)).update(change)
                        with self.assertRaises(RuntimeError):
                            s.io_level()
                        self.assertEqual(len(s.approved), int(step=="confirm"))
                        self.assertEqual(s.state.actions, 2)
                        if step == "confirm":
                            with self.assertRaises(RuntimeError):
                                debit.require_clear(s)

    def test_expiry_and_rebinding_between_presses_or_before_read(self):
        for device in DEVICES:
            for change in (lambda s: setattr(s.state, "_deadline", perf_counter()-1),
                           lambda s: setattr(s.state, "_deadline", perf_counter()+80),
                           lambda s: setattr(s.state, "actions", 9),
                           lambda s: setattr(s, "_desktop_ready_epoch", 1),
                           lambda s: setattr(s, "stop_event", NS(is_set=lambda: True)),
                           lambda s: s.row.update(commandId="b"*32),
                           lambda s: setattr(s, "reader", deepcopy(s.reader))):
                with self.subTest(device=device, change=change):
                    s = Session(device)
                    s.between = lambda: change(s)
                    with self.assertRaises(RuntimeError):
                        s.io_level()
                    self.assertEqual(len(s.approved), 1)
                    s = Session(device)
                    s.io_level()
                    change(s)
                    with self.assertRaises(RuntimeError):
                        s.io_read(PREP)
                    self.assertEqual((s.reads, s.logs), (0, []))

    def test_wrong_estimate_blocks_the_next_order(self):
        for device in DEVICES:
            s = Session(device)
            s.receipt["after"]["funds"] += 1
            with self.assertRaises(RuntimeError):
                s.io_level()
            s.row["commandId"] = "b"*32
            with self.assertRaises(RuntimeError):
                s.io_level()
            self.assertEqual((len(s.approved), s.logs), (2, []))

    def test_one_stale_ordinary_screen_can_only_repeat_the_read(self):
        for device in DEVICES:
            s = Session(device)
            s.io_level()
            s.frames.insert(0, deepcopy(s.observed))
            self.assertEqual(s.io_read(PREP), 2)
            self.assertEqual((len(s.approved), s.state.actions), (2, 3))
            self.assertEqual(s.logs[0]["result"]["reads"], 2)
            debit.require_clear(s)

    def test_unproved_upgrade_keeps_the_session_blocked(self):
        for device in DEVICES:
            for issue in ("wrong round", "short debit", "no tier", "old object", "unread",
                          "reward", "expired during read", "low retry budget", "stale twice"):
                with self.subTest(device=device, issue=issue):
                    s = Session(device)
                    s.io_level()
                    frame = s.frames[0]
                    if issue == "wrong round":
                        frame["match"]["round"] = 8
                    elif issue == "short debit":
                        frame["self"]["funds"] = 8
                    elif issue == "no tier":
                        frame["self"]["shop"]["level"] = 4
                    elif issue == "old object":
                        s.frames.insert(0, s.observed)
                    elif issue == "unread":
                        frame["unread"] = ["self.funds"]
                    elif issue == "reward":
                        frame["self"]["shop"]["rewardPhase"] = True
                    elif issue == "expired during read":
                        s.after_read = lambda: setattr(s.state, "_deadline", perf_counter()-1)
                    elif issue == "low retry budget":
                        s.frames.insert(0, deepcopy(s.observed))
                        s.state._deadline = perf_counter()+16
                    else:
                        s.frames = [deepcopy(s.observed) for _ in range(2)]
                    with self.assertRaises(RuntimeError):
                        s.io_read(PREP)
                    with self.assertRaises(RuntimeError):
                        s.io_read(PREP)
                    with self.assertRaises(RuntimeError):
                        debit.require_clear(s)
                    self.assertEqual(s.reads, 2 if issue=="stale twice" else 1)
                    self.assertEqual((s.logs, len(s.approved)), ([], 2))


if __name__ == "__main__":
    unittest.main()
