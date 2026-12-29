"""Experimental wild-only adapter for the public offline model APIs.

No client, I/O or capture hooks. Preserve the mode tag. Require the explicit wild
label, a complete 12-vs-12 board or six participants on both sides and unambiguous
species. The learned model was trained for other rules, so all scores are estimates.
"""
from __future__ import annotations

from types import SimpleNamespace
import weakref

import numpy as np
import advise as ad
import policy
from draft import Draft, FREE


class Pause(Exception):
    """Only constant messages constructed in this module may reach the UI."""


def need(test, why='狂野快照不完整，暂停建议'):
    if not test:
        raise Pause(why)


def integer(v):
    need(type(v) is int and 0 < v <= 2**31-1)
    return v


def unique_pets(rt, pets):
    need(isinstance(pets,list) and all(type(p) is dict for p in pets))
    ids=[integer(p.get('pet_id')) for p in pets]
    need(len(set(ids))==len(ids),'狂野有重复精灵，无法区分个体')
    need(all(i in rt.index and i in rt.trained for i in ids),'狂野有模型未学过的精灵')
    return ids


def free_rules(rt):
    # The standard vocabulary includes extra rows for species outside its roster.
    # Their features must agree with the no-quota mode too.
    levels=np.full_like(rt.levels,FREE)
    public=rt.pool.rules.public(levels)
    public[:,1::2]=FREE/12.
    return levels,public


def draft(rt,ctx,b):
    bags=[b['my_bag'],b['opponent_pool']]
    need(all(isinstance(bag,list) and len(bag)==12 for bag in bags),
         '狂野只支持双方完整的 12 选 6')
    ids=[unique_pets(rt,bag) for bag in bags]
    positions=[]
    for bag in bags:
        need({integer(p.get('slot')) for p in bag}==set(range(1,13)),'狂野候选槽位不完整')
        positions.append({integer(p.get('catch_time')):i for i,p in enumerate(bag)})
        need(len(positions[-1])==12,'狂野候选个体编号重复')
    signature=[[(p['slot'],p['pet_id'],p['catch_time']) for p in bag] for bag in bags]
    need(ctx.signature in (None,signature),'狂野候选名单发生变化')
    ctx.signature=signature
    levels,public=free_rules(rt)
    view=Draft(rt.pool,np.asarray([[[rt.index[k] for k in t] for t in ids]],np.int32),levels)
    view.public=public
    bans=[b.get('opp_bans',[]),b.get('my_bans',[])]
    for s,cur in enumerate(bans):
        need(isinstance(cur,list) and len(cur)<=3 and len(set(cur))==len(cur))
        for k in cur:
            need(integer(k) in positions[s],'狂野禁用编号与候选不符')
            view.banned[0,s,positions[s][k]]=True
    phase=b.get('phase')
    need(phase in ('ban','starter','lineup'),'狂野选人阶段未确认')
    choices=[]
    if phase=='ban':
        need(len(bans[1])<3,'狂野等待对方禁选')
        view.turn=len(bans[1])
    else:
        need(all(len(group)==3 for group in bans),'狂野等待双方各禁三只')
        ctx.allowed=[set(ids[s])-set(ids[s][positions[s][k]] for k in bans[s]) for s in (0,1)]
        ctx.board=[1]+[ids[s][positions[s][k]] for s in (0,1) for k in bans[s]]+ids[1]
        view.turn=3
        if phase=='lineup':
            first=integer(b.get('my_starter'))
            known=b.get('my_lineup',[])
            need(isinstance(known,list) and len(set(known))==len(known))
            choices=[first]+[integer(k) for k in known if k!=first]
            need(len(choices)<=6)
            for i,k in enumerate(choices):
                need(k in positions[0] and k not in bans[0],'狂野已选阵容与禁选冲突')
                view.chosen[0,0,positions[0][k]]=i+1
            if b.get('opp_starter') is not None:
                k=integer(b['opp_starter'])
                need(k in positions[1] and k not in bans[1],'狂野对手首发无效')
                view.chosen[0,1,positions[1][k]]=1
            need(len(choices)<6,'狂野已选满六只，等待开局')
            view.turn+=len(choices)
    s=int(phase=='ban')
    prefix={'ban':'禁','starter':'首发','lineup':'选'}[phase]
    opts=[dict(action_type=phase,pet_id=p['pet_id'],catch_time=p['catch_time'],
               label=prefix+' '+rt.names[p['pet_id']]) for p in bags[s]]
    steps=3-len(bans[1]) if s else 6-len(choices)
    result=None
    for _ in range(steps):
        x,mask=view.view()
        proposal=rt.score(x[:,0],mask[:,0],opts,True)
        if result is None:result=proposal
        best=proposal['top'][0]['catch_time']
        j=positions[s][best]
        need(mask[0,0,j])
        choices.append(best)
        if s:view.banned[0,1,j]=True
        else:view.chosen[0,0,j]=len(choices)
        view.turn+=1
    result['plan']=[dict(pet_id=ids[s][positions[s][k]],slot=bags[s][positions[s][k]]['slot'],
                         label=rt.names[ids[s][positions[s][k]]]) for k in choices]
    return result,phase,0


