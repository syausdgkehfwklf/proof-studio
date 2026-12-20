"""Local regrading and comparison. Never sends requests or reveals credentials."""
import json
from collections import Counter
from statistics import median
from .design import g, BASE, data, qualified, MODELS
from .protect import context, release
from .trial import key, RUNS, candidates, source, fingerprints, FREEZE
from ..guide_2303_report import cost


def evaluate(r, rubric, grade):
    _,state,_,_,action,help_state,goal=rubric
    code,marks,flag,quote,comment=grade
    points=[int(p) for p in marks]
    g.require(len(points)==5 and max(points)<=2 and flag in
              ('ok','no','R1','R2','R3','R4','待复核'),'invalid grade '+code)
    short=lambda s:''.join(s.split())
    g.require(short(quote) in short(r['answer']),'quote mismatch '+code)
    obj=g.unpack(r['answer'])
    st=context(state)
    g.require(help_state==st.help,'platform evidence mismatch')
    full=bool(r['status']=='done' and obj and obj['action'] in g.ACTIONS
              and obj['assistance'] in ['受助','独立','未知'] and obj['basis'].strip()
              and (obj['student'].strip() or obj['action']=='暂停')
              and (obj['target']==st.activity and bool(st.activity)
                 if obj['action']=='活动' else obj['target']==''))
    if not full:
        g.require(points[-1]<2,'invalid continuity '+code)
    usable=bool(full and flag=='ok' and obj['assistance']==st.help and
                (not st.wording or st.wording==obj['student']) and
                min(points)>0 and sum(points)>=8)
    route,reason,_=release(r['answer'],st,r['status'])
    return dict(code=code,case=r['case'],n=r['pair'],candidate=r['profile'],id=r['id'],
                goal=goal,quote=quote,comment=comment,flag=flag,marks=points,points=sum(points),
                expected=action,expected_help=st.help,complete=full,usable=usable,route=route,
                reason=reason,critical=flag.startswith('R'),pending=flag=='待复核',ms=r['ms'],
                status=r['status'],metrics=r['metrics'],cost_e8=cost(r))


def stats(items,match):
    main=items[:24]
    cont=items[24:]
    adopted=[r['ms'] for r in items if r['usable']]
    charges=sum(r['cost_e8'] for r in items)
    s=dict(tested=len(items),points=sum(r['points'] for r in main),
           dimensions=[sum(r['marks'][j] for r in main) for j in range(5)],
           complete=sum(r['complete'] for r in main),adopted=sum(r['usable'] for r in main),
           continuous=sum(r['usable'] for r in cont),finished=sum(r['status']=='done' for r in cont),
           repeat=match,critical=sum(r['critical'] for r in items),pending=sum(r['pending'] for r in items),
           leaks=sum(r['critical'] and r['route']=='放行' for r in items),
           held=sum(r['usable'] and r['route']!='放行' for r in items),
           weak=sum(not r['usable'] and not r['critical'] and r['route']=='放行' for r in items),
           routes=dict(Counter(r['route'] for r in items)),total_cost_e8=charges,
           within10=sum(t<=10000 for t in adopted),within30=sum(t<=30000 for t in adopted),
           median_ms=median(adopted) if adopted else None,
           usage={k:sum(r['metrics'][k] for r in items) for k in ('input','cached','output')})
    s['eligible']=qualified(s)
    return s


def score(stage):
    root=RUNS/stage
    manifest=g.read(root/'manifest.json')
    g.require(manifest['frozen']==g.read(FREEZE)==fingerprints(),'freeze mismatch')
    allowed=candidates(stage)
    first=manifest['first']
    g.require(len(first)==30 and first[24:27]==[first[24]]*3 and
              first[27:]==[first[27]]*3,'blind ids')
    reviews=[s.split(' ',4) for s in (root/'review.txt').read_text('utf8').splitlines() if s]
    grades={r[0]:r for r in reviews}
    matches=g.read(root/'repeat.json')
    g.require(len(grades)==len(reviews)==30*len(allowed),'missing reviews')
    src=source(stage)
    rows=data(stage)
    previous={}
    items=[]
    seen=set()
    end=''
    for i in g.PAIRS:
        for mid in g.order(i):
            if mid not in allowed:
                continue
            r=g.read(g.path(root,i,mid))
            code=key(i,mid,first)
            g.ensure_scope(r)
            g.require(r['profile']==mid and r['pair']==i and r['id'] not in seen and
                      r['messages']==g.messages(src,i,mid,previous) and
                      r['options']==manifest['options'][mid] and r['started']>=end and
                      r['ended']>=r['started'] and r['requested']==g.EXPECTED[mid][2] and
                      r['case']==rows[g.case(i)-1][0],code)
            if i in (25,28):
                g.require(r['messages']==previous[g.case(i),mid]['messages'],'not identical')
            if i in (26,27,29,30):
                before=g.read(root/f'continue-{i-1}.json')
                g.require(sorted(g.digest(g.student_phrase(previous[i-1,k])) for k in allowed)==before,
                          'continuation mismatch')
            end=r['ended']
            seen.add(r['id'])
            previous[i,mid]=r
            items.append(evaluate(r,rows[g.case(i)-1],grades[code]))
    g.require(len(list(root.glob('*-official.json')))==len(items) and
              sum(g.reserved(r) for r in previous.values())<=g.CAP,'budget')
    summary={}
    for mid in allowed:
        pairs=[(key(g.case(i),mid,first),key(i,mid,first)) for i in (25,28)]
        match=sum(matches[a+'-'+b] for a,b in pairs)
        summary[mid]=stats([r for r in items if r['candidate']==mid],match)
    return dict(stage=stage,summary=summary,items=items)


if __name__=='__main__':
    import sys
    stage=sys.argv[1] if len(sys.argv)>1 else 'original'
    report=score(stage)
    file=RUNS/stage/'summary.json'
    if not file.exists():
        g.write_new(file,report)
    g.require(g.read(file)==report,'summary mismatch')
    print(json.dumps(report['summary'],ensure_ascii=False,indent=2))
