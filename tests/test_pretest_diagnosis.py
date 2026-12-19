"""Implementation checks against the protocol examples, with simulated callbacks only."""
import json
from pathlib import Path

import pytest

from backend.pretest.contracts import Plan, Question, decode
from backend.pretest.diagnosis import diagnose, prepare

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs/pretest"
CASES = json.loads((DOCS / "draft-examples.json").read_text(encoding="utf8"))
BAD = json.loads((DOCS / "draft-counterexamples.json").read_text(encoding="utf8"))
PLAN = Plan.model_validate_json((ROOT / "backend/pretest/chapter_one.json").read_bytes())


def unpack(packet):
    questions, entries = [], {}
    for index, row in enumerate(packet["items"]):
        fields = {k: row[k] for k in ("shape", "question", "criteria", "options")}
        q = Question(item_id=f"q{index}", skill="demo", **fields)
        questions.append(q)
        entries[q.item_id] = dict(text=row["answer"], drawing=None, assistance=row["assistance"])
    return questions, entries, dict(full=packet.get("coverage") == "full", probe="probe" in packet["kind"])


def audit(packet, response):
    questions, entries, opts = unpack(packet)
    return diagnose(lambda *_: json.dumps(response), questions, entries, **opts)


@pytest.mark.parametrize("key", [k for k in CASES if k.endswith("_input")])
def test_reference_draft(key):
    response = CASES[key.replace("_input", "_draft")]
    report = audit(CASES[key], response)
    assert report["draft"] == response
    assert not report["blocked"] or key.startswith(("X_", "U_")), report["blocked"]
    assert (report["focus"] == "hold") == (response.get("focus") == "hold"), report
    assert report["status"] in ("review", "ready")


@pytest.mark.parametrize("case", BAD, ids=lambda c: c["id"])
def test_malformed_or_inconsistent(case):
    doc = json.loads(json.dumps(CASES[case["base"]]))
    obj = doc
    *parts, attr = case["path"].split(".")
    for k in parts:
        obj = obj[int(k) if k.isdigit() else k]
    attr = int(attr) if attr.isdigit() else attr
    if case["value"] is None:
        del obj[attr]
    else:
        obj[attr] = case["value"]
    if case["base"].endswith("_input"):
        # The service never accepts packets from a caller. It reconstructs them from the original.
        source = CASES[case["base"]]
        questions, entries, opts = unpack(source)
        built, _, _ = prepare(questions, entries, **opts)
        for k in parts:
            built = built[int(k) if k.isdigit() else k]
        assert built.get(attr) != obj.get(attr)
    else:
        report = audit(CASES[case["base"].replace("_draft", "_input")], doc)
        assert report["status"] != "ready"
        if case["id"].startswith("S"):
            assert report["status"] == "invalid"
        elif case["path"] != "focus":
            assert report["blocked"] or report["status"] == "invalid"


def test_raw_json_duplicates_and_wrappers():
    valid = json.dumps(CASES["D_probe_draft"])
    for reply in ('{"v":"pretest-draft/1",' + valid[1:], "结果" + valid, valid + valid,
                  valid[:-1], valid + "x" * 64000):
        with pytest.raises(ValueError):
            decode(reply, True)
