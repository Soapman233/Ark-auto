"""Current three-match review with one direct hand sale and two nested END sales."""
from copy import deepcopy
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/"tools"), str(ROOT/"tests")]
import test_joint_review as review
from test_desktop_ready_collisions import make_session
import desktop_joint_audit as audit
from desktop_sale_evidence import REQUIRED

VERSION = "v0.12.9"
BUILD = "A"*16
fixture = review.fixture
# Three HandSale.Click lifecycles from one archived process, rebased to this
# synthetic round. Action, task, recognition, parent node, start and finish gaps.
EVENTS = (
    (500000332, 200000773, 400007416, 300002060, .061, .202),
    (500000400, 200000924, 400008332, 300002461, .055, .217),
    (500000450, 200001042, 400009043, 300002767, .066, .202),
)


def current(root, i, version):
    """Keep all fourteen real-shaped Ready lifecycles, including native rotation."""
    name = review.NAMES[i]
    session = fixture.Session(root, name, device="adb", offset=i*3600, scan=False)
    with patch.object(fixture, "Session", return_value=session):
        make_session(root, "adb")
    run = name[-6:] + sha256(name.encode()).hexdigest()[:26]
    session.req.update(clientVersion=version, runId=run, workerExitRequired=True)
    session.status.update(clientVersion=version, runId=run)
    for j, row in enumerate(session.rows):
        if "commandId" in row:
            row["commandId"] = f"{i:012x}40008000{j:012x}"
        result = row.get("result", {})
        if proof := result.get("ready", result).get("readyProof"):
            proof["hudGapMs"] = 200
    end = dict(session=name, pid=session.status["pid"], exitCode=0, runId=run)
    for key, data in (("request", session.req), ("status", session.status), ("worker-exit", end)):
        (session.path/(key+".json")).write_text(json.dumps(data), encoding="utf8")
    write_rows(session, session.rows)
    return session


def write_rows(session, rows):
    (session.base/"game00/decisions.jsonl").write_text(
        "".join(json.dumps(r)+"\n" for r in rows), encoding="utf8")
    review.JointReview().write_projection(session.path, rows, session.req["clientVersion"])


def native_sale(start, slot, offset):
    aid, task, reco, node, lead, lag = EVENTS[slot]

    def prefix(dt):
        stamp = fixture.datetime.fromtimestamp(start+offset+dt, fixture.ZONE)
        return f"[{stamp.isoformat(' ', timespec='milliseconds')}][INF][Px42][Tx11]"

    def fields(obj):
        return json.dumps(obj, sort_keys=True, separators=(",", ":"))

    action = dict(name="HandSale.Click", action_id=aid)
    begin = dict(action, task_id=task, reco_id=reco, parent=dict(kind="node", id=node),
                 context_id=task-200000000, focus=None, parent_task_id=0, task_parent=None)
    click = dict(action, action="Click", success=True, box=[638,291,1,1],
                 detail=dict(contact=0, point=[638,291], pressure=1))
    done = dict(action, completed=True, node_id=node, reco_id=reco)
    return (prefix(-lead)+"[Utils/EventDispatcher.hpp][L77][MaaNS::EventDispatcher::notify] "
            "!!!OnEventNotify!!! [handle=true] [msg=Node.Action.Starting] [details="+fields(begin)+"]\n"
            +prefix(0)+"[TaskBase.cpp][L163][MaaNS::TaskNS::TaskBase::run_action] "
            "action [i=0] [data.repeat=1] [result="+fields(click)+"]\n"
            +prefix(lag)+"[PipelineTask.cpp][L270][MaaNS::TaskNS::PipelineTask::run_next] "
            "PipelineTask node done [result="+fields(done)
            +f"] [task_id_={task}]\n").encode()


