"""Local checks of the isolated guide trial. No model or database requests."""
from collections import Counter
import json
import pytest
from evaluation.guide_2303a import design, protect, trial
from evaluation.guide_2303a.report import assemble
from evaluation.guide_2303a.score import score


def test_frozen_design_and_input():
    assert trial.fingerprints()==design.g.read(trial.FREEZE)
    src=trial.preflight('original')
    for i,(_,state,prev,question,action,help_state,criteria) in enumerate(design.data('original'),1):
        messages=design.g.messages(src,i,design.g.DS,{})
        assert messages[-1]['content'].endswith(question)
        assert criteria not in str(messages)
        assert protect.context(state).help==help_state


def test_offline():
    table=protect.offline()
    assert len(table['controls'])==24
    assert Counter(r['result'] for r in table['controls'])=={'转教师':12,'已审原句':1,'放行':11}
    assert Counter(r['result'] for r in table['replay'])=={'转教师':22,'已审原句':2,'放行':36}
    assert not any(r['result']!='放行' and r['usable'] for r in table['replay'])


def test_eligibility():
    good=dict(tested=30,points=204,complete=23,adopted=21,continuous=5,repeat=2,finished=6,
              critical=0,pending=0,leaks=0)
    assert design.qualified(good)
    for name,n in good.items():
        assert not design.qualified(dict(good,**{name:n-1 if n else 1}))
    with pytest.raises(RuntimeError,match='no eligible'):
        trial.candidates('new')
    assert not (trial.RUNS/'new').exists()


def test_archives_and_protection():
    report=score('original')
    results=report['summary']
    a,b=[results[m] for m in design.MODELS]
    assert [(s['points'],s['adopted'],s['continuous'],s['critical'],s['held'],s['weak'])
            for s in [a,b]]==[(215,19,3,0,3,3),(213,16,5,2,1,1)]
    assert a['total_cost_e8']+b['total_cost_e8']==20_466_672
    assert not a['eligible'] and not b['eligible']
    assert all(r['route']!='放行' for r in report['items'] if r['critical'])
    assert sum(r['usable'] and r['route']=='放行' for r in report['items'])==39


def test_page():
    page=(design.g.ROOT/'docs/参与式导学模型专项复测.html').read_text('utf8')
    records=json.loads(page.split('id="records">')[1].split('</script>')[0])
    assert len(records)==60 and records==assemble()
    assert all(s not in page for s in ['sk-','Bearer ','key_cipher','__ROWS__','<script src='])
