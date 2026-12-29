"""Read append-only official snapshots locally and compare independent decisions."""
import argparse, concurrent.futures as cf, json, os, queue, subprocess, sys, threading, time
from pathlib import Path

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
import model_registry as registry
BASE=registry.BASE
STATE=HERE/'state'
HOMES={'B':BASE/'balusi-v1.5.0'/'Windows-x64','Y':BASE/'yiyou-v1.5.0'/'Windows-x64'}
NAMES={'B':'巴鲁斯 1.5','Y':'伊优 1.5','D':'实验版巴鲁斯'}
PHASES={'ban':'禁对手','starter':'选首发','lineup':'选后排','fight':'回合行动','replace':'倒下后换人'}
FILES=('bp.jsonl','snapshots.jsonl')

def save(value):
    STATE.mkdir(exist_ok=True)
    tmp=STATE/'latest.tmp'
    tmp.write_text(json.dumps({**value,'written_at':round(time.time(),3)},ensure_ascii=False,indent=1),encoding='utf-8')
    for _ in range(8):
        try:os.replace(tmp,STATE/'latest.json');return
        except PermissionError:time.sleep(.02)
    raise PermissionError()

class Worker:
    def __init__(self,key,model,delta=None,wild=False):
        self.key=key
        self.model=model
        self.base=model.home
        argv=[str(self.base/'runtime/python.exe'),'-I','-B','-X','utf8',str(HERE/'infer.py'),str(self.base)]
        argv.append(str(delta.resolve()) if key=='D' else '')
        if wild:argv.append('--wild')
        env=os.environ.copy()
        env['PATH']=os.pathsep.join([os.path.join(env['SYSTEMROOT'],'System32'),env['SYSTEMROOT']])
        self.p=subprocess.Popen(argv,cwd=HERE,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,encoding='utf-8',creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),env=env)
    def read(self):
        line=self.p.stdout.readline()
        if not line:raise RuntimeError(self.key+' exited')
        reply=json.loads(line)
        if reply.get('type')=='failure':raise RuntimeError(self.key+' unavailable')
        if reply.get('type')=='ready':
            if (reply.get('step'),reply.get('sha256'),reply.get('api'))!=(self.model.step,self.model.sha256,registry.API):
                raise ValueError('model handshake mismatch')
        return reply
    def query(self,line):
        self.p.stdin.write(line+'\n')
        self.p.stdin.flush()
        return self.read()
    def close(self):
        if self.p.poll() is None:
            try:self.p.stdin.close();self.p.wait(timeout=1)
            except (subprocess.TimeoutExpired,OSError):
                self.p.kill()
                self.p.wait(timeout=5)
        if not self.p.stdin.closed:self.p.stdin.close()
        self.p.stdout.close()

def draft_shortcut(row):
    """One-based slot numbers from the current recommendation, for fast reading."""
    phase=row.get('phase')
    plan=row.get('plan') or []
    if phase not in ('ban','starter','lineup') or row.get('wild') or not plan:return ''
    slots=[p.get('slot') for p in plan]
    if (any(type(s) is not int or not 1<=s<=12 for s in slots)
            or len(set(slots))!=len(slots)):return ''
    if phase=='ban':
        return '禁  '+' › '.join(map(str,slots)) if len(slots)<=3 else ''
    if len(slots)!=6:return ''
    return f'首 {slots[0]}  |  '+'  '.join(map(str,slots[1:]))

