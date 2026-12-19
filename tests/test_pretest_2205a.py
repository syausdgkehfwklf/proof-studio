"""No external requests, real keys, or database connections."""
from collections import Counter
import pytest

from evaluation import pretest_trial_2205a as t


def setup():
    return {m: dict(id=m, provider=v[0], endpoint=v[1], model=v[2]) for m,v in t.EXPECTED.items()}


def mock(cfg, pair):
    return dict(status="done", answer="test", metrics={"input": 800, "output": 200, "finish": "stop"})


def test_pairs(tmp_path):
    seen = []
    def record(cfg, pair):
        seen.append((cfg["id"], pair))
        return mock(cfg, pair)
    for _ in range(2):
        t.run("thinking", setup(), record, tmp_path/"out", tmp_path/"locks")
    assert Counter(x[0] for x in seen) == {t.DS: 18, t.QW: 18}
    assert len(Counter(x[1] for x in seen)) == 16
    for i in range(0,36,2):
        assert seen[i][1] == seen[i+1][1] and seen[i][0] != seen[i+1][0]


def test_cap(tmp_path):
    with pytest.raises(RuntimeError,match="Batch cap"):
        t.run("thinking", setup(), mock, tmp_path/"out", tmp_path/"locks", 10)
    assert not list((tmp_path/"locks").iterdir())


def test_abort(tmp_path):
    def limited(cfg, pair):
        return dict(status="http_429", answer="",metrics={})
    with pytest.raises(RuntimeError, match="http_429"):
        t.run("thinking", setup(), limited, tmp_path/"out", tmp_path/"locks")
    assert len(list((tmp_path/"out").iterdir())) == 2


def test_limit():
    assert t.reserve("thinking",t.DS)==40960
    assert t.reserve("thinking",t.QW)==163840
    for mid, cfg in setup().items():
        assert t.options(cfg,"thinking")[0]["thinking"]
        assert not t.options(cfg,"revised")[0]["thinking"]
        assert t.bill({"stage":"thinking","profile":mid,"metrics":{}})==t.reserve("thinking",mid)


def test_controlled_inputs():
    x,y,z = (t.messages(s) for s in t.STAGES)
    assert all(x[k][1] == y[k][1] and x[k][0] != y[k][0] for k in x)
    assert all(y[k][0] == z[k][0] for k in x)
    assert not set(v[1] for v in y.values()) & set(v[1] for v in z.values())
    assert z[14][1].endswith("缺答｜") and "｜受助｜" in z[8][1]
    assert sum(len(z[n][1].splitlines()) for n in range(1,17))==58


def test_accumulated_limit(tmp_path):
    root,locks=tmp_path/"data", tmp_path/"lock"
    spent=t.run("thinking",setup(),mock,root,locks)
    with pytest.raises(RuntimeError,match="Batch cap"):
        t.run("revised",setup(),mock,root,locks,spent+10)
    assert not list(root.glob("revised-*.json"))
    t.run("revised",setup(),mock,root,locks)
    t.run("unseen",setup(),mock,root,locks)
    assert len(list(root.glob("*.json")))==108
