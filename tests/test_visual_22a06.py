"""2.2A.06. Export only the simulated, approved first questions for the offline UI test."""
from contextlib import contextmanager
import json
from pathlib import Path

import pytest

from backend import collaboration, db, models
from backend.pretest.contracts import Rejected
from backend.pretest.registry import AGENT, GUIDE
from evaluation.pretest_2211 import Simulation, provision_lab
from pretest_database import private_pg as private_pg

ROOT = Path(__file__).resolve().parents[1]
# Independent expectations. The browser selects a page from the delivered pair, never the score.
CASES = [
    ("A03", "4", "difference", "grouping", "first-difference"),
    ("A02", "2", "list-coverage", "condition-cards", "first-list"),
    ("A04", "5", "factor-product", "factor-tree", "first-product"),
    ("A18", None, None, "challenge", "first-challenge"),
    ("A08", None, None, "explain", "first-general"),
]


def test_approved_first_questions(private_pg, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("离线验证不允许访问工作库、模型、密钥或知识库")

    @contextmanager
    def lab():
        with private_pg() as con:
            con.execute("SET LOCAL search_path TO pretest_lab, public")
            yield con

    monkeypatch.setattr(db, "connect", lab)
    for obj, names in [(db, ("init", "start", "secret")),
                       (models, ("remote_chat", "local_chat", "invoke")),
                       (collaboration.library, ("search",))]:
        for name in names:
            monkeypatch.setattr(obj, name, forbidden)
    assert provision_lab(private_pg) == [AGENT, GUIDE]
    activities = json.loads((ROOT / "backend/pretest/chapter_one.json").read_text("utf8"))["activities"]
    records = []
    for sample, item, skill, activity, question in CASES:
        case = Simulation(lab, sample)
        service, hub = case.service, case.hub
        assert len(service.my_answers(case.student, case.task)) == 8
        assert service.student(case.student)["view"] is None
        with pytest.raises(Rejected):
            hub.guide(case.guide)
        result = case.approve()
        assert service.student(case.student)["view"] is None
        with pytest.raises(Rejected):
            hub.guide(case.guide)
        receipt = hub.deliver(case.guide, result["ref"])
        assert receipt["status"] == "applied"
        message = hub.guide(case.guide)["message"]
        assert message["kind"] == "handoff" and message["stage"] == "pretest"
        assert (message["activity_id"], message["question_ref"]) == (activity, question)
        if skill:
            assert message["focus"] == [skill]
            assert message["findings"][0]["item_id"] == item
            assert message["findings"][0]["skill"] == skill
        score = service.teacher_record(case.teacher)["state"]["score"]
        assert score == 76 and len(case.script.calls) == 1
        view = service.student(case.student)["view"]
        assert view["stage"] == "guide" and view["display"] == "first_question"
        assert set(view) == {"v", "kind", "stage", "display", "text"}
        assert [a["text"] for a in activities.values() if a["activity_id"] == activity
                and a["question_ref"] == question] == [view["text"]]
        records.append(dict(sample=sample, score=score, stage=view["stage"], text=view["text"],
                            activity_id=message["activity_id"], question_ref=message["question_ref"]))
    assert not db.all_rows("SELECT * FROM model_calls")
    folder = ROOT / ".runtime/visual-22a06"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "dispatch.json").write_text(json.dumps(records, indent=2, ensure_ascii=False), "utf8")