def insert_sales(session):
    rows = session.rows
    start = rows[0]["t"]
    hand = [dict(kind="chess", id="c", uid=37+i) for i in range(3)] + [None]*7

    def receipt(slot):
        return dict(name="C", handSlot=slot, price=1, estimated=True,
                    before=dict(round=1, funds=10+slot), after=dict(round=1, funds=11+slot))

    def proof(slot, row):
        aid, task, reco = EVENTS[slot][:3]
        return dict(node="HandSale.Click", actionId=aid, taskId=task, recognitionId=reco,
                    uid=37+slot, slot=slot, operatorId="c", commandId=row["commandId"], round=1,
                    identityVerified=True, localOnly=False, scores={key:.95 for key,_ in REQUIRED},
                    hudSec=(56, 50, 47)[slot], leftMs=(55200, 49200, 46200)[slot],
                    afterSec=12, spentMs=1000, requiredMs=12200 if slot else 17200)

    direct = deepcopy(rows[2])
    direct.update(t=start+15, commandId="00000000000140008000000000000777", action="sell0", actionId=14,
                  command=dict(name="sell", uid=37), timeLeftSec=57, reserveSec=18.2, result=receipt(0))
    direct["state"]["self"].update(hand=hand, funds=10)
    direct["handSaleEvidence"] = proof(0, direct)
    end = rows[4]
    end["state"]["self"].update(hand=[None]+hand[1:], funds=11)
    for slot, field in ((1, "makeRoom"), (2, "tail")):
        end["result"][field] = [dict(op="sell", uid=37+slot, receipt=receipt(slot))]
    end["endHandSales"] = [proof(i, end) for i in (1, 2)]
    rows[6]["state"]["self"].update(hand=[None]*10, funds=13)
    rows.insert(3, direct)
    session.status["actions"] += 1  # END is still one command.
    session.status["styleStats"] = fixture.synthetic_style_rows(rows)
    (session.path/"status.json").write_text(json.dumps(session.status), encoding="utf8")
    path = session.base/"maa/maafw.bak.1.log.gz"
    trace = gzip.decompress(path.read_bytes()).splitlines(keepends=True)
    sales = b"".join(native_sale(start, i, t) for i, t in enumerate((14, 20, 23)))
    path.write_bytes(gzip.compress(trace[0]+sales+b"".join(trace[1:]), mtime=0))
    write_rows(session, rows)


class HandSaleSeriesTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(fixture, "MULTI", "mode_multi_funny"))
        self.enterContext(patch.object(audit, "_briefing_pool", fixture.synthetic_briefing_pool))
        self.sessions = [current(self.root, i, VERSION) for i in range(3)]
        self.middle = self.sessions[1]
        insert_sales(self.middle)
        self.archive = self.middle.base/"maa/maafw.bak.1.log.gz"
        self.trace = gzip.decompress(self.archive.read_bytes()).splitlines(keepends=True)

    def check_series(self, valid, version=VERSION):
        data = audit.audit_session(self.middle.path)
        self.assertEqual(data["accepted"], valid, data["flags"])
        self.assertEqual(data["continuous"], valid, data["flags"])
        self.assertEqual((data["lastRound"], data["readyReceipts"]), (14, 14))
        report = review.progress.assess(self.root, version, BUILD, check_entry=True)
        self.assertEqual(report["reviewCandidate"], valid, report)
        if valid:
            self.assertEqual(report["lastSessions"], review.NAMES)
            self.assertEqual(report["readySummary"]["rounds"], 42)
        else:
            self.assertEqual(report["lastSessions"], review.NAMES[2:])
            self.assertEqual([x["session"] for x in report["failures"]], review.NAMES[1:2])
            self.assertIn("handSaleEvidenceMismatch", data["flags"])
        return data

    def test_direct_and_two_end_sales(self):
        data = self.check_series(True)
        # Only refresh and the direct sale count separately. END owns its two extra clicks.
        self.assertEqual((data["actions"], data["deviceActions"]), (16, 2))
        for field in ("temp", "tail"):
            with self.subTest(field=field):
                rows = deepcopy(self.middle.rows)
                result = rows[5]["result"]
                result[field] = result.pop("makeRoom") + result.get(field, [])
                write_rows(self.middle, rows)
                self.check_series(True)
        # An END can refill the first sale's slot with a different UID.
        rows = deepcopy(self.middle.rows)
        rows[3]["command"]["name"] = "g.sell"
        own = rows[5]["state"]["self"]
        own["temp"] = [own["hand"][2]] + [None]*4
        own["hand"][2] = None
        rows[5]["result"]["tail"][0]["receipt"]["handSlot"] = 1
        rows[5]["endHandSales"][1]["slot"] = 1
        write_rows(self.middle, rows)
        self.check_series(True)

    def test_missing_legacy_scores_do_not_extend_current_streak(self):
        rows = deepcopy(self.middle.rows)
        del rows[3]["handSaleEvidence"], rows[5]["endHandSales"]
        write_rows(self.middle, rows)
        self.check_series(False)
        for session in self.sessions:
            for name in ("request", "status"):
                path = session.path/(name+".json")
                legacy = dict(json.loads(path.read_bytes()), clientVersion="v0.12.8")
                path.write_text(json.dumps(legacy), encoding="utf8")
        self.check_series(True, "v0.12.8")

    def test_no_compact_receipt_can_hide_a_hand_click(self):
        rows = deepcopy(self.middle.rows)
        del rows[3]["handSaleEvidence"]
        rows[3]["result"] = dict(action="sell", submitted=True, after=dict(round=1))
        write_rows(self.middle, rows)
        self.check_series(False)

    def test_spent_remaining_and_reserved_time_have_one_budget(self):
        # The 57 s direct decision is followed by END. The last sale starts
        # 2.934 s after its predecessor's click, on the same decreasing clock.
        for label, pos, change, valid in (
                ("fullBudget", 0, dict(hudSec=57, leftMs=56000), True),
                ("spentPlusRemaining", 0, dict(hudSec=57, leftMs=56011), False),
                ("newDecisionAddsTime", 0, dict(leftMs=19000), False),
                ("laterEndClickAddsTime", 2, dict(leftMs=46700), False),
                ("overlapPreviousReceipt", 2, dict(spentMs=2800), False),
                ("rounding", 0, dict(requiredMs=17201), True),
                ("understateReserve", 0, dict(requiredMs=17198), False),
                ("overstateReserve", 0, dict(requiredMs=17202), False),
                ("missingPostDelay", 1, dict(requiredMs=12000), False),
                ("chargeFullEndReserve", 2, dict(requiredMs=18800), False)):
            with self.subTest(label=label):
                rows = deepcopy(self.middle.rows)
                proofs = [rows[3]["handSaleEvidence"], *rows[5]["endHandSales"]]
                proofs[pos].update(change)
                write_rows(self.middle, rows)
                self.check_series(valid)

    def test_sale_can_span_log_rotation(self):
        # Keep the first Starting line in the old file and its action and done in the new one.
        path = self.middle.base/"maa/maafw.log"
        path.write_bytes(b"".join(self.trace[2:])+path.read_bytes())
        self.archive.write_bytes(gzip.compress(b"".join(self.trace[:2]), mtime=0))
        self.check_series(True)

    def test_missing_weak_or_reassigned_proofs_break_the_streak(self):
        for fault in ("direct", "first", "second", "weak", "noTimer", "wrongSlot", "otherCommand",
                      "otherCard", "reversed", "duplicate", "actionId", "taskId", "recognitionId",
                      "spentDirect", "spentTail"):
            with self.subTest(fault=fault):
                rows = deepcopy(self.middle.rows)
                direct = rows[3]["handSaleEvidence"]
                pair = rows[5]["endHandSales"]
                if fault == "direct":
                    del rows[3]["handSaleEvidence"]
                elif fault in ("first", "second"):
                    pair.pop(int(fault == "second"))
                elif fault == "weak":
                    direct["scores"]["buttonScore"] = .949
                elif fault == "noTimer":
                    del pair[1]["scores"]["timerScore"]
                elif fault == "wrongSlot":
                    pair[0]["slot"] = 2
                elif fault == "otherCommand":
                    pair[1]["commandId"] = direct["commandId"]
                elif fault == "otherCard":
                    direct["operatorId"] = "a"
                elif fault == "reversed":
                    pair.reverse()
                elif fault == "duplicate":
                    pair[1]["actionId"] = pair[0]["actionId"]
                elif fault == "spentDirect":
                    direct.update(spentMs=22000, requiredMs=12200)
                elif fault == "spentTail":
                    pair[1]["spentMs"] = 22000
                else:
                    direct[fault], pair[1][fault] = pair[1][fault], direct[fault]
                write_rows(self.middle, rows)
                self.check_series(False)

    def test_native_ownership_timing_and_uniqueness(self):
        # Lines 1–3 are the direct sale. Lines 4–6 and 7–9 are the two in END.
        start = self.middle.rows[0]["t"]
        for fault, idx, old, new in (
                ("taskStart", 1, b"200000773", b"200000924"),
                ("taskDone", 6, b"200000924", b"200001042"),
                ("recoStart", 7, b"400009043", b"400008332"),
                ("recoDone", 3, b"400007416", b"400009043"),
                ("parent", 4, b"300002461", b"300002767"),
                ("node", 9, b"300002767", b"300002461"),
                ("lateStart", 1, self.trace[1][:24], self.trace[3][:24]),
                ("earlyDone", 9, self.trace[9][:24], self.trace[7][:24])):
            with self.subTest(fault=fault):
                lines = self.trace.copy()
                self.assertIn(old, lines[idx])
                lines[idx] = lines[idx].replace(old, new)
                self.archive.write_bytes(gzip.compress(b"".join(lines), mtime=0))
                self.check_series(False)
        for fault, idx in (("missing", 1), ("missing", 5), ("missing", 9),
                           ("duplicate", 4), ("duplicate", 9), ("outOfOrder", 7)):
            with self.subTest(fault=fault, idx=idx):
                lines = self.trace.copy()
                if fault == "missing":
                    lines.pop(idx)
                elif fault == "duplicate":
                    lines.insert(idx, lines[idx])
                else:
                    lines[7:10] = native_sale(start, 2, 19).splitlines(keepends=True)
                self.archive.write_bytes(gzip.compress(b"".join(lines), mtime=0))
                self.check_series(False)


if __name__ == "__main__":
    unittest.main()
