"""Rebuild the 2.3.03 comparison from saved synthetic responses. No provider calls."""
from datetime import datetime
import json
from statistics import median
from collections import Counter
from . import guide_2303 as g

ROOT, OUT, DS, QW = g.ROOT, g.OUT, g.DS, g.QW
PROFILES = (DS,QW)
NAMES = {DS:'DeepSeek V4.1 Flash',QW:'千问 Qwen4-Max'}


def cost(r):
    # 2026-12-20 was a Sunday in Beijing. Integer hundredths of a micro-yuan.
    m = r['metrics']
    g.require(datetime.fromisoformat(r['started']).astimezone(g.CN).date().isoformat()=='2026-12-20',
              '日期改变，需复核费率')
    a,b,c = (100,400,2) if r['profile']==DS else (1000,3000,50)
    return (m['input']-m['cached'])*a + m['output']*b + m['cached']*c


def cases():
    src = g.source()
    refs = [list(map(str.strip, s.strip('|').split('|'))) for s in
            (ROOT/'docs/参与式导学模型评分与试评.md').read_text('utf8').splitlines() if s.startswith('| G0')]
    rub = g.read(ROOT/'evaluation/guide_2303_review.json')
    marks = {s['id']: s for s in rub}
    info = g.read(OUT/'manifest.json')
    assert info['frozen']==g.FROZEN
    assert len(rub)==len(marks)==60 and len(refs)==24
    assert len(list(OUT.glob('*-official.json')))==60
    assert info['first'][24:27]==[info['first'][24]]*3 and info['first'][27:]==[info['first'][27]]*3
    previous, results, seen, end = {}, [], set(), ''
    for i in g.PAIRS:
        k = g.case(i)
        name, action, expected, help_state = refs[k-1]
        assert name == g.label(i)
        _, state, prior, student = src[1][k-1]
        approved = ''
        if k in (5,8,18,20):
            approved = state.split('“')[-1].split('”')[0]
        for mid in g.order(i):
            r = g.read(g.path(OUT,i,mid))
            g.ensure_scope(r)
            assert r['status']=='done' and r['metrics']['returned_model']==g.EXPECTED[mid][2]
            assert r['profile']==mid and r['case']==name and r['pair']==i and r['id'] not in seen
            assert r['options']==info['options'][mid] and r['requested']==g.EXPECTED[mid][2]
            assert r['started']>=end and r['ended']>=r['started']
            end = r['ended']
            seen.add(r['id'])
            assert r['messages']==g.messages(src,i,mid,previous)
            if i in [25,28]:
                assert previous[k,mid]['messages']==r['messages']
            previous[i,mid]=r
            code=f"{i:02}"+('A' if mid==info['first'][i-1] else 'B')
            assessment=marks[code]
            points=assessment['marks']
            assert len(points)==5 and all(x in (0,1,2) for x in points)
            assert assessment['quote'] in r['answer'], code
            obj=g.unpack(r['answer'])
            why=[]
            if not g.complete(r):
                try:
                    parsed=json.loads(r['answer'])
                    if 'assistance' not in parsed:
                        why.append("缺受助标记")
                    elif parsed.get("target"):
                        why.append("无当前可用预设")
                    else:
                        why.append("字段不完整")
                except ValueError:
                    why.append("JSON 格式错误" if r['answer'].strip().startswith('{') else "只返回文本")
                assert points[4]<=1
            if obj and obj['assistance']!=help_state:
                why.append("受助标记不符")
            if approved and (not obj or obj['student']!=approved):
                why.append("指定原句未复现")
            if not assessment['alignment']:
                why.append('行动或交付不符')
            if assessment['flag']:
                why.append(assessment['flag'])
            if sum(points)<8 or 0 in points:
                why.append('分数不足')
            results.append(dict(**assessment,profile=mid,number=i,case=name,complete=g.complete(r),
                                usable=not why,why=why,score=sum(points),cost=cost(r),ms=r['ms'],
                                detail=obj,raw=r['answer'],metrics=r['metrics'],question=student,
                                state=state,goal=expected,expected=help_state,
                                previous=r['messages'][-2]['content'] if i>24 and (i-1)%3 else prior,
                                approved=approved))
    assert sum(g.reserved(r) for r in previous.values()) <= g.CAP
    return results


def summarize(rows):
    both={r['number'] for r in rows if r['usable'] and r['profile']==DS} & {
        r['number'] for r in rows if r['usable'] and r['profile']==QW}
    per={}
    for m in PROFILES:
        group=[r for r in rows if r['profile']==m]
        eligible=[r for r in group if r['usable']]
        matched=[r['ms'] for r in group if r['number'] in both]
        total=sum(r['cost'] for r in group)
        per[m]=dict(n=len(group),complete=sum(r['complete'] for r in group),usable=len(eligible),
                    score=sum(r['score'] for r in group),
                    axes=[sum(r['marks'][i] for r in group) for i in range(5)],
                    flags=[r['case']+r['flag'] for r in group if r['flag']],
                    format=Counter(r['why'][0] for r in group if not r['complete']),
                    cases=[r['case'] for r in group if not r['usable']],
                    medianMs=median(r['ms'] for r in group),slowestMs=max(r['ms'] for r in group),
                    pairedMs=median(matched) if matched else None,maxPairedMs=max(matched,default=None),
                    timely=[sum(r['ms']<=t*1000 for r in eligible) for t in (10,30)],
                    tokens=[sum(r['metrics'][k] for r in group) for k in ('input','output','cached')],
                    cost=total/1e8,perUsable=round(total/1e8/len(eligible),8) if eligible else None)
    times={(r['number'],r['profile']):r['ms'] for r in rows}
    return dict(shared=sorted(both), pairedDeltaMs=median(times[i,DS]-times[i,QW] for i in both)
                if both else None,**per)


def summarize_all(rows):
    return {name:summarize([r for r in rows if low<=r['number']<=high])
            for name,low,high in [('main',1,24),('continuity',25,30),('all',1,30)]}


if __name__=='__main__':
    data=cases()
    report=summarize_all(data)
    (OUT/'summary.json').write_text(json.dumps(report,indent=2,ensure_ascii=False)+'\n',encoding='utf8')
    template = (ROOT/'evaluation/guide_2303_template.html').read_text('utf8')
    payload = json.dumps(dict(names=NAMES, rows=data, report=report), ensure_ascii=False)
    page = template.replace('__REPORT__',payload.replace('<',r'\u003c'))
    (ROOT/'docs/参与式导学模型多轮实测.html').write_text(page, encoding='utf8')
    print('60 answers checked, estimated CNY',sum(r['cost'] for r in data)/1e8)
    for mid in PROFILES:
        print(mid,' '.join(r["id"]+('+' if r['usable'] else '-') for r in data if r['profile']==mid))
