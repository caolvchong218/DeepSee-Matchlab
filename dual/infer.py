"""Isolated official runtime, with an in-memory session (no local match journal)."""
from pathlib import Path
import contextlib, hashlib, json, os, sqlite3, sys

def emit(data):
    print(json.dumps(data, ensure_ascii=False, separators=(',',':')), flush=True)

def core(base, delta, wild=False):
    name=(base/'active').read_text(encoding='utf-8-sig').strip()
    if not name.startswith('step-') or Path(name).name!=name:
        raise ValueError('invalid active')
    root=base/name
    sums=dict(line.split('  ',1)[::-1] for line in (base/'SHA256SUMS').read_text(encoding='utf-8-sig').splitlines() if '  ' in line)
    for folder in [base/'engine',root/'see']:
        for p in folder.glob('*.py'):
            if hashlib.sha256(p.read_bytes()).hexdigest()!=sums.get(p.relative_to(base).as_posix()):
                raise ValueError('unmatched Python components')
    os.environ.update(SEER_ENGINE=str(root/'engine'),SEER_CPU='1',THREADS='1',OPENBLAS_NUM_THREADS='1',
                      OMP_NUM_THREADS='1',MKL_NUM_THREADS='1')
    sys.path[:0]=[str(base/'engine'),str(root/'see')]
    os.chdir(root/'engine')
    with contextlib.ExitStack() as stack:
        for path in (root/'build',base/'runtime'):
            stack.enter_context(os.add_dll_directory(str(path)))
        import numpy as np
        import advise as ad
        import policy
        if wild:
            sys.path.append(str(Path(__file__).resolve().parent))
            from wild import handle as handle_wild
        for attr in ('Runtime','SIDES','require','number','elapsed','action'):
            setattr(ad,attr,getattr(policy,attr))
        # Keep the official component, model and input validation. Never persist user data.
        class MemorySession(ad.Session):
            def write(self,*a,**kw): pass
            def resume_curve(self): pass
            def flush(self): self.buffer.clear()
            def end(self,t,winner):
                self.close_projection()
                self.closed=True
                return dict(type='end',turn=t,status={'player':'胜利','enemy':'落败','draw':'平局'}[winner])
        rt=policy.Runtime()
        if delta:
            change=json.loads(Path(delta).read_text(encoding='utf-8-sig'))
            if type(change.get('step')) is not int or change['step']!=rt.version['step']:
                raise ValueError('bad delta step')
            if str(change.get('sha256','')).lower()!=rt.version['sha256'].lower():
                raise ValueError('bad delta base sha256')
            import copy
            class OptionalHead:
                def __init__(self,original):
                    self.original=original
                    self.adjusted=copy.copy(original)
                    self.adjusted.w=original.w.copy()
                    key='score.2.weight'
                    w=original.w[key]
                    d=np.asarray(change['delta'],dtype=w.dtype)
                    if d.shape!=(w.size,) or not np.isfinite(d).all():
                        raise ValueError('bad delta vector')
                    self.adjusted.w[key]=w+d.reshape(w.shape)
                def __call__(self,x,mask,bp=False):
                    return (self.original if bp else self.adjusted)(x,mask,bp=bp)
            rt.net=OptionalHead(rt.net)
        rt.reserve151=ad.Reserve151(rt)
        stack.callback(rt.reserve151.close)
        rt.reserve151.blank.result()
        with sqlite3.connect((root/'engine/scripts/data/processed/seer_unity.sqlite').as_uri()+'?mode=ro',uri=True) as db:
            ad.hud110.catalog(db)
        session=MemorySession(rt,Path(__file__).parent)
        # Synthetic public draft probes the snapshot API without modifying the user session.
        ids=[int(pid) for pid,limit in zip(rt.pool.ids,rt.levels[0]) if int(limit)==-1 and int(pid) in rt.trained][:12]
        if len(ids)!=12:raise ValueError('draft schema')
        def bag(start):return [dict(pet_id=p,catch_time=start+i,slot=i+1) for i,p in enumerate(ids)]
        fixture=dict(rule_mode='sports',phase='ban',my_bag=bag(1),opponent_pool=bag(21),
                     my_bans=[],opp_bans=[],my_lineup=[])
        preview,_,_=rt.bp(fixture)
        if not preview['top'] or preview['top'][0].get('action_type')!='ban':raise ValueError('draft handshake')
        emit(dict(type='ready',step=rt.version['step'],sha256=rt.version['sha256'],api='r1-windows-snapshot-1'))
        for line in sys.stdin:
            try:
                obj=json.loads(line)
                if obj.get('type') not in ('bp_snapshot','battle_snapshot'):
                    raise ValueError()
                reply=handle_wild(rt,session,obj) if wild else None
                if reply is None:reply=session.process(obj)
                out=pack(rt,obj,reply)
                emit(out)
            except Exception as e:
                emit(dict(type='stop',status='局面解析失败',error=type(e).__name__))
        session.close_projection()

