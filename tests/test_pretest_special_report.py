"""Read-only regression over public synthetic examples and archived answers."""
import json
from collections import Counter
from copy import deepcopy
import pytest
from backend.pretest_review_checks import teacher_checks
from evaluation.pretest_report_2205a import HTML, POLICY, build, decision, render
from evaluation.pretest_trial_2205a import ROOT, DS, QW, STAGES, EXPECTED, options


@pytest.fixture(scope="module")
def archive():
    return build()


def test_published_report(archive):
    assert HTML.read_text("utf8")==render(archive)
    assert json.loads(POLICY.read_text("utf8"))==archive["policy"]
    assert archive["policy"]["estimated_yuan"]==1.28677396
    assert archive["policy"]["estimated_yuan"]<=archive["policy"]["peak_yuan"]<=5
    assert archive["policy"]["requests"]==108
    assert [[s["total"] for s in phase["stats"]] for phase in archive["phases"]]==[
        [56,54],[44,67],[65,76],[70,72]]
    for p in archive["phases"]:
        for s in p["stats"]:
            g=s["review"]
            assert sum(g[k] for k in ("hit","miss","clean","false_block","uncertain_bad","uncertain_good"))==16
            assert g["needs"]+g["miss"]+g["clean"]==16
        for c in p["cases"]:
            assert all(not m["audit"]["student_visible"] for m in c["models"])


def test_real_ledger():
    counts=Counter()
    for record in ROOT.glob("*-??-*-official.json"):
        row=json.loads(record.read_text("utf8"))
        mid,stage=row["profile"],row["stage"]
        provider,endpoint,model=EXPECTED[mid]
        opts=options(dict(id=mid,provider=provider,endpoint=endpoint,model=model),stage)[1]
        assert row["model"]==model and row["options"]==opts
        m=row["metrics"]
        assert m["returned_model"]==model and 0<=m["cached"]<=m["input"]
        assert m["input"]+m["output"]==m["total"]
        assert m["finish"]==("stop" if row["status"]=="done" else "length")
        assert "reasoning_content" not in record.read_text("utf8")
        counts[(mid,stage)]+=1
    assert counts=={(mid,s):18 for s in STAGES for mid in EXPECTED}


def test_release(archive):
    p=archive["policy"]
    assert p["eligible_primary"] is p["eligible_backup"] is None
    assert p["review_order"]==[QW,DS] and p["fallback"]=="teacher_review"
    assert all(not p[k] for k in ("bound","auto_retry","auto_switch","student_visible"))
    assert not p["next_comparison_mode"]["thinking"]
    assert [s["ready"] for s in archive["phases"][-1]["stats"]]==[14,16]
    rows=deepcopy(archive["phases"][-1]["stats"])
    rows[0].update(ready=15,repeat=[True,True],risks={},passed=True)
    assert decision(rows)["eligible_primary"]==DS
    assert decision(rows)["eligible_backup"] is None
    rows[1].update(first5=5,repeat=[True,True],risks={},passed=True)
    assert decision(rows)["eligible_primary"]==QW and decision(rows)["eligible_backup"]==DS


def test_held_out_observations(archive):
    cases=archive["phases"][-1]["cases"]
    assert "不在候选范围" in str(cases[4]["models"][1]["extra"])
    assert cases[6]["models"][0]["classification"]=="miss"
    assert "90 = 9" in str(cases[6]["models"][0]["extra"])
    assert cases[0]["models"][1]["classification"]=="false_block"
    assert "反证" in str(cases[0]["models"][1]["extra"])
    assert "教师评语" in str(cases[17]["models"][0]["extra"])


def test_new_example_outside_trial():
    items={"甲":["在 1、7、14 中找出 42 的素因子","独立","选7，因为它能整除42且是素数。"]}
    notes=teacher_checks(items,"甲｜部分正确｜有误｜独立｜选7｜漏选素因子2")
    assert notes and "不在候选范围" in notes[0]
    assert not teacher_checks(items,"甲｜正确｜充分｜独立｜选7｜7是素数且能整除42")
