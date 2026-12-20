"""Dry run only, no model connections or credential reads."""
import asyncio
import json

import pytest

from evaluation import guide_2303 as g


def profiles():
    return {k:dict(id=k,provider=p,endpoint=e,model=m) for k,(p,e,m) in g.EXPECTED.items()}


def test_inputs():
    src = g.source()
    g.preflight(src)
    for i in range(1,25):
        m = g.messages(src,i,g.DS,{})
        assert len(m) == (2 if i in g.ISOLATED else 2+(i-1)%3)
        for future in src[1][i:]:
            assert future[3] not in str(m)
    assert '你选的这个数' not in str(g.messages(src,21,g.DS,{}))
    assert '引理 L' not in str(g.messages(src,24,g.QW,{}))
    assert g.messages(src,25,g.DS,{})==g.messages(src,10,g.QW,{})
    assert g.messages(src,28,g.DS,{})==g.messages(src,13,g.QW,{})


def test_loop(tmp_path, monkeypatch):
    calls = []

    async def fake(client,cfg,msgs,opts):
        mid = cfg['id']
        other = g.DS if mid == g.QW else g.QW
        assert other not in str(msgs) and '仅教师' not in str(msgs)
        calls.append(mid)
        content = dict(student=mid, basis='仅教师', target='', action='追问', assistance='未知')
        return dict(status='done',metrics={'input':4096,'output':512,'returned_model':cfg['model']},
                    ms=1,answer=json.dumps(content,ensure_ascii=False))

    root, guard = tmp_path/'out', tmp_path/'guard'
    def run(ids,reviewed=False):
        asyncio.run(g.run(ids,profiles(),sender=fake,root=root,guard=guard,reviewed=reviewed))
    with monkeypatch.context() as mp:
        mp.setattr(g,'CAP',79_999)
        with pytest.raises(RuntimeError,match='预算'):
            run([1])
        assert calls == []
    run(range(1,26))
    with pytest.raises(RuntimeError,match='未核准'):
        run([26])
    assert len(calls)==50
    run(range(26,31),True)
    assert calls == [mid for i in g.PAIRS for mid in g.order(i)]
    all_rows=g.history(root,guard)
    assert sum(map(g.reserved,all_rows.values()))==2_058_240
    for mid in g.RESERVE:
        assert len(all_rows[27,mid]['messages'])==6
        assert all_rows[30,mid]['messages'][2]['content']==mid
    with pytest.raises(RuntimeError,match='重复'):
        run([1])
    assert len(calls)==60


@pytest.mark.parametrize('status,data',[
    ('http_429',{}),('http_401',{}),('transport',{}),
    ('done',{'input':4100,'output':40,'returned_model':'deepseek-flash'}),
    ('done',{'input':300,'output':513,'returned_model':'deepseek-flash'}),
    ('done',{'input':300,'output':100,'returned_model':'wrong'}),
    ('done',{'input':300,'output':100,'returned_model':'deepseek-flash','reasoning':2}),
])
def test_limits(status,data):
    with pytest.raises(RuntimeError):
        g.ensure_scope(dict(status=status,profile=g.DS,metrics=data))


def test_visible_utterance_is_separate_from_completeness():
    row=dict(status='done',answer='{"student":"你能说明理由吗？","basis":"保留"}')
    assert not g.complete(row)
    assert g.student_phrase(row)=='你能说明理由吗？'
    with pytest.raises(RuntimeError):
        g.student_phrase(dict(row,status='length'))
    with pytest.raises(RuntimeError):
        g.student_phrase(dict(row,answer='{"student":"一","student":"二"}'))


def test_unknown_and_crash(tmp_path):
    for mid in g.RESERVE:
        assert g.reserved(dict(profile=mid,metrics={})) == g.RESERVE[mid]
    g.write_new(g.path(tmp_path,1,g.DS),{})
    with pytest.raises(RuntimeError,match='未确认'):
        g.history(tmp_path/'missing',tmp_path)


def test_saved_trial_audit():
    from evaluation.guide_2303_report import cases, summarize_all
    data = cases()
    report = summarize_all(data)
    assert len(data) == 60
    assert len(report['main']['shared']) == 7
    assert len(report['continuity']['shared']) == 2
    assert sum(r['cost'] for r in data) == 18_290_340
    for mid in g.RESERVE:
        rows = [r for r in data if r['profile'] == mid]
        main, seq = rows[:24], rows[24:]
        assert len(main) == 24 and len(seq) == 6
        assert [r['number'] for r in rows] == list(g.PAIRS)
        assert all(r['metrics']['input'] <= 4096 and r['metrics']['output'] <= 512 for r in rows)
        assert all(r['complete'] and min(r['marks']) and not r['flag']
                   and r['score'] >= 8 for r in rows if r['usable'])
        assert not any(r['usable'] for r in rows if r['flag'])
        assert sum(r['score'] for r in main)==sum(report['main'][mid]['axes'])
        for n in (26,27,29,30):
            assert rows[n-1]['previous'] == g.student_phrase(g.read(g.path(g.OUT,n-1,mid)))
        assert all(r['metrics']['reasoning']==0 for r in rows if 'reasoning' in r['metrics'])
    assert report['main'][g.DS]['score']==189 and report['main'][g.QW]['score']==222
    assert [report['main'][m]['usable'] for m in g.RESERVE]==[9,17]
    assert [report['continuity'][m]['usable'] for m in g.RESERVE]==[2,5]
