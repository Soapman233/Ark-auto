"""Check shop obstruction on one verified MuMu M01 frame.

Only the last conjunction in Scene.Obstruction changes order. A separate
upgrade prompt check and the whole DismissibleDetails check have already
run. Re-evaluate the prompt before the expanded-shop test. Any positive
obstruction blocks. Keep the original path for missing or conflicting
evidence. Never write a synthetic recognition into the frame."""
from hashlib import sha256
import json
from threading import get_ident

D='Shop.DismissibleDetails'
O='Scene.Obstruction'
C='Shop.ConfirmLevelText'
E='Shop.Expanded'
PREFIX=['Screen.OperatorDetailsVisible','Scene.EquipmentFull','Screen.MatchInfoCross','Screen.EnemyPanelIcon',
        'Scene.DirectionPicker','Screen.BondPanel','Board.SellText']
CONFIG='72e5e9fcd176825784f47337c0ed2b1bc1ccb9e3ec80c63da41d58c916c2d9bc'
ERRORS=(AttributeError,IndexError,KeyError,TypeError,ValueError,RuntimeError,OverflowError)

def active(ctx):
    found={}
    def visit(node):
        if isinstance(node,str):
            if node in found:return
            raw=ctx.get_node_data(node)
            found[node]={k:raw[k] for k in ('enabled','inverse','recognition')}
            rec=raw['recognition']
        else:
            rec=node['recognition']
        for child in rec['param'].get('all_of',rec['param'].get('any_of',[])):
            visit(child)
    for k in (D,O,'Screen.Funds','Round.Number'):visit(k)
    raw=json.dumps(found,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()
    return found if len(found)==22 and sha256(raw).hexdigest()==CONFIG else None

def children(x):return x.best_result.sub_results

def complete(x,ref,profile):
    node=profile[ref] if isinstance(ref,str) else ref
    kind=node['recognition']['type']
    name=ref if isinstance(ref,str) else ref.get('sub_name',kind)
    if (not x or type(x.reco_id) is not int or x.reco_id<=0 or x.name!=name or str(x.algorithm)!=kind
            or type(x.hit) is not bool or (x.box is not None)!=x.hit):
        return False
    raw=x.raw_detail
    if kind not in ('Or','And'):
        if (kind not in ('OCR','ColorMatch','TemplateMatch') or not isinstance(raw,dict)
            or not isinstance(raw['all'],list) or not isinstance(raw['filtered'],list)
            or bool(raw['filtered'])!=x.hit or bool(x.filtered_results)!=x.hit
            or (raw['best'] is not None)!=x.hit or (x.best_result is not None)!=x.hit):
            return False
        if name==C and not x.hit:
            for r in raw['all']:
                if not (isinstance(r['text'],str) and 0<=r['score']<=1) or (r['score']>=.3 and r['text'].strip()=='确认升级'):
                    return False
        return True
    subs=children(x)
    keys=node['recognition']['param']['any_of' if kind=='Or' else 'all_of']
    if not isinstance(raw,list) or len(raw)!=len(subs) or not 1<=len(subs)<=len(keys):return False
    for a,b,key in zip(raw,subs,keys):
        if a['reco_id']!=b.reco_id or a['name']!=b.name or a['algorithm']!=str(b.algorithm):return False
        if a['box']!=(list(b.box) if b.box is not None else None) or not complete(b,key,profile):return False
    keep=kind=='And'
    return (all(s.hit is keep for s in subs[:-1]) and subs[-1].hit is x.hit
            and (len(subs)==len(keys) or x.hit is not keep))

def eligible(frame,cfg):
    if not cfg or O in frame.results:return False
    d,c,e=(frame.results[k] for k in (D,C,E))
    return (d.hit is False and c.hit is False and e.hit is True and complete(d,D,cfg) and complete(c,C,cfg)
            and complete(e,E,cfg) and children(d)[-1].raw_detail==c.raw_detail)

def confirmed(result,cfg,confirm):
    if result is None or result.hit is not False:return False
    altered={'recognition':{'type':'And','param':{'all_of':[C,E],'box_index':1}},'sub_name':'And'}
    shape={**cfg,O:{'recognition':{'type':'Or','param':{'any_of':PREFIX+[altered]}}}}
    if not complete(result,O,shape):return False
    last=children(result)[-1]
    leaf,=children(last)
    return (leaf.name==C and leaf.hit is False and leaf.raw_detail==confirm.raw_detail)

def obstruction(frame,order,*,trace=None):
    """Only for the last non-popup condition immediately after a negative D. True blocks."""
    reason='stock'
    try:
        ctx=frame.context
        reader=order.reader
        storage=frame.results
        memo=frame._ladder_vision
        im=frame.image
        def token():
            tid=ctx.get_task_job().job_id
            if not all(type(n) is int for n in (tid,order.expected_round,order.slot,order.expected_price)):
                raise ValueError('ambiguous order')
            return (tid,ctx.tasker.resource.hash,get_ident(),reader.stage_hint,reader.mode_id_hint,
                    order.expected_round,order.slot,order.expected_price,order.expected_id,order.reward_kind)
        key=token()
        if (reader.mode_id_hint=='mode_multi_funny' and reader.stage_hint=='act3autochess_m01'
                and order.reward_kind is None and order.expected_id and key[0]>0 and key[1]
                and im.shape==(720,1280,3) and im.dtype.name=='uint8' and im.flags.c_contiguous
                and memo.matches(frame) and O not in storage):
            cfg=active(ctx)
            if eligible(frame,cfg):
                evidence=tuple(storage[k] for k in (D,C,E))
                clone=ctx.clone()
                if clone is ctx:raise ValueError('unisolated')
                change={O:dict(any_of=PREFIX+[dict(recognition='And',all_of=[C,E],box_index=1)])}
                result=clone.run_recognition(O,im,change)
                reason='fallback'
                if (result is not None and result.hit is True):
                    if trace is not None:trace.append('blocked')
                    return True
                if (confirmed(result,cfg,evidence[1]) and token()==key and order.reader is reader
                        and frame.context is ctx and frame.image is im and frame.results is storage
                        and frame._ladder_vision is memo and memo.matches(frame)
                        and all(storage[k] is v for k,v in zip((D,C,E),evidence)) and O not in storage
                        and active(ctx)==cfg):
                    if trace is not None:trace.append('reused')
                    return False
    except ERRORS:
        reason='unavailable'
    if trace is not None:trace.append(reason)
    return frame.hit(O)
