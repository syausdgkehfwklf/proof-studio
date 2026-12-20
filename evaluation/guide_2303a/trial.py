"""Two 2.3.03A rounds. Offline by default. Locks are acquired before each request."""
import argparse
import asyncio
from datetime import datetime
import json
import secrets
import httpx
from .design import g, BASE, LOCK, PROMPT, MODELS, data, design, qualified
from .protect import offline, context
from .transport import check

RUNS = BASE/'runs'
RUNTIME = g.db.DATA/'guide-2.3.03A'
FREEZE = BASE/'freeze.json'


def fingerprints():
    g.require(g.read(LOCK)==design(),'case or criteria changed')
    g.require(g.read(BASE/'offline-final.json')==offline(),'offline checks changed')
    files=[LOCK,PROMPT,BASE/'protect.py',BASE/'trial.py',BASE/'offline-final.json',
           BASE.parent/'guide_2303.py',BASE.parent/'pretest_2204.py']
    return {p.name:g.digest(p.read_text('utf8')) for p in files}


def candidates(stage):
    if stage=='original':
        return MODELS
    g.require(stage=='new','unknown set')
    from .score import score
    previous=score('original')
    allow=tuple(k for k in MODELS if qualified(previous['summary'][k]))
    g.require(allow,'no eligible candidate')
    return allow


def source(stage):
    return PROMPT.read_text('utf8').strip(),[r[:4] for r in data(stage)]


def preflight(stage):
    src=source(stage)
    rows=data(stage)
    sizes=[]
    for i in range(1,25):
        state=context(rows[i-1][1])
        g.require(state.help==rows[i-1][5], 'help evidence mismatch')
        msgs=g.messages(src,i,g.DS,{})
        g.require(msgs==g.messages(src,i,g.QW,{}),'input difference')
        sizes.append(sum(len(m['content'].encode()) for m in msgs)+32*len(msgs)+64)
    g.require(30*sum(g.RESERVE.values())<=g.CAP,'budget')
    print('Verified',stage,'24 inputs, upper input estimate',max(sizes),flush=True)
    return src


def key(i,k,first):
    return f"{i:02}"+('A' if first[i-1]==k else 'B')


def blind(stage):
    root=RUNS/stage
    order=g.read(root/'manifest.json')['first']
    shown=[]
    for i in g.PAIRS:
        for k in MODELS:
            path=g.path(root,i,k)
            if not path.exists():
                continue
            r=g.read(path)
            o=g.unpack(r['answer'])
            content=' | '.join(o[t] for t in ('assistance','action','target','student','basis')) if o else r['answer']
            shown.append((key(i,k,order),content or '[空答]'))
    for code,answer in sorted(shown):
        print(code,answer)


def history(stage,allowed):
    root,locks=RUNS/stage,RUNTIME/stage
    rows=g.history(root,locks)
    g.require(all(k in allowed for i,k in rows),'candidate mismatch')
    for i,k in rows:
        r=rows[i,k]
        g.require(r['messages']==g.messages(source(stage),i,k,rows) and
                  r['case']==data(stage)[g.case(i)-1][0] and g.known(r),'history mismatch')
    return rows


async def run(stage,mode):
    frozen=fingerprints()
    g.require(g.read(FREEZE)==frozen,'changed protocol')
    allowed=candidates(stage)
    src=preflight(stage)
    root,locks=RUNS/stage,RUNTIME/stage
    root.mkdir(parents=True,exist_ok=True)
    locks.mkdir(parents=True,exist_ok=True)
    records=history(stage,allowed)
    g.require(check(),'TLS unavailable before send')
    profiles=g.load_profiles()
    params={k:g.options(profiles[k]) for k in allowed}
    f=root/'manifest.json'
    if not f.exists():
        pick=lambda:secrets.choice(MODELS)
        g.write_new(f,dict(first=[pick() for _ in range(24)]+[pick()]*3+[pick()]*3,
                           frozen=frozen,options=params))
    meta=g.read(f)
    g.require(meta['frozen']==frozen and meta['options']==params,'config changed')
    ids=range(1,26) if mode=='start' else [int(mode)]
    async with httpx.AsyncClient(follow_redirects=False,trust_env=False,timeout=45,
        transport=httpx.AsyncHTTPTransport(retries=0,trust_env=False,
                    limits=httpx.Limits(max_keepalive_connections=0))) as client:
        for i in ids:
            group=[k for k in g.order(i) if k in allowed]
            missing=[k for k in group if (i,k) not in records]
            if not missing:
                continue
            g.require(all((j,k) in records for j in range(1,min(i,25)) for k in group),
                      'incomplete fixed history')
            if i>24 and (i-1)%3:
                g.require(all((i-1,k) in records for k in group),'missing prior utterance')
                review=g.read(root/f'continue-{i-1}.json')
                g.require(review==approval(stage,i-1,records,allowed),'prior not approved')
            tasks={k:g.messages(src,i,k,records) for k in group}
            ext=[[m for m in task if m['role']!='assistant'] for task in tasks.values()]
            g.require(ext[0]==ext[-1],'different student inputs')
            for k in missing:
                g.require(len(records)<30*len(allowed) and
                      sum(g.reserved(v) for v in records.values())+g.RESERVE[k]<=g.CAP,'limit reached')
                now=datetime.now(g.CN)
                g.require(now.date().isoformat()=='2026-12-20','verify current pricing')
                token=secrets.token_hex(10)
                started=now.isoformat()
                g.write_new(g.path(locks,i,k),dict(id=token,started=started))
                result=await g.call(client,profiles[k],tasks[k],params[k])
                r=dict(pair=i,case=src[1][g.case(i)-1][0],id=token,profile=k,
                       started=started,ended=datetime.now(g.CN).isoformat(),options=params[k],
                       messages=tasks[k],requested=profiles[k]['model'],**result)
                g.write_new(g.path(root,i,k),r)
                records[i,k]=r
                g.ensure_scope(r)
                g.require(g.known(r) and 'cached' in r['metrics'],'unverified billing')
            print('Round',i,'count',len(records),flush=True)


def approval(stage,i,records,allowed):
    g.require(i in (25,26,28,29),'non-continuation')
    return sorted(g.digest(g.student_phrase(records[i,k])) for k in allowed)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--stage',choices=['original','new'],default='original')
    opts=parser.add_mutually_exclusive_group()
    opts.add_argument('--live',choices=['start','26','27','28','29','30'])
    opts.add_argument('--blind',action='store_true')
    opts.add_argument('--approve',type=int,choices=[25,26,28,29])
    opts.add_argument('--freeze',action='store_true')
    a=parser.parse_args()
    if a.live:
        asyncio.run(run(a.stage,a.live))
    elif a.blind:
        blind(a.stage)
    elif a.approve:
        allow=candidates(a.stage)
        saved=history(a.stage,allow)
        g.write_new(RUNS/a.stage/f'continue-{a.approve}.json',approval(a.stage,a.approve,saved,allow))
    else:
        frozen=fingerprints()
        preflight(a.stage)
        if a.freeze and not FREEZE.exists():
            g.write_new(FREEZE,frozen)
        g.require(g.read(FREEZE)==frozen,'protocol changed')
        print('Protocol frozen. No API calls.')


if __name__=='__main__':
    main()