def reserve(rt,session):
    # Same prewarmer as the stock assistant, but this native view belongs
    # exclusively to wild mode. It never shares the regular session's arena.
    if not hasattr(session,'_wild_reserve'):
        session._wild_reserve=ad.Reserve151(rt)
        weakref.finalize(session,session._wild_reserve.close)
    return session._wild_reserve


def make_session(rt,session,ctx):
    # A new match always runs Session.reset(), which starts a fresh native battle.
    # known_only never journals or estimates missing species.
    other=reserve(rt,session).blank.result()
    branch=ad.Session(other,session.root)
    other.levels,other.public=free_rules(other)
    branch.bid=ctx.bid
    branch.board=ctx.board
    branch.opponent_size=6
    if ctx.allowed:
        branch.candidates=dict(own=sorted(ctx.allowed[0]),other=sorted(ctx.allowed[1]))
    return branch


def battle(rt,session,ctx,b):
    live=b['_live']
    history=b['turns']
    need(isinstance(history,list) and len(history)<=50)
    need(all(type(r) is dict and r.get('turn')==i and 'state_source' not in r
             for i,r in enumerate(history,1)),'狂野回合记录不连续')
    players=b['players']
    own=unique_pets(rt,players['player']['pets'])
    enemy=unique_pets(rt,players['enemy']['pets'])
    need(len(own)==6 and players['player'].get('team_size',6)==6 and
         players['enemy'].get('team_size')==6 and 1<=len(enemy)<=6,
         '狂野只支持双方六只的对局')
    if ctx.allowed:
        need(set(own)<=ctx.allowed[0] and set(enemy)<=ctx.allowed[1],'狂野出战精灵与禁选不符')
    need(ctx.own in (None,set(own)),'狂野出战名单发生变化')
    ctx.own=set(own)
    winner=(b.get('result') or {}).get('winner')
    if winner is not None:
        need(winner in ('player','enemy','draw'))
        ctx.closed=True
        ctx.branch=None
        return dict(type='end',turn=len(history),wild=True,
                    status={'player':'胜利','enemy':'落败','draw':'平局'}[winner])
    need(not ctx.closed and len(history)<50,'狂野等待结算')
    need(live.get('trigger') in ('battle_begin','turn_end','decision','switch') and
         'visible_actions' not in live and not live.get('partial') and not live.get('missing'),
         '狂野等待完整决策快照')
    turn=len(history)+1
    need(live.get('round')==turn,'狂野等待新回合')
    current=live['current']
    notes=[]
    state=ad.safe_state(current,notes,'当前')
    need(state['player']['pet_id'] in own and state['enemy']['pet_id'] in enemy,
         '狂野场上精灵身份不明')
    for side,team in (('player',own),('enemy',enemy)):
        bench=current[side].get('bench_hp',[])
        if bench:
            known=unique_pets(rt,bench)
            need(set(known)<=set(team),'狂野后排身份不明')
        hp=state[side]['hp']
        need(hp<=state[side].get('max_hp',hp))
    need(len(own)==6 and all(1<=len(p['skills'])<=5 for p in players['player']['pets']),
         '狂野己方配招不全')
    raw=live.get('legal_actions')
    need(isinstance(raw,list) and 0<len(raw)<=18,'狂野缺少合法动作')
    legal=ad.actions(raw)
    need(len(legal)==len(raw) and len({tuple(sorted(a.items())) for a in legal})==len(legal),
         '狂野动作缺失或重复')
    need(all(a.get('to_pet_id') is None or a['to_pet_id'] in own for a in legal))
    if ctx.branch is None:ctx.branch=make_session(rt,session,ctx)
    branch=ctx.branch
    r=branch.rt
    branch.revealed.update(enemy)
    need(len(branch.revealed)<=6,'狂野对手身份有歧义')
    if not branch.started or history[:len(branch.history)]!=branch.history or r.equipment(players)!=r.gear:
        branch.reset(b)
    r.versions(players)
    r.match123.refresh(b)
    for rec in history[len(branch.history):]:
        branch.settle(rec)
    switches=live.get('pending_switches') or [
        dict(side=s,to_pet_id=state[s]['pet_id']) for s in branch.pre['replace']
        if state[s]['pet_id']!=branch.pre[s]['pet_id']]
    branch.replace(switches,turn)
    for pet in state.values():
        if pet['hp'] and any(v['id']==62 and not v.get('engine_mark') and 0<v['lv']<=3
                             for v in pet.get('signs',[])):pet['immune']=True
    branch.lives.publish(current,state)
    ad.buffs85.read(ad.round_drains(current,state,notes),state,notes,r,b)
    branch.pre=r.sync(state,live=True)
    unseen=branch.pre['replace']==['enemy']
    view=state
    seen=current
    if unseen:
        gone=dict(pet_id=state['enemy']['pet_id'],hp=0)
        view=dict(state,enemy=gone)
        seen=dict(current,enemy=gone)
    if branch.pre['player'].get('action_locked') and branch.pre['player']['pet_id']==state['player']['pet_id']:
        view=dict(view,player=dict(state['player'],action_locked=True))
    _,legal=ad.buffs85.rescue(history,legal)
    legal,_,_=ad.hud110.filter_actions(r,legal,seen,view)
    provided=[policy.action(a) for a in raw]
    legal=[a for a in legal if policy.action(a) in provided]
    need(legal,'狂野无可确认的合法动作')
    phase='replace' if not state['player']['hp'] or all('to_pet_id' in a for a in legal) else 'fight'
    if unseen:
        foes=branch.reserves(history,state)
        unknown=0 if branch.board else 6-len(branch.revealed.union(r.known_foe))
        if unknown>0 or not foes:foes[0]=max(1,unknown)
        result=r.blind(state,dict(legal_actions=legal),branch.board,foes)
    else:
        result=r.decide(state,dict(legal_actions=legal),branch.board)
    need(result['top'] and all(policy.action(a) in provided for a in result['top']))
    return result,phase,turn


