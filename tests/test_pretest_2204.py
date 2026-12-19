"""Offline quota and sampling tests. No DB connection and no remote adapter."""
import pytest
from evaluation import pretest_2204 as t


def setup(mid):
    p, _, name = t.EXPECTED[mid]
    return dict(id=mid, provider=p, model=name, temperature=0.2, max_tokens=1024, thinking=False)


def trial(path, sender):
    return t.execute({p: setup(p) for p in t.EXPECTED}, path / "saved", path / "claims", sender)


def good():
    return dict(status="done", metrics={"input": 4096, "output": 1024}, answer="mock")


def test_frozen_plan():
    cases = t.samples()
    assert cases[1] == cases[17] and cases[5] == cases[18]
    assert len(set(cases.values())) == 16
    assert sum(len(x[1].splitlines()) for x in list(cases.values())[:16]) == 58
    assert cases[12][1].endswith("｜缺答｜") and "｜受助｜" in cases[13][1]
    assert sum(t.RESERVE[p] for _, p in t.BATCH) == 1_980_000 < t.BUDGET
    assert sum(t.peak_cost(p, good()["metrics"]) for _, p in t.BATCH) == 1_585_152


def test_pairing_and_restart(tmp_path):
    seen = []
    def fake(m, pair):
        seen.append((m["id"], pair))
        return good()
    assert trial(tmp_path, fake)
    assert trial(tmp_path, fake)
    assert len(seen) == 36
    for i in range(0, 36, 2):
        assert seen[i][1] == seen[i+1][1]
        assert seen[i][0] != seen[i+1][0]
        assert seen[i][0] == (t.DS if i % 4 == 0 else t.QW)
    assert len(list((tmp_path / "saved").glob("*.json"))) == 36


def test_unknown_not_resent(tmp_path):
    seen = []
    def interrupted(cfg, pair):
        raise InterruptedError()
    with pytest.raises(InterruptedError):
        trial(tmp_path, interrupted)
    def fake(cfg, pair):
        seen.append(cfg["id"])
        return good()
    assert trial(tmp_path, fake)
    assert len(seen) == 35 and seen[0] == t.QW


@pytest.mark.parametrize("status", ["http_401", "http_402", "http_403", "http_429", "http_301"])
def test_stop(tmp_path, status):
    assert not trial(tmp_path, lambda *a: dict(status=status, metrics={}))
    assert len(list((tmp_path / "claims").glob("*.lock"))) == 1


def test_two_failures(tmp_path):
    assert not trial(tmp_path, lambda *a: dict(status="timeout", metrics={}))
    assert len(list((tmp_path / "claims").glob("*.lock"))) == 3


@pytest.mark.parametrize("mistake", [{"input": 4097}, {"output": 1025}, {"reasoning": 1},
                                     {"returned_model": "some-other-model"}])
def test_mismatched_usage_or_model(tmp_path, mistake):
    assert not trial(tmp_path, lambda *a: dict(status="done", metrics=mistake))
    assert len(list((tmp_path / "claims").glob("*.lock"))) == 1


def test_limited_budget(tmp_path, monkeypatch):
    monkeypatch.setattr(t, "BUDGET", 100_000)
    with pytest.raises(RuntimeError, match="预算"):
        trial(tmp_path, lambda *a: good())
    assert len(list((tmp_path / "claims").glob("*.lock"))) == 1
