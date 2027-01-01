"""Offline contract tests for R15 previews. No runtime models or external data."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import ark_scout_policy as policy
import ark_scout_audit as audit
import ark_scout_budget as budget
import ark_scout_build as build
import ark_scout_direct as direct
import ark_scout_single as single
import ark_scout_review as review
from ark_scout_fit import pairs


def observation():
    def option(kind,cell,pattern):
        return dict(kind=kind,board=[[11,cell,"RIGHT","chess","one",None]],
                    moved=int(kind!="keep"),trials=[[.42,x,.31,2] for x in pattern])
    return dict(life=40,options=[option("keep","9,3",[1,0,1,0,1,0]),
                                option("single","9,5",[1,1,1,1,1,1]),
                                option("single","9,4",[0,1,1,1,1,1]),
                                option("formation","10,2",[1,0,1,0,1,0])])


def model():
    w = [[float(i==j==0) for j in range(len(policy.HEADS))] for i in range(len(policy.NAMES))]
    return dict(version=policy.VERSION,features=list(policy.NAMES),heads=list(policy.HEADS),
                weights=w,folds=[w]*5,rules=policy.RULE,saves=4,offline=True,deployed=False)


class ScoutTests(unittest.TestCase):
    def test_builder_single_post_layout_site(self):
        with self.assertRaises(ValueError):
            build.instrument(build.MARK*2)
        raw = build.instrument(build.MARK)
        self.assertEqual(raw.count(build.MARK),1)
        self.assertLess(raw.index(b"ark_scout::run"),raw.index(b"ark_hidden::replay"))
        self.assertNotIn(b"&pairs",raw.split(b"ark_scout::run")[1].split(b";")[0])

    def test_exact_inventory(self):
        audit.validate(observation())
        for i,bad in enumerate((12,"9,3","wrong","token","other",4)):
            row=observation()
            row["options"][1]["board"][0][i]=bad
            with self.assertRaises(ValueError):
                audit.validate(row)
        for change in ({"moved":2},{"trials":[]},{"victory":True},{"seed":42}):
            row=observation()
            row["options"][1].update(change)
            with self.assertRaises(ValueError):
                audit.validate(row)

    def test_each_partner_and_side_weighted_equally(self):
        self.assertEqual(policy.balanced(4,[1,1,0,0,1,1]),[1,1,0,0])
        self.assertEqual(policy.balanced(2,[1,0,1,0,1,0]),[1,0])
        self.assertEqual(policy.balanced(1,[1,0,1,0,1,0]),[.5])
        self.assertEqual(policy.balanced(6,[0,1,2,3,4,5]),[0,1,2,3,4,5])
        with self.assertRaises(ValueError):
            policy.balanced(3,[1]*6)
        before,after=observation()["options"][:2]
        before["trials"]=[[1.,s,.3,0.] for s in (1,1,0,0,1,1)]
        self.assertAlmostEqual(policy.features(before,after,4)[0],.5)
        self.assertAlmostEqual(policy.features(before,after,6)[0],1/3)

    def test_ranking_and_exact_shortcut(self):
        for n in (1,2,4,6):
            row=dict(observation(),ways=n)
            selection=policy.choose(model(),row)
            self.assertEqual(selection["index"],1)
            self.assertEqual(selection["ranking"][1]["veto"],"probe-risk")
            self.assertEqual(budget.pruned(model(),row),(1,19))
            self.assertEqual(policy.choose(dict(model(),saves=2),row)["index"],0)
            self.assertEqual(policy.choose(dict(model(),folds=[[[0.]*3]*12]*5),row)["index"],0)
        bad=deepcopy(model())
        bad["weights"][1][0]=float("nan")
        with self.assertRaises(ValueError):
            policy.choose(bad,row)

    def test_one_vote_per_training_game(self):
        row=dict(seed=10,cohort="standard",hcl=False,observation=dict(observation(),ways=6),fallback=0,
                 labels=[dict(victory=x,share=1 if x else .7) for x in (False,True,True,False)])
        samples=list(pairs([row]))
        self.assertEqual(len(samples),3)
        self.assertAlmostEqual(sum(s[-1] for s in samples),1)
        self.assertEqual(samples[0][3][:2],[1,0])
        self.assertEqual(list(pairs([dict(row,fallback=1)])),[])
        other=deepcopy(row)
        other["labels"][1]["victory"]=False
        self.assertEqual(list(pairs([other]))[0][2],samples[0][2])

    def test_pruning_never_reads_rejected_winning_probes(self):
        records=observation()["options"]
        seen=[]
        def battle(i,k):
            seen.append((i,k))
            return records[i]["trials"][k]
        chosen=budget.shortlist(records[0]["trials"],4,battle)
        self.assertEqual(chosen,[(1,records[1]["trials"])])
        self.assertNotIn((2,2),seen)
        self.assertNotIn((3,0),seen)

    def test_timeout_and_identity_cannot_be_overridden(self):
        pick=policy.choose(model(),dict(observation(),ways=6))
        opts=budget.scenarios(pick,2.)
        self.assertEqual(policy.review(pick,**opts["clear"]),"review")
        for key in opts.keys()-{"clear","soft","tight","mixed"}:
            with self.subTest(key=key):
                self.assertNotEqual(policy.review(pick,**opts[key]),"review")
        full=dict(opts["clear"],remaining=20.,reserve=12.,age=.5,elapsed=5.)
        self.assertEqual(policy.review(pick,**full),"hold")
        weak=dict(full,evidence=policy.Evidence(.951,2.5,True),remaining=20.5)
        pick["ranking"][0]["score"]=.07
        self.assertEqual(policy.review(pick,**weak),"hold")

    def test_development_replays_only_the_frozen_choices(self):
        base=dict(cohort="standard",seed=42,block=0)
        row=dict(base,hcl=False,labels=[dict(victory=v) for v in (False,True,True)])
        pred=dict(base,pick=dict(index=1,probe=1))
        self.assertEqual(review.schedule([row],[pred],"development"),[dict(group=base,index=1)])
        self.assertEqual([x["index"] for x in review.schedule([row],[pred],"train")],[1,2])

    def test_single_move_maps_back_to_the_recorded_slot(self):
        obs=dict(observation(),ways=6)
        obs["options"][1],obs["options"][3]=obs["options"][3],obs["options"][1]
        pick=single.restrict(model(),obs)
        self.assertEqual(pick["index"],3)
        self.assertEqual(pick["unpruned"],18)
        self.assertEqual(pick["probes"],16)
        obs["options"][3]["moved"]=3
        with self.assertRaises(ValueError):
            single.restrict(model(),obs)

    def test_token_stack_splits_require_matching_owners_and_totals(self):
        pieces=[dict(id="bird",u=200,k="token",o=11,n=2)]
        final=audit.board([[11,"10,3","UP","chess","owner",None],
                           [250,"10,4","UP","token","bird",11],[200,"10,5","LEFT","token","bird",11]])
        self.assertIn(("bird",11),direct.summons(pieces,final))
        for change in (dict(n=3),dict(o=22),dict(k="chess"),dict(it=[{"id":"gear"}])):
            with self.assertRaises(ValueError):
                direct.summons([dict(pieces[0],**change)],final)

    def test_incomplete_trials_do_not_authorize_a_decision(self):
        ref=dict(observation(),ways=6)
        opts=ref["options"][:3]
        actual=dict(life=ref["life"],boards=[o["board"] for o in opts],
                    trials=[deepcopy(o["trials"]) for o in opts])
        actual["trials"][2][2]=actual["trials"][2][4]=None
        measure=dict(timeout=False,result=actual)
        self.assertEqual(direct.confirm(measure,ref,model())["index"],1)
        with self.assertRaises(ValueError):
            direct.confirm(dict(timeout=True,result=actual),ref,model())
        actual["trials"][1][1]=None
        with self.assertRaises(ValueError):
            direct.confirm(measure,ref,model())
        self.assertEqual(direct.confirm(dict(timeout=True,result=None),ref,model()),dict(status="expired"))


if __name__=="__main__":
    unittest.main()