class Pair:
    def __init__(self,delta=None,wild=False,models=None):
        self.models=models if models is not None else registry.selected()
        self.workers={}
        self.threads=cf.ThreadPoolExecutor(max_workers=3,thread_name_prefix='read-model')
        self.delta=delta
        self.wild=wild
    def begin(self):
        # Preflight both packages before executing either one. Reuse checks for identical columns.
        for f in [self.threads.submit(registry.checked,m) for m in set(self.models.values())]:f.result()
        for key in ('BYD' if self.delta else 'BY'):
            self.workers[key]=Worker(key,self.models['B' if key=='D' else key],self.delta,self.wild)
        return {k:self.threads.submit(v.read) for k,v in self.workers.items()}
    def compare(self,line):
        t=time.monotonic()
        runs={k:self.threads.submit(v.query,line) for k,v in self.workers.items()}
        answers={k:f.result(timeout=40) for k,f in runs.items()}
        for row in answers.values():
            shortcut=draft_shortcut(row)
            if shortcut:row['slot_line']=shortcut
        ms=round(1000*(time.monotonic()-t))
        a,b=answers['B'],answers['Y']
        valid=all(x.get('top') for x in (a,b)) and (a.get('phase'),a.get('turn'))==(b.get('phase'),b.get('turn'))
        if valid:
            if a.get('plan') and b.get('plan'):
                aa=[z['pet_id'] for z in a['plan']];bb=[z['pet_id'] for z in b['plan']]
                if aa==bb:agreement='same'
                elif set(aa)==set(bb) and (a['phase']=='ban' or aa[0]==bb[0]):agreement='order'
                else:agreement='different'
            else:
                agreement='same' if a['top'][0]['label']==b['top'][0]['label'] else 'different'
        else:agreement='unavailable'
        chosen=next((v for v in (a,b) if v.get('top')),a)
        return dict(status='advice' if chosen.get('top') else chosen.get('type','stop'),phase=chosen.get('phase',''),
           turn=chosen.get('turn',0),pair=chosen.get('pair',[]),agreement=agreement,ms=ms,models=answers,
           wild=bool(chosen.get('wild')))
    def close(self):
        for w in self.workers.values():w.close()
        self.threads.shutdown(wait=False,cancel_futures=True)

def latest(homes,cutoff):
    # Open only the two text snapshot files; no recorder, process or network access.
    best=None
    for key,h in homes.items():
        p=h/'logs'
        if not p.is_dir():continue
        try: folders=list(p.iterdir())
        except OSError:continue
        for folder in folders:
            if not folder.name.isdigit() or folder.is_symlink():continue
            for name in FILES:
                try:
                    path=folder/name
                    st=path.stat()
                    if st.st_mtime<cutoff or not st.st_size or path.is_symlink():continue
                    z=(st.st_mtime_ns,key,folder)
                    if best is None or z>best:best=z
                except OSError:continue
    return best

class Follow:
    def __init__(self,folder):
        self.folder=folder
        self.offsets={k:0 for k in FILES}
    def read(self):
        for name in FILES:
            p=self.folder/name
            try:
                if p.is_symlink() or not p.is_file():continue
                with p.open('rb') as f:
                    if p.stat().st_size<self.offsets[name]:self.offsets[name]=0
                    f.seek(self.offsets[name])
                    while True:
                        line=f.readline()
                        if not line.endswith(b'\n'):break
                        self.offsets[name]=f.tell()
                        if not line.strip():continue
                        try:
                            raw=line.decode('utf-8-sig').strip()
                            parsed=json.loads(raw)
                        except (UnicodeError,ValueError):
                            yield None
                            continue
                        if not isinstance(parsed,dict):continue
                        if parsed.get('type') in ('bp_snapshot','battle_snapshot'):yield raw
            except OSError:continue

def stopped(event):
    return event.is_set() or (STATE/'stop.request').exists()

