"""Court advisors. Only Strong's current action set can reach input."""
import json
from pathlib import Path
import queue
import subprocess
import threading
import time

ROOT=Path(__file__).resolve().parents[1]


def removal(a):
    return a['t']=='g.sell' or (a['t']=='g.move' and a['to']['area']=='hand')


def resolve(base, info, actions, rerank):
    proposal=base['action']
    if info.get('stage')!='selected':
        return base
    if info.get('avoidRemoval') and removal(proposal):
        allowed=[a for a in actions if not removal(a)]
        if allowed:
            new=rerank(allowed)
            if new['action'] in allowed:
                return new
    i=info.get('index')
    if type(i) is int and 0<=i<len(actions):
        alt=actions[i]
        if ((info.get('reason')=='add' and alt['t']=='g.buy') or
                (info.get('reason')=='layout' and proposal['t']=='g.ready'
                 and alt['t']=='g.move' and alt['to']['area']=='board')):
            # Do not attribute the original model log probability to an edit.
            return {'action':alt,'value':base.get('value'),'logProb':None}
    return base


class Advisor:
    def __init__(self, *, ten=False):
        self.ten=ten
        self.key='court10' if ten else 'court9'
        args=['node',str(ROOT/'tools/ladder_court.mjs')]
        if ten:
            args.append('--ten')
        self.proc=subprocess.Popen(args,cwd=ROOT,
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True,encoding='utf8',bufsize=1,
            creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        self.lines=queue.Queue()
        self.failed=False
        self.armed=False
        self.last=0
        threading.Thread(target=self._read,daemon=True).start()
        try:
            result=self.receive(12)
            if result.get('ready')!=('silver-ten-v1' if ten else 'silver-nine-confirm-v1'):
                raise RuntimeError(self.key+' 模型加载失败')
            self.sha256=result['sha256']
        except Exception:
            self.close()
            raise

    def _read(self):
        for line in self.proc.stdout:
            self.lines.put(line)
        self.lines.put('')

    def receive(self, timeout):
        line=self.lines.get(timeout=timeout)
        if not line:
            raise RuntimeError(self.key+' 模型进程已退出')
        return json.loads(line)

    def close(self):
        if self.proc.poll() is None:
            self.proc.terminate()
            self.proc.wait(timeout=4)

    def ask(self, **payload):
        self.proc.stdin.write(json.dumps(payload,ensure_ascii=False,allow_nan=False)+'\n')
        self.proc.stdin.flush()
        return self.receive(1.5)

    def connect(self, backend, remaining):
        make, predict=backend.frame, backend.policy.predict

        def frame(st,kind,sc):
            out=make(st,kind,sc)
            if kind=='prep':
                out['_court']=st
            return out

        def choose(frame,steps=0):
            st=frame.pop('_court',None)
            base=predict(frame,steps)
            if st is None or self.failed:
                return base
            rnd=st['match']['round']
            if self.ten:
                if rnd<8 or rnd>15 or (rnd==8 and self.last==8):
                    return base
            elif rnd<9 or (rnd==9 and self.last==9) or (rnd>=10 and self.last>=10 and not self.armed):
                return base
            started=time.perf_counter()
            actions=frame['actions']
            can_act=remaining()
            can_act=can_act is None or can_act>24
            try:
                info=self.ask(state=st,actions=actions,best=actions.index(base['action']),canAct=can_act)
                if info.get('stage')=='error':
                    raise ValueError(info['error'])
                self.armed=info.get('stage')=='selected'
                self.last=rnd
                result=resolve(base,info,actions,lambda subset:predict({**frame,'actions':subset},steps)) if can_act else base
            except (OSError,ValueError,TypeError,RuntimeError,queue.Empty,KeyError) as exc:
                self.failed=True
                result=base
                info={'stage':'error','error':str(exc)[:145] or type(exc).__name__}
            info.update(changed=result['action']!=base['action'],sha256=self.sha256,
                        ms=round(1000*(time.perf_counter()-started),2))
            if info['changed']:
                info['baseAction']=base['action']
            return {**result,self.key:info}

        backend.frame=frame
        backend.policy.predict=choose
        return make,predict
