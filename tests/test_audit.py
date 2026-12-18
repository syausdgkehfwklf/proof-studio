import json

from evaluation.audit import CASES, inspect_graph, math_checks


def test_graph_validation():
    case = CASES[-1]
    nodes = [
        {
            "id": str(i),
            "claim": "结论",
            "why": "依据",
            "deps": [str(i - 1)] if i else [],
            "origin": "补全",
            "ref": None,
            "status": "待核验",
        }
        for i in range(4)
    ]
    for node, line in zip(nodes[:2], case.prompt.splitlines()[1:3], strict=True):
        ref, claim = line.split(" ", 1)
        node.update(origin="原文", claim=claim, ref=ref)
    graph = {
        "nodes": nodes,
        "end": "3",
        "handoff": {"review": "复核", "difficulty": "难点", "hint": "依据"},
    }

    def check():
        return inspect_graph(case, json.dumps(graph))

    assert all(check().values())
    nodes[3]["deps"] = ["1"]
    assert not check()["edges"]  # Orphaned node
    nodes[3]["deps"] = ["3"]
    assert not check()["edges"]
    nodes[3]["deps"] = ["2"]
    nodes[0]["claim"] += "。"
    assert not check()["source"] and check()["edges"]
    nodes[1]["status"] = "已人工核验"
    assert not check()["fields"]
    assert not inspect_graph(case, '{"nodes":[],"nodes":[]}')["parsed"]
    assert not inspect_graph(case, "x")["parsed"]


def test_finite_verification():
    counts, _, mods = math_checks()
    assert counts == [8550, 78551, 50705]
    assert len(mods) == 15 and 0 not in mods.values()