def pack(rt,msg,result):
    # Deliberately omit battle IDs, raw messages, player data, legal-action internals and timestamps.
    out=dict(type=result.get('type','stop'),turn=result.get('turn',0),phase=result.get('phase',''))
    if result.get('wild'):out['wild']=True
    if out['type']!='advice':
        status=result.get('status','暂停建议')
        # Known statuses only. Do not pass arbitrary messages from match input to disk.
        allow=('胜利','落败','平局','等待结算','等待对方选人','等对手禁完','选好了，等开打','场上这只没学过，先自己打',
               '正在读双方精灵','选人信息不全','违反竞技限制','候选不全','缺合法动作','非竞技对局',
               '局面不符，暂停建议','选人已结束','引擎与实况不符','选人通信不完整','没有可确认的动作',
               '没读到你的 12 只，打完这局会自动恢复','配招不全','缺己方六只')
        out['status']=status if status in allow else '局面暂不可用，等下一次更新'
        if out.get('wild') and isinstance(status,str) and status.startswith('狂野') and len(status)<90:
            out['status']=status
        return out
    out['win_prob']=round(float(result['win_prob']),6)
    fields=('action_type','label','pet_id','to_pet_id','skill_id','item_id','confidence')
    out['top']=[{k:a[k] for k in fields if k in a} for a in result.get('top',[])[:3]]
    phase=out['phase']
    if phase in ('ban','starter','lineup'):
        current=msg['bp']
        if out.get('wild') and result.get('plan'):
            out['plan']=[{k:p[k] for k in ('pet_id','label','slot')} for p in result['plan']]
            return out
        slots={p.get('catch_time'):p.get('slot') for p in current['opponent_pool' if phase=='ban' else 'my_bag']}
        if phase=='ban':
            chosen=list(current.get('my_bans',[]))
            sequence=[]
            step=result
            while len(chosen)<3 and step.get('top'):
                pick=step['top'][0]
                if pick.get('catch_time') in chosen:break
                sequence.append(pick)
                chosen.append(pick['catch_time'])
                if len(chosen)<3:
                    try:step,_,_=rt.bp(dict(current,my_bans=chosen))
                    except (ValueError,KeyError):break
        else:
            sequence=result.get('selection',[])
        out['plan']=[dict(pet_id=p['pet_id'],label=rt.names.get(p['pet_id'],'未知精灵'),slot=slots.get(p.get('catch_time'))) for p in sequence]
    else:
        cur=msg.get('battle',{}).get('_live',{}).get('current',{})
        out['pair']=[rt.names.get(cur.get(side,{}).get('pet_id'),'未知') for side in ('player','enemy')]
    if result.get('uncertain') or result.get('notice') or result.get('mode_warning'):
        out['caution']=True
    return out

if __name__=='__main__':
    for f in (sys.stdin,sys.stdout,sys.stderr):f.reconfigure(encoding='utf-8')
    try:core(Path(sys.argv[1]).resolve(),sys.argv[2] if len(sys.argv)>2 else '', '--wild' in sys.argv[3:])
    except Exception as e:
        emit(dict(type='failure',error=type(e).__name__))
        if '--debug' in sys.argv:
            import traceback
            traceback.print_exc()
        sys.exit(1)
