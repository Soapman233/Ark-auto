"""Offline phase recognition with bounded replay of hard examples. Never authorizes input."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from ark_video_decode import use_local_vision
    use_local_vision()

import cv2
import numpy as np
import ark_joint_video as hud
from ark_joint_video import CLASSES, UNKNOWN, check_splits, encoded, need, read

VERSION = "ark-joint-hud-replay-v1"
COUNTER_VERSION = "ark-joint-hud-replay-counter-v2"
CANCEL_VERSION = "ark-joint-hud-replay-cancel-v3"
VERSIONS = (VERSION, COUNTER_VERSION, CANCEL_VERSION)
# Base HUD indicators plus an HSV histogram and BGR grid for each of two crops.
BASE_DIM = 11 + 2*(12*3*3 + 14*5*3)
PASSES = 4
MAX_WEIGHT = 4.0
MARGIN = .22


def describe(image):
    """Use local contrast to keep dim text legible. No channel or player names."""
    original = hud.describe(image)
    # Preserve the separation between a centred rest title and a left-aligned
    # draft label. Use local brightness ratios so dragging can dim the HUD.
    def channels(roi):
        return np.moveaxis(roi.astype(float),2,0)

    b,g,r=channels(image[15:41,627:695])
    ink=(np.minimum(b,g)>88)&(np.minimum(b,g)>r*.84)&(np.maximum(b,g)<np.minimum(b,g)*1.3)
    header_strength=min(1.,ink.mean()*6)
    coverage=(ink.sum(0)>2).mean()
    b,g,r=channels(image[88:119,1100:1260])
    red=(r>84)&(r>1.6*g)&(r>1.18*b)
    green=(g>68)&(g>r*1.06)&(g<r*1.45)&(b>r*1.02)&(b<g*1.1)
    light=np.minimum(np.minimum(r,b),g)
    flat=np.maximum(np.maximum(r,b),g)-light
    pale=(light>72)&(flat<30)
    def block(mask):
        return float(cv2.boxFilter(mask.astype(np.float32),-1,(65,17),borderType=cv2.BORDER_CONSTANT).max())
    crimson,teal,silver=[block(mask) for mask in (red,green,pale)]
    title=header_strength*min(1.,coverage*1.45)
    # A full-width bright panel can imitate the teal control during settlement.
    # Treat colour as a feature only with title strokes and a textured button.
    matched = coverage < .95 and original[9] > .85
    ready = matched and title > .5 and original[6] > .30 and max(crimson,teal) > .74
    wait = matched and not ready and title > .8 and original[6] > .35 and silver > .75
    original[1:4] = [2*(ready or wait), 2*ready, 2*wait]
    original[7:9] = [original[6],1-original[6]] if ready or wait else [0,0]
    return original


def _separator_strokes():
    """Synthetic slashes at two widths and weights, independent of game artwork."""
    for width in (5,7):
        for thickness in (1,2):
            stroke=np.zeros((16,14),np.float32)
            cv2.line(stroke,(6-width//2,14),(6+width//2,1),1,thickness)
            yield stroke


STROKES=tuple(_separator_strokes())


def has_counter(image):
    # Normal wave counts are centred. Boss waves move the count to the left.
    # Check a stroke only as supporting evidence, never as a label by itself.
    matches=[]
    for side,patch in enumerate((image[13:42,639:694],image[11:43,480:561])):
        ink=patch.min(axis=2).astype(np.float32)
        for stroke in STROKES:
            result=cv2.matchTemplate(ink,stroke,cv2.TM_CCOEFF_NORMED)
            _,score,_,(x,y)=cv2.minMaxLoc(result)
            matches.append((score,side,x+7,y+8))
    score,side,x,y=max(matches)
    if score<.55:
        return False
    # The strategy selection page also has a slash (2/3), with mint text.
    patch=(image[13:42,639:694],image[11:43,480:561])[side]
    b,g,r=cv2.split(patch[y-7:y+7,max(0,x-23):x].astype(np.float32))
    return np.count_nonzero((r>90)&(r-b>27)&(r-g>4))>=24


def describe_counter(image):
    x=describe(image)
    return np.append(x,2.*bool(not x[0] and not x[1] and has_counter(image)))


def _cancel_icon(radius):
    """A synthetic dark cross in a light disc at the two HUD scales."""
    c=radius+3
    icon=np.zeros((2*c+1,2*c+1),np.uint8)
    cv2.circle(icon,(c,c),radius,255,-1,cv2.LINE_AA)
    d=round(radius*.4)
    for sign in (-1,1):
        cv2.line(icon,(c-d,c-sign*d),(c+d,c+sign*d),0,2,cv2.LINE_AA)
    return cv2.GaussianBlur(icon,(3,3),.7)


CANCEL_ICONS=tuple((r,_cancel_icon(r)) for r in (8,9))


def _cancel_control(image):
    # The alliance panel dims the control. Normalized correlation survives
    # dimming but also responds to a plain light disc. Check the cutout and
    # four textured, neutral text cells to the right before using this cue.
    roi=image[84:132,1128:1260]
    gray=cv2.cvtColor(roi,cv2.COLOR_BGR2GRAY)
    matches=[]
    for r,icon in CANCEL_ICONS:
        scores=cv2.matchTemplate(gray[:,:60],icon,cv2.TM_CCOEFF_NORMED)
        _,score,_,(u,v)=cv2.minMaxLoc(scores)
        matches.append((score,u+r+3,v+r+3,r))
    score,x,y,r=max(matches)
    if score<.75 or x+10*r>gray.shape[1]:
        return False
    ring=gray[y-5:y+6,x-5:x+6]
    if ring[[0,5,5,10],[5,0,10,5]].mean()-ring[4:7,4:7].mean()<20:
        return False
    text=roi[y-r:y+r+1,x+2*r:x+10*r]
    if np.ptp(text.astype(np.int16),axis=2).mean()>24:
        return False
    cells=np.split(gray[y-r:y+r+1,x+2*r:x+10*r],4,axis=1)
    return all(cell.std()>10 and np.ptp(cell.mean(0))>15 for cell in cells)


def describe_cancel(image):
    x=describe_counter(image)
    # A bright title on a dark header is required for this fallback. Never
    # infer a ready button, override a counter, or act on a transition.
    cancel=bool(not x[0] and not x[2] and not x[BASE_DIM] and
                x[5]>.8 and x[9]>.85 and _cancel_control(image))
    if cancel and not x[3]:
        x[1]=x[3]=2
        x[7:9]=x[6],1-x[6]
    return np.append(x,float(cancel))


def extractor(version):
    need(version in VERSIONS,"未知的界面模型版本")
    return (describe,describe_counter,describe_cancel)[VERSIONS.index(version)]


def balanced(rows, replay):
    """Each class, author and match keeps its original total mass."""
    keys = [(r["label"],r["creator"],r["match"]) for r in rows]
    need(len(replay) == len(keys) and all(1 <= v <= MAX_WEIGHT for v in replay))
    totals = Counter()
    for key, w in zip(keys,replay):
        totals[key] += float(w)
    games = Counter(k[:2] for k in totals)
    authors = Counter(k[0] for k in games)
    need(set(authors)==set(CLASSES), "训练折缺少类别")
    return np.array([v/(len(CLASSES)*authors[k[0]]*games[k[:2]]*totals[k])
                     for k,v in zip(keys,replay)])


def fit(rows, mode):
    x = np.vstack([r["features"] for r in rows]).astype(float)
    need(np.isfinite(x).all())
    target = np.array([CLASSES.index(r["label"]) for r in rows])
    y = np.eye(len(CLASSES))[target]
    tune = np.ones(len(rows))
    passes, history = [], []
    for iteration in range(PASSES):
        weights = balanced(rows,tune)
        center, mean = weights@x, weights@y
        root = np.sqrt(weights[:,None])
        a, b = (x-center)*root, (y-mean)*root
        if len(a) < a.shape[1]:
            coef = a.T@np.linalg.solve(a@a.T+.01*np.eye(len(a)),b)
        else:
            coef = np.linalg.solve(a.T@a+.01*np.eye(a.shape[1]),a.T@b)
        bias = mean-center@coef
        scores = x@coef+bias
        margin = (scores*y).sum(1) - np.where(y>0,-np.inf,scores).max(1)
        need(np.isfinite(margin).all())
        history.append(dict(epoch=iteration+1, replayed=int((tune>1).sum()),
                            maxMultiplier=float(tune.max()), difficult=int((margin<.7).sum())))
        passes.append((coef,bias))
        # Recompute on training rows only. Never add predictions as ground truth.
        tune = 1+(MAX_WEIGHT-1)*np.clip((.7-margin)/.7,0,1)
    def model(epoch):
        coef,bias = passes[epoch-1]
        need(0<=len(coef)-BASE_DIM<len(VERSIONS))
        version=VERSIONS[len(coef)-BASE_DIM]
        return dict(version=version,epoch=epoch,mode=mode,offline=True,canClick=False,verifiedLive=False,
                    classes=list(CLASSES),margin=MARGIN,coef=coef.tolist(),bias=bias.tolist(),
                    trainingSources=sorted({r["sourceSha"] for r in rows}))
    return model(1),model(PASSES),history


def parameters(model):
    need(model.get("version") in VERSIONS and model.get("offline") is True and model.get("canClick") is False
         and model.get("verifiedLive") is False and model.get("classes")==list(CLASSES)
         and model.get("margin")==MARGIN and model.get("epoch") in (1,PASSES))
    w,b = np.asarray(model["coef"],float),np.asarray(model["bias"],float)
    expected=BASE_DIM+VERSIONS.index(model["version"])
    need(w.shape==(expected,len(CLASSES)) and b.shape==(len(CLASSES),)
         and np.isfinite(w).all() and np.isfinite(b).all())
    return w,b


def classify(params,x):
    w,b=params
    need(x.shape==(len(w),))
    scores=x@w+b
    need(np.isfinite(scores).all())
    best, second=scores.argsort()[-2:][::-1]
    label=CLASSES[best]
    if (label=="readyButton" and not x[2]) or (label=="waiting" and not x[3]):
        return UNKNOWN
    if label=="battle" and len(x)>BASE_DIM and not x[BASE_DIM]:
        return UNKNOWN
    if x[0] and label!="other":
        return UNKNOWN
    if scores[best]<.5 or scores[best]-scores[second]<MARGIN:
        return UNKNOWN
    return label


def evaluate(model,rows):
    params=parameters(model)
    matrix={k:{p:0 for p in (*CLASSES,UNKNOWN)} for k in CLASSES}
    errors=[]
    for r in rows:
        guess=classify(params,r["features"])
        actual=r["label"]
        matrix[actual][guess]+=1
        if actual!=guess:
            errors.append(dict(cid=r["cid"],second=r["second"],actual=actual,predicted=guess))
    return dict(n=len(rows),correct=len(rows)-len(errors),unknown=sum(row[UNKNOWN] for row in matrix.values()),
                falseReady=sum(matrix[k]["readyButton"] for k in CLASSES if k!="readyButton"),
                falseWaiting=sum(matrix[k]["waiting"] for k in CLASSES if k!="waiting"),
                confusion=matrix,errors=errors)


def fold(rows, creator, mode):
    train=[r for r in rows if r["creator"]!=creator]
    test=[r for r in rows if r["creator"]==creator]
    need(train and test)
    check_splits(train,test)
    first,last,history=fit(train,mode)
    return dict(heldOutCreator=creator,train=len(train),history=history,
                first=evaluate(first,test),replay=evaluate(last,test))


def crossfit(folder, recipe, labels, output, *, counter=False, cancel=False):
    output=Path(output)
    need(not output.exists(),"请使用新的输出目录")
    raw, annotations = read(recipe),read(labels)
    spec=json.loads(raw)
    need(not spec.get("heldOutCreators"),"请先移走预留作者，避免重新拟合时混入")
    version=CANCEL_VERSION if cancel else COUNTER_VERSION if counter else VERSION
    rows=hud.load_rows(folder,spec,json.loads(annotations),describe_frame=extractor(version))
    mode=spec["mode"]
    creators=sorted({r["creator"] for r in rows})
    need(len(creators)>=2)
    folds=[fold(rows,c,mode) for c in creators]
    totals={key:{k:sum(f[key][k] for f in folds) for k in ("n","correct","unknown","falseReady","falseWaiting")}
            for key in ("first","replay")}
    first,model,history=fit(rows,mode)
    report=dict(offline=True,canClick=False,verifiedLive=False,version=version,mode=mode,folds=folds,totals=totals,
                history=history,allDataRefitEvaluated=False,labelsSha=sha256(annotations).hexdigest(),
                recipeSha=sha256(raw).hexdigest(),modelSha=sha256(encoded(model)).hexdigest(),
                firstSha=sha256(encoded(first)).hexdigest(),counts=dict(Counter(r["label"] for r in rows)))
    output.parent.mkdir(exist_ok=True,parents=True)
    with TemporaryDirectory(dir=output.parent) as tmp:
        stage=Path(tmp)/"fit"
        stage.mkdir()
        for file,value in (("first.json",first),("model.json",model),("report.json",report)):
            (stage/file).write_bytes(encoded(value))
        need(not output.exists())
        stage.rename(output)
    return report


def near_rows(train, panel):
    """Report the same 32 x 18 viewport similarity used for author separation."""
    base=np.vstack([s["signature"].ravel() for s in train]).astype(np.float32)
    indices=[]
    for start in range(0,len(panel),32):
        sample=np.vstack([s["signature"].ravel() for s in panel[start:start+32]]).astype(np.float32)
        distance=cv2.batchDistance(sample,base,cv2.CV_32F,normType=cv2.NORM_L1,K=1)[0]
        indices.extend(start+int(i) for i in np.flatnonzero(distance.ravel()/base.shape[1]<=3.0))
    return indices


def temporal(folder, recipe, labels, test, fit_directory, output):
    """Same recordings, new seconds. This is never a new-author estimate."""
    report=json.loads(read(fit_directory/"report.json"))
    raw, annotations, fresh = map(read, (recipe,labels,test))
    need(report["recipeSha"]==sha256(raw).hexdigest() and report["labelsSha"]==sha256(annotations).hexdigest())
    spec=json.loads(raw)
    source=json.loads(annotations)
    panel=json.loads(fresh)
    prior={}
    for row in source:
        prior.setdefault(row["cid"],[]).append(row["second"])
    need(len({(r["cid"],r["second"]) for r in panel})==len(panel))
    need(all(r["cid"] in prior and type(r["second"]) is int and
             min(abs(t-r["second"]) for t in prior[r["cid"]])>=6 for r in panel),"时间点重叠")
    version=report["version"]
    rows=hud.load_rows(folder,spec,panel,describe_frame=extractor(version))
    train=hud.load_rows(folder,spec,source)
    used={r["sha256"] for r in train}
    need(not any(r["sha256"] in used for r in rows),"与训练图片重复")
    near=near_rows(train,rows)
    skipped=set(near)
    distinct=[r for i,r in enumerate(rows) if i not in skipped]
    result=dict(version=version,offline=True,verifiedLive=False,canClick=False,
                sameRecordings=True,newCreators=False,labelsSha=sha256(fresh).hexdigest(),
                similarIndices=near, distinctFrames=len(distinct),
                n=len(rows),counts=dict(Counter(r["label"] for r in rows)))
    for name,filename,key in (("first","first.json","firstSha"),("replay","model.json","modelSha")):
        content=read(fit_directory/filename)
        need(sha256(content).hexdigest()==report[key])
        model=json.loads(content)
        need(model["version"]==version)
        result[name]=dict(modelSha=report[key],distinct=evaluate(model,distinct),**evaluate(model,rows))
    with output.open("xb") as f:
        f.write(encoded(result))
    return result


def main():
    cv2.setNumThreads(1)
    arg=argparse.ArgumentParser(description=__doc__)
    sub=arg.add_subparsers(dest="task", required=True)
    fit_arg=sub.add_parser("crossfit")
    fit_arg.add_argument("--counter",action="store_true",help="检查普通波次和首领战计数分隔符")
    fit_arg.add_argument("--cancel",action="store_true",help="包含计数检查并识别暗光下的取消准备图标")
    for name in ("folder","recipe","labels","output"):
        fit_arg.add_argument(name,type=Path)
    score=sub.add_parser("temporal")
    for name in ("folder","recipe","labels","test","fit_directory","output"):
        score.add_argument(name,type=Path)
    pred=sub.add_parser("predict")
    pred.add_argument("model",type=Path)
    pred.add_argument("image",type=Path)
    args=arg.parse_args()
    if args.task=="crossfit":
        info=crossfit(args.folder,args.recipe,args.labels,args.output,counter=args.counter,cancel=args.cancel)
        print(json.dumps(dict(totals=info["totals"],history=info["history"],modelSha=info["modelSha"])))
    elif args.task=="temporal":
        result=temporal(args.folder,args.recipe,args.labels,args.test,args.fit_directory,args.output)
        print(json.dumps(result,ensure_ascii=False))
    else:
        image=cv2.imdecode(np.frombuffer(read(args.image),np.uint8),cv2.IMREAD_COLOR)
        model=json.loads(read(args.model))
        label=classify(parameters(model),extractor(model["version"])(image))
        print(json.dumps(dict(label=label,offline=True,canClick=False,verifiedLive=False)))


if __name__=="__main__":
    main()