def launch_pair(args,event,send):
    failures=[]
    for choice in registry.options(getattr(args,'left',None),getattr(args,'right',None)):
        if stopped(event):return None,failures
        if choice is None:
            failures.append('配置不可用')
            continue
        clock=time.monotonic()
        pair=Pair(args.delta,args.wild,choice)
        success=False
        try:
            info={k:m.brief() for k,m in choice.items()}
            if args.delta:info['D']=dict(info['B'],label='实验版 '+info['B']['label'])
            send(dict(status='loading',versions=info,message=('前一组合未通过，正在验证备用版本。' if failures else '校验并预热中，请等到已就绪再匹配。')))
            waiting=pair.begin()
            last=None
            while True:
                if stopped(event):return None,failures
                ready=[]
                for k,f in waiting.items():
                    if not f.done():continue
                    if f.result().get('type')!='ready':raise RuntimeError('missing model handshake')
                    ready.append(info[k]['label'])
                if len(ready)==len(waiting):break
                if last!=ready:
                    send(dict(status='loading',versions=info,message=('、'.join(ready)+' 已就绪。' if ready else '')+'正在预热，请稍候。'))
                    last=ready
                if time.monotonic()-clock>200:raise TimeoutError()
                event.wait(.2)
            registry.mark_good(choice)
            success=True
            return pair,failures
        except Exception as exc:
            failures.append(str(exc) if isinstance(exc,registry.Incompatible) else type(exc).__name__)
        finally:
            if not success:pair.close()
    return None,failures

def stream(args,event,send):
    start=time.time()
    pair=None
    try:
        pair,issues=launch_pair(args,event,send)
        if pair is None:
            if not stopped(event):send(dict(status='error',message='所选与备用组合均未能载入。'+(' / '.join(issues))[:110]))
            return
        meta={k:m.brief() for k,m in pair.models.items()}
        if args.delta:meta['D']=dict(meta['B'],label='实验版 '+meta['B']['label'])
        def publish(row):send(dict(row,versions=meta,fallback=bool(issues),fallback_reason=issues[:2]))
        notice='已回退到可用组合。' if issues else ''
        publish(dict(status='ready',message=notice+('已就绪。狂野为实验功能，请只开一个原版助手。' if args.wild else '已就绪。请只开一个原版助手，进入竞技模式。')))
        active=None; stream=None; last=0; source=None; stamp=0; alerted=False
        homes=HOMES.copy()
        for m in pair.models.values():
            if m.home not in homes.values():homes[m.id]=m.home
        if args.source!='auto':homes={args.source:homes[args.source]}
        while not stopped(event):
            now=time.time()
            if active is None or now-last>.65:
                newest=latest(homes,start-18)
                if newest and newest[1:]!=active:
                    _,source,folder=newest
                    active=newest[1:];stream=Follow(folder)
                    publish(dict(status='sync',message='正在同步新对局，请稍候。'))
                last=now
            if stream is not None:
                updates=list(stream.read())
                if updates:
                    # Replay every state internally to retain history. Never display an old turn in a backlog.
                    while updates and not stopped(event):
                        if len(updates)>1:
                            publish(dict(status='sync',message='同步本局前序状态中，请以原版窗口为准。'))
                        for raw in updates:
                            if stopped(event):return
                            view=pair.compare(raw) if raw else {'status':'stop','message':'跳过损坏的快照，等待下一条。'}
                        updates=list(stream.read())
                    if stopped(event):return
                    stamp=time.time()
                    alerted=False
                    publish(dict(view,source=source))
                    if view['status'] in ('end','stop'):stamp=0
                elif stamp and now-stamp>30 and not alerted:
                    publish(dict(status='stale',message='30 秒没有新快照，已隐藏旧建议。请检查原版助手。'))
                    alerted=True
            event.wait(.12 if active else .35)
    except Exception as e:
        send(dict(status='error',message='加载或同步失败（'+type(e).__name__+'）。请检查所选版本与完整性，关闭后重开。'))
    finally:
        if pair:pair.close()

