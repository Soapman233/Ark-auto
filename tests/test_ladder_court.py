"""Court integration with Strong. Replay only, no controller."""
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
from ladder_court import Advisor, resolve


class LegalActions(unittest.TestCase):
    def advisor_predict(self, answer, seconds=99):
        adv=Advisor.__new__(Advisor)
        adv.ten,adv.key,adv.last,adv.failed,adv.sha256=True,'court10',0,False,'sample'
        adv.ask=Mock(return_value=answer)
        backend=Mock()
        backend.frame.side_effect=lambda st,kind,sc:{'actions':[
            {'t':'g.ready','ready':True},{'t':'g.move','uid':7,'to':{'area':'board'}}]}
        backend.policy.predict.side_effect=lambda f,k:{'action':f['actions'][0]}
        adv.connect(backend,lambda:seconds)
        def predict(rnd):
            frame=backend.frame({'match':{'round':rnd}},'prep',None)
            return backend.policy.predict(frame)
        return adv,predict

    def test_ten_observes_late_round_after_decline(self):
        adv,predict=self.advisor_predict(dict(stage='declined'))
        self.assertNotIn('court10',predict(7))
        self.assertIn('court10',predict(9))
        self.assertIn('court10',predict(15))
        self.assertEqual(adv.ask.call_count,2)

    def test_ten_respects_deadline(self):
        for seconds,changed in [(24,False),(25,True)]:
            _,predict=self.advisor_predict(dict(stage='selected',index=1,reason='layout'),seconds)
            result=predict(10)
            self.assertEqual(result['action']['t'],'g.move' if changed else 'g.ready')
            self.assertEqual(result['court10']['changed'],changed)
            self.assertEqual(result['court10']['sha256'],'sample')

    def test_failure_disables_advisor_for_match(self):
        adv,predict=self.advisor_predict(dict(stage='error',error='invalid'))
        self.assertEqual(predict(9)['court10']['stage'],'error')
        self.assertNotIn('court10',predict(10))
        self.assertEqual(adv.ask.call_count,1)

    def test_edit_requires_matching_operation_and_valid_index(self):
        actions=[{'t':'g.ready'},{'t':'g.buy','slot':2},{'t':'g.sell','uid':4}]
        base={'action':actions[0],'logProb':-1}
        info=dict(stage='selected',index=1,reason='add')
        self.assertEqual(resolve(base,info,actions,None)['action'],actions[1])
        for changed in ({'index':-1},{'index':2},{'reason':'layout'},{'stage':'declined'}):
            self.assertIs(resolve(base,{**info,**changed},actions,None),base)

    def test_keep_uses_only_nonremoval(self):
        actions=[{'t':'g.sell','uid':1},{'t':'g.move','uid':2,'to':{'area':'hand'}},{'t':'g.ready'}]
        info=dict(stage='selected',avoidRemoval=True)
        base={'action':actions[0]}
        def rank(candidates):
            self.assertEqual(candidates,actions[-1:])
            return {'action':candidates[0]}
        self.assertEqual(resolve(base,info,actions,rank)['action'],actions[-1])


def replay(ten=False):
    kit=ROOT/'.runtime/ark-full/ArkHarness'
    assert Path(sys.executable).resolve().parent==kit/'runtime'
    os.chdir(kit)
    os.environ['PATH']=str(kit/'runtime')+os.pathsep+os.environ['PATH']
    sys.path.insert(0,str(kit))
    from ladder_performance import Profile
    os.environ.update(Profile().environment())
    from harness.config import settings
    from harness.catalog import NEWSIM_CATALOG, NEWSIM_VERSION, load
    from harness.decision import checkpoint_backend
    from harness.sidecar import Sidecar
    from ladder_report import stats
    backend=checkpoint_backend(kit/'models/strong/distill_run02_abyss_best.pt')
    gd=load(NEWSIM_CATALOG)
    sc=Sidecar(str(settings('paths').newsim_engine),version=NEWSIM_VERSION,**backend.engine_options)
    reports=[]
    try:
        backend.bind_engine(sc)
        for file in sorted(Path('logs/live/strong').glob('game0[0-4]/decisions.jsonl')):
            advisor=Advisor(ten=ten)
            original=advisor.connect(backend,lambda:100)
            records=[]
            try:
                rows=[json.loads(l) for l in file.read_text(encoding='utf8').splitlines() if l]
                for r in rows:
                    if (r.get('round') or 0)<(8 if ten else 9) or r.get('decision')!='prep' or not r.get('strong'):
                        continue
                    st=r['state']
                    if not records:
                        backend.configure(gd.for_mode(st['config']['modeId']))
                    f=backend.frame(st,'prep',sc)
                    pred=backend.policy.predict(f,r['ctx']['actions'])
                    assert pred['action'] in f['actions']
                    info=pred.get(advisor.key)
                    if info:
                        assert info['stage']!='error',info
                        records.append({**info,'round':r['round']})
                    if not ten and advisor.last>=10 and not advisor.armed:
                        break
                assert len(records)>=2
                if ten and st['self']['bandId']!='band_bonus':
                    assert all(i['stage']=='no_candidate' for i in records)
                else:
                    assert records[0]['stage']=='record',records[0]
                decision=next((i for i in records if i['stage'] in ('selected','declined')),records[1])
                reports.append(dict(game=file.parent.name,decision=decision,
                    changes=[r for r in records if r.get('changed')],timingMs=stats(r['ms'] for r in records)))
                print(json.dumps(reports[-1],ensure_ascii=False)[:405],flush=True)
            finally:
                backend.frame,backend.policy.predict=original
                advisor.close()
    finally:
        sc.close()
    assert reports
    target='court10-replay.json' if ten else 'court09-replay.json'
    (ROOT/'runs/ladder'/target).write_text(json.dumps(reports,ensure_ascii=False,indent=2),encoding='utf8')


if __name__=='__main__':
    if sys.argv[1:]==['--replay']:
        replay()
    elif sys.argv[1:]==['--replay-ten']:
        replay(ten=True)
    else:
        unittest.main()
