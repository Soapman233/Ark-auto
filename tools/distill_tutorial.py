"""Offline, shallow decision tree distilled from N20 skill choices, never from video titles."""
from pathlib import Path
from collections import Counter
import json,sys,math
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
from train_tutorial_skills import read_book, BOOK, BASE_OUT, Pool, evaluate, sample, stats, digest, save, recommend, context
OUT=BASE_OUT/'n20'
def read(n):return json.loads((OUT/n).read_bytes())

def impurity(rows):
    count=Counter(y for _,y in rows)
    return len(rows)-sum(n*n for n in count.values())/len(rows)

def tree(rows,depth=0):
    key,n=Counter(y for _,y in rows).most_common(1)[0]
    node=dict(n=len(rows),skills=list(key),agreement=n)
    if depth>=3 or n==len(rows):return node
    choices=[]
    for f in sorted(set().union(*(features for features,_ in rows))):
        y=[r for r in rows if f in r[0]]
        z=[r for r in rows if f not in r[0]]
        if min(len(y),len(z))>=4:choices.append((impurity(y)+impurity(z),f,y,z))
    if choices:
        loss,f,y,z=min(choices,key=lambda a:(a[0],a[1]))
        if loss<impurity(rows)-1e-8:node.update(feature=f,yes=tree(y,depth+1),no=tree(z,depth+1))
    return node

def infer(student,info):
    if info.get('modeId')!=student['modeId'] or info.get('band')!=student['band'] or info.get('eligible') is not True:return []
    node=student['root']
    while 'feature' in node:
        node=node['yes' if node['feature'] in context(info) else 'no']
    return list(node['skills'])

def main():
    model=read('model.json')
    book=read_book(20)
    assert model['book']==digest(BOOK) and model['modeId']==book['scope']
    rows=read('split.json')['train']
    train=[(context(r),tuple(recommend(model,r))) for r in rows]
    student=dict(offline=True,deployed=False,deviceInputs=0,verifiedLive=False,teacher=digest(OUT/'model.json'),
        book=digest(BOOK),modeId=model['modeId'],band=model['band'],root=tree(train))
    save(OUT/'student.json',student)
    student=read('student.json')
    pool=Pool(5)
    try:
        test,all_seen=sample(pool,83367000,32,book['scope'])
        assert not set(x['seed'] for x in test)&{r['seed'] for data in read('split.json').values() for r in data}
        pairs=[[[],recommend(model,r),infer(student,r)] for r in test]
        result=evaluate(pool,test,pairs,book)
        report=dict(offline=True,deployed=False,verifiedLive=False,deviceInputs=0,student=digest(OUT/'student.json'),
            screened=len(all_seen),testOpenings=len(test),teacherAgreement=sum(p[1]==p[2] for p in pairs),
            studentsUsingSkills=sum(bool(p[2]) for p in pairs),base=stats(result[::3]),teacher=stats(result[1::3]),
            distilled=stats(result[2::3]),examples=[dict(seed=r['seed'],teacher=p[1],student=p[2]) for r,p in zip(test,pairs)])
        save(OUT/'student-trials.json',result)
        save(OUT/'student-report.json',report)
        print(report['teacherAgreement'],report['studentsUsingSkills'],report['distilled'])
    finally:pool.close()
if __name__=='__main__':main()
