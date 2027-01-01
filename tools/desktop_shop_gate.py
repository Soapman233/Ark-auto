"""Check shop obstruction on one verified M01 frame.

MuMu paid orders can reverse the last conjunction of Scene.Obstruction.
PC item rewards can evaluate the two overlapping groups in one native Or.
Neither path writes a synthetic recognition into the frame."""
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
PC_CONFIG='23d7b3572f9bfa8f72af8a99dd0558f11daf8953b02e9d68533e19389a6e58f8'
_PC_BRANCHES=(D,'ArkAuto.PcMatchInfo','Screen.EnemyPanelIcon','Scene.DirectionPicker',
              'Screen.BondPanel','Board.SellText')
ERRORS=(AttributeError,IndexError,KeyError,TypeError,ValueError,RuntimeError,OverflowError)

def active(ctx,pc=False):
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
    count,signature=(24,PC_CONFIG) if pc else (22,CONFIG)
    return found if len(found)==count and sha256(raw).hexdigest()==signature else None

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


def _pc_scope(frame, order):
    """Limit the combined check to PC joint equipment picks on the measured layout."""
    if getattr(order, "reward_kind", None) != "item":
        return False
    try:
        owner = order._shop_owner
        if (owner.guard.pc is not True or owner.req["device"] != "pc" or owner.req["mode"] != "joint"
                or owner.req["modeId"] != "mode_multi_abyss" or owner.state.stage_id != "act3autochess_m01"
                or getattr(frame, "_ladder_vision", None) is None):
            return False
        from harness.screen.native import Frame
        return type(frame) is Frame
    except (ImportError, *ERRORS):
        return False


def _pc_result(frame, order):
    """Return None for the original checks. Changed bindings and positive hits block."""
    from maa.pipeline import JOr, JRecognitionType
    owner, reader = order._shop_owner, order.reader
    tasker, state, guard = owner.tasker, owner.state, owner.guard
    session = tasker.screen_recognizers
    ctx, image, results, memo = frame.context, frame.image, frame.results, frame._ladder_vision

    def bound():
        return (order._shop_owner is owner and owner.tasker is tasker and owner.state is state
                and owner.guard is guard and guard.pc is True and tasker.screen_recognizers is session
                and session.desktop_wait_owner is owner and session._recognizers["ArkShopBuy"].active is order
                and owner.reader is order.reader is reader and owner.req["device"] == "pc"
                and owner.req["mode"] == "joint" and order.reward_kind == "item"
                and owner.req["modeId"] == state.mode_id == reader.mode_id_hint == "mode_multi_abyss"
                and state.stage_id == reader.stage_hint == "act3autochess_m01"
                and type(order.slot) is int and 0 <= order.slot < 6
                and type(state.round) is int and type(order.expected_round) is int
                and state.round == order.expected_round > 0
                and type(order.expected_price) is int and order.expected_price == 0
                and isinstance(order.expected_id, str) and reader.offer_kinds.get(order.expected_id) == "item"
                and not any(getattr(order, k, None) for k in
                            ("_prior_popup", "_joint_selection", "_matched", "_shop_blocked"))
                and frame.image is image and frame.context is ctx and frame.results is results
                and image.shape == (720, 1280, 3) and image.dtype.name == "uint8" and image.flags.c_contiguous
                and frame._ladder_vision is memo and memo.matches(frame)
                and not any(k in results or k in memo.nested for k in (D, O)))

    def token():
        return (ctx.get_task_job().job_id, ctx.tasker.resource.hash, get_ident(),
                state.game, state.round, order.slot, order.expected_id)

    if not bound():
        return True
    key = token()
    if type(key[0]) is not int or key[0] <= 0 or not key[1]:
        return True
    cfg = active(ctx, pc=True)
    if not cfg:
        return None
    confirm, expanded = results[C], results[E]

    def evidence():
        return (results.get(C) is confirm and results.get(E) is expanded
                and confirm.hit is False and expanded.hit is True
                and complete(confirm, C, cfg) and complete(expanded, E, cfg))

    if not evidence():
        return True
    # D includes the first two obstruction branches and C. Two matching C
    # misses rule out the last branch (E and C). Keep every other branch.
    result = ctx.run_recognition_direct(JRecognitionType.Or, JOr(any_of=list(_PC_BRANCHES)), image)
    if result is None or result.hit is not False:
        return True
    if not bound() or token() != key or active(ctx, pc=True) != cfg or not evidence():
        return True
    if not isinstance(result.name, str) or not result.name.startswith("recognition/Or/"):
        return True
    ref = {"recognition": {"type": "Or", "param": {"any_of": _PC_BRANCHES}}, "sub_name": result.name}
    if not complete(result, ref, cfg):
        # Custom timer callbacks are outside complete()'s verified formats.
        return None
    details = children(result)[0]
    return children(details)[-1].raw_detail != confirm.raw_detail


def blocked(frame, order, trace=None):
    """Pre-selection only. The caller independently checks for existing purchase prompts."""
    if _pc_scope(frame, order):
        try:
            outcome = _pc_result(frame, order)
        except ImportError:
            outcome = None
        except ERRORS:
            outcome = True
        if outcome is not None:
            if trace is not None:
                trace.append("pc-blocked" if outcome else "pc-reused")
            return outcome
    if frame.hit(D):
        if trace is not None:
            trace.append("details")
        return True
    return obstruction(frame, order, trace=trace)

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