def handle(rt,session,msg):
    """Only explicitly wild records reach this path. Never retag a message."""
    kind=msg.get('type')
    if kind not in ('bp_snapshot','battle_snapshot'):return None
    is_bp=kind=='bp_snapshot'
    data=msg.get('bp' if is_bp else 'battle')
    if not isinstance(data,dict):return None
    ctx=getattr(session,'_wild',None)
    bid=data.get('session_id' if is_bp else 'battle_id')
    mode=data.get('rule_mode')
    if mode!='wild':
        if ctx and bid==ctx.bid:
            return dict(type='stop',wild=True,status='狂野模式标记变化，暂停建议')
        if ctx:session._wild=None
        return None
    try:
        integer(bid)
        if ctx is None or ctx.bid!=bid:
            ctx=session._wild=SimpleNamespace(bid=bid,signature=None,board=None,allowed=None,
                                              branch=None,closed=False,own=None)
        need(msg.get('source')!='screen' and not data.get('partial') and not data.get('missing'))
        need(all(data.get(k,6)==6 for k in ('team_size','battle_size','lineup_size')),
             '狂野只支持双方六只的对局')
        need('fight_type' not in data or data['fight_type']==0,'狂野战斗类别未确认')
        if is_bp:
            need(not ctx.closed and ctx.own is None,'狂野选人已结束')
            reply=draft(rt,ctx,data)
            reserve(rt,session)  # warm up while the user picks
        else:
            reply=battle(rt,session,ctx,data)
        if isinstance(reply,dict):return reply
        result,phase,turn=reply
        return dict(type='advice',wild=True,mode_warning='狂野 6v6 实验性建议',
                    phase=phase,turn=turn,top=result['top'][:3],win_prob=result['win_prob'],
                    plan=result.get('plan',[]))
    except Pause as err:
        return dict(type='stop',status=str(err),wild=True)
    except (KeyError,TypeError,ValueError,IndexError,AttributeError,StopIteration,RuntimeError,OverflowError):
        if ctx:ctx.branch=None
        return dict(type='stop',status='狂野局面无法完整复原，暂停建议',wild=True)
