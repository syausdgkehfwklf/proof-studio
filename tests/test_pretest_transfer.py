"""Secondary checks with changed numbers. These inputs are separate from the 42-case teaching set."""
import json

import pytest

from backend.pretest.contracts import Question
from backend.pretest.diagnosis import diagnose


@pytest.mark.parametrize("amount,size,answer,allowed", [
    (35, 6, "35÷6=5，能正好装完。", False),
    (35, 6, "35=6×5+5，余数是 5，所以不能正好装完。", True),
    (35, 6, "35=6×4+11，余数是 11，因此不能正好装完。", False),
    (28, 4, "28÷4=7，我能正好装完。", True),
    (28, 4, "28÷4=7，所以不能正好装完。", False),
    (28, 4, "能。4×7=20+8，正是棋子总数。", True),
    (28, 4, "能。4×7=20+9，正是棋子总数。", False),
    (28, 4, "能。4×7=30−2，正是棋子总数。", True),
    (28, 4, "能。4×7=30−3，正是棋子总数。", False),
    (18, 4, "不能。18÷4=4.5 不是整数。", True),
    (18, 4, "不能。18÷4=4.05 不是整数。", False),
    (53, 8, "不能。53−8=43，再分下去还会有剩余。", False),
    (53, 8, "不能。53−48=5，分六袋后还剩 5 枚。", True),
    (65, 7, "先装 9 袋，余下 2 枚，所以能恰好装完。", False),
    (65, 7, "65 除以 7 余 2，不能恰好装完。", True),
])
def test_new_groupings(amount, size, answer, allowed):
    q = Question(item_id="transfer", skill="divisibility", shape="single", required=False,
                 question=f"有 {amount} 枚棋子，每袋 {size} 枚，能正好装完吗？",
                 criteria="用完整分组或整数商说明。")
    # Same simulated claim in every case. Only the task and learner response change.
    response = dict(v="pretest-draft/1", kind="probe_draft", items=[
        dict(key="i1", quote=answer[:5], conclusion="correct", reason="sufficient",
             issues=[], basis="据整袋数量说明了结论。")])
    report = diagnose(lambda *_: json.dumps(response), [q], {
        q.item_id: dict(text=answer, drawing=None, assistance="independent")
    }, full=False, probe=True)
    assert report["status"] == ("ready" if allowed else "review"), report["blocked"]
    if not allowed:
        assert q.item_id in report["blocked"]