def run_gui(args):
    import tkinter as tk
    root=tk.Tk()
    root.title('双模型对照 · '+('竞技 / 狂野实验' if args.wild else '巅峰竞技'))
    root.configure(bg='#102836');root.attributes('-topmost',True)
    root.resizable(True,True)
    root.minsize(500 if not args.delta else 730,285)
    root.geometry(('564x343' if not args.delta else '816x343')+'+32+75')
    event=threading.Event();q=queue.Queue()
    def display(row):
        save(row);q.put(row)
    def label(host,text,size,color,bg,**kw):
        return tk.Label(host,text=text,font=('Microsoft YaHei UI',size,kw.pop('weight','normal')),
                        background=bg,foreground=color,anchor='w',justify='left',**kw)
    ink='#102836'
    top=tk.Frame(root,bg=ink);top.pack(fill='x',padx=12,pady=(9,2))
    heading=label(top,'模型预热中',12,'#f0f6fb',ink,weight='bold');heading.pack(side='left')
    pin=tk.BooleanVar(value=True)
    tk.Checkbutton(top,text='置顶',variable=pin,bg=ink,fg='#c9e3e5',selectcolor=ink,activebackground=ink,
        activeforeground='white',command=lambda:root.attributes('-topmost',pin.get())).pack(side='right')
    tag=label(top,'',11,'#7ce3c6',ink,weight='bold');tag.pack(side='right',padx=12)
    subtitle=label(root,'',10,'#c3dbe2',ink)
    subtitle.pack(fill='x',padx=12,pady=(1,5))
    cards=tk.Frame(root,bg=ink);cards.pack(fill='both',expand=True,padx=7)
    views={};titles={}
    for i,k in enumerate('BYD' if args.delta else 'BY'):
        color={'B':'#08695b','Y':'#265898','D':'#79522f'}[k]
        back={'B':'#e3f4ef','Y':'#e7effa','D':'#fff2df'}[k]
        card=tk.Frame(cards,bg=back,padx=10,pady=6)
        card.grid(row=0,column=i,sticky='nsew',padx=4)
        cards.grid_columnconfigure(i,weight=1,uniform='same')
        area=label(card,NAMES[k],11,color,back,weight='bold');area.pack(fill='x');titles[k]=area
        first=label(card,'正在准备…',13,'#102836',back,weight='bold');first.pack(fill='x',pady=(4,4))
        details=label(card,'',10,'#1e3f4e',back);details.pack(fill='x')
        secondary=label(card,'',9,color,back);secondary.pack(fill='x',pady=(6,0))
        views[k]=(first,details,secondary)
    cards.grid_rowconfigure(0,weight=1)
    footer=tk.Frame(root,bg=ink);footer.pack(fill='x',padx=12,pady=6)
    tip=label(footer,'只看本地快照 · 不代替你点击',9,'#b5ccd5',ink);tip.pack(side='left')
    def folder():os.startfile(str(HOMES['Y']))
    tk.Button(footer,text='打开伊优目录',command=folder,font=('Microsoft YaHei UI',9),
              bg='#21465a',fg='white',activebackground='#37657b',activeforeground='white',relief='flat',padx=7).pack(side='right')
    def switch():
        from choose import window
        window(root)
    tk.Button(footer,text='切换模型',command=switch,font=('Microsoft YaHei UI',9),
              bg='#21465a',fg='white',activebackground='#37657b',activeforeground='white',relief='flat',padx=7).pack(side='right',padx=4)
    def draw(data):
        for k,meta in data.get('versions',{}).items():
            if k in titles:titles[k].config(text=meta['label']+'  ·  '+str(meta['step']))
        code=data.get('status')
        phase=data.get('phase','')
        turn=data.get('turn',0)
        txt={'loading':'模型预热中','ready':'已就绪','end':'本局结束','stop':'等待更新','sync':'同步中',
            'error':'暂不可用','stale':'等待新快照'}.get(code,PHASES.get(phase,'对局'))
        if phase in ('fight','replace'):txt='第 '+str(turn)+' 回合 · '+txt
        heading.config(text=('狂野实验 · ' if data.get('wild') else '')+txt)
        note={'same':'首选一致','order':'名单相同，顺序不同','different':'建议不同'}.get(data.get('agreement'),'')
        tag.config(text=note,fg='#ffd398' if note=='建议不同' else '#7ce3c6')
        line=data.get('message') or '   对   '.join(data.get('pair',[]))
        if phase in ('ban','starter','lineup'):
            if phase=='ban':line='按编号依次禁用，后两手会随前一手更新。'
            elif any(r.get('slot_line') for r in data.get('models',{}).values()):
                line='竖线左边是首发，右边是完整后排。只选还没选过的。'
            else:line='编号对应原版候选位。请核对首发和后排。'
        subtitle.config(text=line or '以原版助手最新状态为准')
        for k,(first,detail,sub) in views.items():
            row=data.get('models',{}).get(k,{})
            plan=row.get('plan',[])
            top=row.get('top',[])
            title=row.get('status') or ('等你开局' if code=='ready' else '—')
            desc='';more=''
            if plan:
                def member(z):return f"{z['slot'] or '·':>2}　{z['label']}"
                title=member(plan[0])
                desc='\n'.join(member(z) for z in plan[1:])
                more='依序禁用' if phase=='ban' else '第一个是首发'
                if row.get('slot_line'):
                    title=row['slot_line']
                    desc='\n'.join(member(z) for z in plan)
                    more=''
            elif top:
                title=top[0]['label']
                desc='\n'.join('备选　'+a['label'] for a in top[1:])
                more='首选权重 '+format(top[0]['confidence'],'.0%')+'   局势估计 '+format(row.get('win_prob',0),'.0%')
                if row.get('caution'):more+='\n有不确定信息，请对照原版提示'
            first.config(text=title,wraplength=218 if not top else 0);detail.config(text=desc);sub.config(text=more)
        source=NAMES.get(data.get('source'),data.get('source',''))
        tip.config(text=('备用组合 · ' if data.get('fallback') else '')+(('耗时 '+str(data.get('ms',0))+' ms · 权重不等于胜率') if source else '只读快照 · 切换在下次启动生效'))
    def poll():
        val=None
        while not q.empty():val=q.get()
        if val:draw(val)
        if (STATE/'stop.request').exists() and not event.is_set():quit();return
        root.after(90,poll)
    def quit():
        event.set();root.withdraw()
        def done():
            if thread.is_alive():root.after(70,done)
            else:root.destroy()
        done()
    root.protocol('WM_DELETE_WINDOW',quit)
    thread=threading.Thread(target=stream,args=(args,event,display),daemon=True)
    thread.start();poll();root.mainloop()

