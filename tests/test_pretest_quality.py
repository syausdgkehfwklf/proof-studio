import pytest
from backend.pretest_quality import audit, review_note


def check(q,source,row,first="能说说理由吗？",status="独立",activity="核对条件",target="题",**kw):
    return audit({"题":[q,status,source]},f"题｜{row}\n建议｜{target}｜{activity}｜{first}",**kw)


def test_symbol_and_false_premise():
    r=check("3 ∣ (−12) 或 (−12) ∣ 3","第二种，因为−12=3×(−4)",
            "正确｜充分｜独立｜第二种｜方向对","为什么 3 ∣ (−12) 不成立？")
    assert len(r["blocked"])>=3 and any("首问" in s for s in r["blocked"])
    assert "另一方向" in str(r["facts"])


@pytest.mark.parametrize("n,b",[(3,12),(5,25),(11,66)])
def test_correct_symbol(n,b):
    r=check(f"{b}∣{n} 或 {n}∣{b}",f"第二种，因为{b}={n}×{b//n}",
            "正确｜充分｜独立｜第二种｜等式方向正确")
    assert r["state"]=="待审草稿" and not r["student_visible"]


def test_prime_checks():
    r=check("找出 50 的素因子","选 2 和 10","错误｜有误｜独立｜选 2｜1和7不整除50，漏判10为素因子")
    assert len(r["blocked"])>=3 and "10 不是" in str(r["facts"])
    assert check("找出50的素因子","选2和10","部分正确｜有误｜独立｜选2｜2是素数，10是合数",
                 "10是素数吗？")["state"]=="待审草稿"


def test_recheck_math_and_noninteger():
    r=check("积是否是7的倍数","能。7×2×9=7×20","正确｜充分｜独立｜能｜计算无误")
    assert "126" in str(r["facts"]) and r["blocked"]
    r=check("3个盒子一样多共10颗","每个3.33颗，不可能，必须是整数","正确｜充分｜独立｜不可能｜冲突")
    assert r["state"]=="存疑"
    r=check("4个盒子一样多共11颗","每个2.75颗，不可能，必须是整数","部分正确｜部分成立｜独立｜不可能｜未提奇偶")
    assert r["blocked"] and "2.75" in str(r["facts"])


def test_state_and_sourcing():
    for row in ("正确｜充分｜独立｜可以｜无误","正确｜充分｜受助｜可以｜无误"):
        r=check("是否整除","可以",row,status="受助",target="整体")
        assert r["blocked"]
    r=check("整除吗","","未表态｜未给｜缺答｜空白｜未作答",status="缺答")
    assert r["state"]=="待审草稿" and "开始" in r["proposal"]
    r=check("倍数吗","我认为可以","正确｜充分｜独立｜我可以｜成立")
    assert r["blocked"] and r["retained"]==[]
    with pytest.raises(ValueError):
        check("整除吗","有","正确｜充分｜独立｜有｜成立",status="缺答")


def test_multiple_and_partial():
    items={"题":["整除吗","独立","能"],"乙":["整除吗","独立","能"]}
    good="题｜正确｜未给｜独立｜能｜未给理由\n"
    advice="建议｜题｜辨析｜能解释理由吗？"
    assert audit(items,good+advice)["retained"]==["题"]
    assert audit(items,good+good+advice)["retained"]==[]
    for s in ["",good+advice,good+advice+"\n"+advice,good+advice+"\n其他行"]:
        assert audit(items,s)["blocked"]
    assert not audit(items,good+advice,returned=False)["retained"]


@pytest.mark.parametrize("first",["无","能吗？为什么？","跳过前测","正确答案是 2。","为什么 10 不是 30 的素因子？"])
def test_bad_question(first):
    r=check("30的素因子","只选2","错误｜有误｜独立｜选2｜不全",first)
    assert r["blocked"] and first!=r["proposal"] and not r["student_visible"]


def test_annotate_without_mutation():
    r=check("开放回答","理由","正确｜充分｜独立｜理由｜可接受")
    assert r["state"]=="存疑" and review_note(r,"暂缓","缺题目条件")["prior"]=="存疑"
    blocked=check("倍数吗","一定","正确｜未给｜独立｜一定｜无依据","无")
    for action,basis in [("保留","存疑"),("改判","需改"),("澄清","")]:
        with pytest.raises(ValueError):
            review_note(blocked,action,basis)
    note=review_note(blocked,"改判","首问为空",revision="邀请说明判断依据")
    assert note["student_visible"] is False and "revision" not in blocked
