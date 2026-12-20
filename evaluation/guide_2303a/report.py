"""Make a self-contained, local comparison page using approved synthetic replies only."""
import json
from pathlib import Path
from statistics import median
from .score import score, RUNS, g
from .design import MODELS, BASE, qualified
from ..guide_2303_report import cases


def assemble():
    test=score('original')
    g.require(g.read(RUNS/'original'/'summary.json')==test,'score mismatch')
    g.require(not any(qualified(v) for v in test['summary'].values()), 'review holdout status')
    g.require(not (RUNS/'new').exists(),'unexpected holdout use')
    old={(t['profile'],t['number']):t for t in cases()}
    rows=[]
    for t in test['items']:
        k,n=t['candidate'],t['n']
        before=old[k,n]
        live=g.read(g.path(RUNS/'original',n,k))
        rows.append(dict(**t,name='DeepSeek' if k==g.DS else '千问',before=before['raw'],
            oldScore=before['score'],oldComment=before['comment'],oldOK=before['usable'],
            student=before['question'],state=before['state'],now=live['answer'],
            prior=live['messages'][-2]['content'] if n in [26,27,29,30] else before['previous']))
    return rows


def breakdown(rows):
    print('Rows, usable, median usable (ms), cost, 10/30s, common medians')
    for a,b in ((1,24),(25,30)):
        shared=set(range(a,b+1))
        for k in MODELS:
            section=[r for r in rows if r['candidate']==k and a<=r['n']<=b]
            good=[r['ms'] for r in section if r['usable']]
            print(k,len(section),len(good),median(good),sum(r['cost_e8'] for r in section)/1e8,
                sum(t<=10000 for t in good),sum(t<=30000 for t in good),max(r['ms'] for r in section))
            shared&={r['n'] for r in section if r['usable']}
        print(len(shared),[median(r['ms'] for r in rows if r['n'] in shared and r['candidate']==k) for k in MODELS])


if __name__=='__main__':
    rows=assemble()
    breakdown(rows)
    template=(BASE/'template.html').read_text('utf8')
    page=template.replace('__ROWS__',json.dumps(rows,ensure_ascii=False).replace('<',r'\u003c'))
    (g.ROOT/'docs/参与式导学模型专项复测.html').write_text(page,'utf8')
