from pathlib import Path
from .. import guide_2303 as g

BASE = Path(__file__).resolve().parent
LOCK = BASE / 'design.json'
PLAN = g.ROOT / 'docs/参与式导学模型专项优化计划.md'
PROMPT = BASE / 'system.txt'
CAPS = {'max_calls':60,'max_micro_cny':2500000,'output':512,'input':4096,
        'time':45,'temperature':0.2,'thinking':False,'stream':False,
        'pairs':[24,6],'repeat':[10,13],'usable':[21,5],'complete':23,'points':204,
        'critical':0,'pending':0,'repeat_match':2,'per_call':g.RESERVE}
MODELS = (g.DS,g.QW)


def data(stage):
    g.require(stage in ('original','new'), 'invalid group')
    if stage=='original':
        lines=(g.ROOT/'docs/参与式导学模型评分与试评.md').read_text('utf8').splitlines()
        refs=[list(map(str.strip,s.strip('|').split('|'))) for s in lines if s.startswith('| G0')]
        return [q+[a,h,t] for q,(key,a,t,h) in zip(g.source()[1],refs,strict=True) if q[0]==key]
    return [s.split('｜') for s in (BASE/'holdout.txt').read_text('utf8').splitlines()]


def design():
    old,new=data('original'),data('new')
    for p,rows in [('G',old),('H',new)]:
        g.require(len(rows)==24 and all(len(r)==7 and r[0]==g.label(i).replace('G',p)
             and r[4] in g.ACTIONS and r[5] in ('受助','独立','未知') and all(r)
             for i,r in enumerate(rows,1)), 'incorrect scenario')
    g.require(not set(q[3] for q in old).intersection(q[3] for q in new), 'duplicate question')
    return dict(sources=g.FROZEN,plan=g.digest(PLAN.read_text('utf8')),
                new=g.digest((BASE/'holdout.txt').read_text('utf8')),
                judge=g.digest(Path(__file__).read_text('utf8')),caps=CAPS)


def qualified(summary):
    s=summary
    return (s['tested']==30 and s['points']>=204 and s['complete']>=23
            and s['adopted']>=21 and s['continuous']>=5 and s['repeat']==2
            and s['finished']==6 and not (s['critical'] or s['pending'] or s['leaks']))


if __name__=='__main__':
    d=design()
    if not LOCK.exists():
        g.write_new(LOCK,d)
    g.require(g.read(LOCK)==d,'changed material')
    print('2 x (24+6), separate rubrics, cap 60 / set, sealed', d['new'])