def main():
    import msvcrt
    p=argparse.ArgumentParser()
    p.add_argument('--headless',action='store_true')
    p.add_argument('--wild',action='store_true')
    p.add_argument('--delta',type=Path)
    p.add_argument('--left')
    p.add_argument('--right')
    p.add_argument('--source',choices=['auto','B','Y'],default='auto')
    p.add_argument('--stop',action='store_true')
    args=p.parse_args()
    STATE.mkdir(exist_ok=True)
    stop=STATE/'stop.request'
    if args.stop:stop.touch();return
    lock=(STATE/'instance.lock').open('a+b')
    try:msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
    except OSError:
        if not args.headless:
            import ctypes
            ctypes.windll.user32.MessageBoxW(0,'已有一个对照程序在运行。切换模式请先关闭原窗口或运行停止脚本。','双模型对照',64)
        return
    stop.unlink(missing_ok=True)
    try:
        if args.headless:
            def emit(data):
                save(data)
                if sys.stdout:print(json.dumps(data,ensure_ascii=False),flush=True)
            stream(args,threading.Event(),emit)
        else:run_gui(args)
    finally:
        if not (STATE/'latest.json').exists() or json.loads((STATE/'latest.json').read_text(encoding='utf-8')).get('status')!='error':
            save(dict(status='closed',message='对照已关闭。'))
        stop.unlink(missing_ok=True)
        lock.close()
if __name__=='__main__':main()
