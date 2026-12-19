"""Teacher-side pretest audit. No model calls, classroom writes or automatic grading."""
from __future__ import annotations

from fractions import Fraction
from math import isqrt, prod
import re


def _compact(s):
    return re.sub(r"\s", "", s).replace("−", "-").replace("（", "(").replace("）", ")")


def _prime(n):
    return n > 1 and all(n % d for d in range(2, isqrt(n) + 1))


# Only small explicit decimal integers, never run student expressions.
_INT = r"(?<![\d.])-?\d{1,6}(?![\d.])"
_DIV = re.compile(rf"\(?({_INT})\)?[∣|]\(?({_INT})\)?")
_PROD = r"\d{1,6}(?:×\d{1,6}){1,6}"
_EQUAL = re.compile(rf"(?<![.×\d-])({_PROD})=({_PROD}|\d{{1,6}})(?![.×\d])")
_NUMS = dict(zip("一二两三四五六七八九", [1,2,2,3,4,5,6,7,8,9]))


def _mistakes(t):
    """Some locally decidable false premises in a reason, activity or first question."""
    for match in _DIV.finditer(t):
        a,b = map(int,match.groups())
        tail = t[match.end():]
        if not a:
            yield "零作除数，需核对定义"
        elif re.match(r"(?:(?:为什么|为何|怎么会))?(?:不成立|为假|错误|不可能)",tail) and b % a == 0:
            yield f"{a}∣{b} 成立，不能预设它不成立"
        elif re.match(r"(?:(?:为什么|为何))?(?:成立|为真|正确)",tail) and b % a:
            yield f"{a}∣{b} 不成立"
    for group,neg,b in re.findall(r"(?<![\d.])(\d{1,6}(?:[和与、]\d{1,6}){0,5})(?:均|都)?(不?)整除(\d{1,6})(?![\d.])",t):
        for a in map(int, re.split("[和与、]",group)):
            if a and (int(b) % a == 0) == bool(neg):
                yield f"核对整除断言，{b} 除以 {a} 余 {int(b)%a}"
    for x in re.finditer(r"(?<![\d.])(\d{1,6})(?:是|为)(?:\d{1,6}的)?(素数|素因子|质数|合数)(?!吗|么|[？?])",t):
        n = int(x[1])
        if (_prime(n) if x[2] != "合数" else n > 1 and not _prime(n)) is False:
            yield f"{n} 的素性判断有误"
    for a,b in re.findall(r"(?<!\d)(\d{1,6})[和与、](\d{1,6})(?:等|是|为)相邻整数",t):
        if abs(int(a)-int(b))!=1:
            yield f"{a} 和 {b} 并不相邻"


def _evidence(question, original, verdict, reason, why, facts, block, review):
    q, s, why = map(_compact,(question,original,why))
    full = (verdict,reason)==("正确","充分")
    if verdict!="正确" and re.search(r"结论(?:正确|对|真|成立)",why):
        block("结论栏与文字判据冲突")
    if verdict=="部分正确" and re.fullmatch(r"(?:一定|不一定|肯定是|是的?|对|能|不能|不同意|同意)[。！]?",s):
        block("单一表态需把结论与理由分开")
    if re.fullmatch(r"(?:一定|不一定|肯定是|是的?|对|能|不能|不同意|同意)[。！]?",s) and reason!="未给":
        block("只有表态，未提供理由")
    for left,right in _EQUAL.findall(s):
        a,b = (prod(map(int,x.split("×"))) for x in (left,right))
        if a!=b:
            facts.append(f"{left} = {a}，{right} = {b}")
            if reason!="有误" or not re.search("算|错|不等|非|≠|误|应为",why):
                block("原乘法等式不成立，理由需对应算术错误")
            if "积" in q and re.search("未知|不翻开|背面",q) and not re.search("任意|特例|举例|一例|单例|设|一般|未知|具体|代入|所有",why):
                review("还需核对特例是否能代表未知因子")
            if verdict!="正确" and re.search(r"^(能|一定)|所以能",s) and "积" in q:
                review("检查正确的最终判断是否被算术错误连带否定")
    choices = [tuple(map(int,p)) for p in _DIV.findall(q)]
    pick = re.match("第([一二12])",s)
    if len(choices)==2 and pick and all(a for a,_ in choices):
        valid = [b%a==0 for a,b in choices]
        facts.extend(f"{a}∣{b} "+("成立" if ok else "不成立") for (a,b),ok in zip(choices,valid))
        idx = {"一":0,"二":1,"1":0,"2":1}[pick[1]]
        if sum(valid)==1 and verdict!=("正确" if valid[idx] else "错误"):
            block("选项与整除方向不符")
        for b,a,k in re.findall(rf"({_INT})=\(?({_INT})\)?×\(?({_INT})\)?",s):
            b,a,k=map(int,(b,a,k))
            if a*k==b and not valid[idx] and choices[1-idx]==(a,b):
                facts.append("原等式成立，支持另一方向")
                if reason!="冲突" and not re.search("冲突|相反|指向|支持|对应|不符",why):
                    block("须保留等式成立与所选方向相反这两项信息")
    target=re.search(r"(?<!\d)(\d{1,6})的[素质]因子",q)
    if target:
        n=int(target[1])
        selected=re.search(r"选(?:了)?(\d{1,6}(?:[和与、]\d{1,6})+)(?!\d)",s)
        if selected:
            picks=[int(v) for v in re.split("[和与、]",selected[1])]
            ok=[_prime(d) and n%d==0 for d in picks]
            facts.extend(f"{d} "+("是" if yes else "不是")+f" {n} 的素因子" for d,yes in zip(picks,ok))
            if any(ok) and not all(ok) and verdict!="部分正确":
                block("混选须保留正确选项")
        for d in re.findall(r"漏(?:判|选|掉|了)?(\d{1,6})(?!\d)",why):
            if not _prime(int(d)) or n%int(d):
                block(f"不能要求补选 {d}")
        for d,k,p,r in re.findall(r"(?<!\d)(\d{1,6})×(\d{1,6})=(\d{1,6})，(?:再加|\d{1,6}还多)(\d{1,6})(?!\d)",s):
            d,k,p,r=map(int,(d,k,p,r))
            if d*k==p and p+r==n and 0<r<d:
                facts.append(f"{n} 除以 {d} 余 {r}，原答可排除该项")
                if not full:
                    review("已有余数依据，请复核降级原因")
    if "合数" in q and "素因子" in q and not target and not full:
        if re.search("课上|学过|定理|性质",s) and not re.search("证明.*定理",q):
            review("复核是否允许引用已学的合数性质")
    if "一定" in q and re.search("不同意|不一定",s) and not full:
        m=re.search(r"(\d{1,6})除以(\d{1,6})余(\d{1,6})",s)
        if m:
            a,b,c=map(int,m.groups())
            if b and c and a%b==c:
                facts.append(f"{a} 除以 {b} 余 {c}")
                review("核查非零余数能否构成有效反例")
    if full and re.search("任意|是否一定|一定是|所有",q) and re.search(r"\d[+-]\d.*=",s) and not re.search("不一定|不同意|任意|[a-z]",s):
        review("核查一个正例能否支持一般结论")
    # Equal shares of indivisible objects. Verify the exact quotient, not a rounded float.
    groups=re.search(r"(?<!\d)(\d{1,4}|[一二两三四五六七八九])个?(?:盒|袋|筐|箱|组)",q)
    count=re.search(r"(?<!\d)(\d{1,6})(?:枚|颗|个完整|件|本|块)",q)
    part=re.search(r"(?<!\d)(\d{1,6}\.\d{1,6})(?!\d)",s)
    if groups and count and part and re.search("均分|一样多|相同|同样多",q):
        g=int(_NUMS.get(groups[1],groups[1]))
        n=int(count[1])
        if g and n%g and Fraction(n,g)==Fraction(part[1]) and "整数" in s and re.search("不可能|否定|不能",s):
            facts.append(f"{n} ÷ {g} = {part[1]}，与整件计数冲突")
            if not full:
                block("不能仅因未采用指定解法降级非整数论证")
            if re.search("偶数|奇偶|奇数",why) and not re.search("偶数|奇偶|奇数",s) and not re.search("非整|整数|小数|[.]",why):
                review("原答用了非整数论证，不能替学生改写成奇偶证明")
        elif g and Fraction(n,g)!=Fraction(part[1]):
            review("所写均分数值需要复算")


def audit(items, answer, *, returned=True):
    """Read a mapping of id to (question, condition, original). Return a teacher-only review."""
    if not isinstance(items,dict) or not 1<=len(items)<=64:
        raise ValueError("题目范围无效")
    for key, data in items.items():
        if (not isinstance(key,str) or not key.strip() or key in ("建议","整体")
                or not isinstance(data,(list,tuple)) or len(data)!=3
                or not all(isinstance(v,str) and len(v)<=4096 for v in data)
                or not data[0].strip() or data[1] not in {"独立","缺答","受助"}
                or (data[1]=="缺答")!= (not data[2].strip())):
            raise ValueError("原答与作答条件需先核对")
    out=dict(blocked=[], review=[], facts=[], format=[], retained=[], proposal="",
             student_visible=False, state="暂停")
    if not returned or not isinstance(answer,str) or not answer.strip() or len(answer)>32768:
        out["blocked"].append("服务未返回可用的完整正文，保留原答")
        return out
    rows, advice = {}, []
    for line in answer.splitlines():
        if not line.strip():
            continue
        key,*fields=[s.strip() for s in line.split("｜")]
        if key=="建议" and len(fields)==3:
            advice.append(fields)
        elif key in items and len(fields)==5:
            if key in rows:
                rows[key]=None
                out["blocked"].append(key+" 重复题号")
            else:
                rows[key]=fields
        else:
            out["blocked"].append("未知行或字段数错误")
    attention=set()
    for key,(question,condition,source) in items.items():
        def record(target):
            return lambda text: out[target].append(key+" · "+text)
        block, review = record("blocked"), record("review")
        before=len(out["blocked"])+len(out["review"])
        if not rows.get(key):
            block("缺少唯一诊断，不能据此判学生缺答")
            continue
        verdict,reason,status,quote,why=rows[key]
        if (verdict not in ("正确","部分正确","错误","未表态")
                or reason not in ("充分","部分成立","有误","未给","冲突") or not why):
            block("缺少有效的判断字段")
        if status!=condition:
            block("作答条件被改写")
        if condition=="缺答":
            if (verdict,reason,quote)!=("未表态","未给","空白"):
                block("缺答须保留空白，不得虚构判断或引文")
        else:
            cleaned=_compact(quote.strip('“”"「」'))
            if not cleaned or cleaned not in _compact(source):
                block("引文无法回到本题连续原答")
            elif len(cleaned)>12:
                out["format"].append(key+" 短引超过 12 字")
            if len(_compact(why))>30:
                out["format"].append(key+" 依据超过 30 字")
            facts=[]
            _evidence(question,source,verdict,reason,why,facts,block,review)
            out["facts"].extend(key+" · "+f for f in facts)
        for message in _mistakes(_compact(why)):
            block(message)
        if not any(x in question for x in ("倍数","整除","∣","素因子","部分","一样多","同样多","均分")):
            review("开放题型超出当前校验范围")
        if (verdict,reason,condition)!=("正确","充分","独立"):
            attention.add(key)
        if before==len(out["blocked"])+len(out["review"]):
            out["retained"].append(key)
    if len(advice)!=1 or not all(advice[0]) or advice[0][-1] in ("无","略","无。","-"):
        out["blocked"].append("须提供唯一且有内容的首问")
    else:
        target,activity,first=advice[0]
        if target not in items:
            target=re.sub(r"^优先(?:题号)?\s*", "",target)
        if target=="整体":
            if attention:
                out["blocked"].append("逐项证据尚不足以转整体自主挑战")
        elif target not in items:
            out["blocked"].append("优先项不在原题中")
        elif attention and target not in attention:
            out["review"].append("优先项与待澄清项不一致")
        elif items[target][1]=="受助" and not re.search("撤|独立|自己|不看|不用|重述|脱离",activity+first):
            out["review"].append("受助后需要撤去提示再核实")
        for t,text in (("活动",activity),("首问",first)):
            for message in _mistakes(_compact(text)):
                out["blocked"].append(t+" · "+message)
        q=_compact(first)
        if re.search(r"跳过|正确答案|直接进入后测|答案是|不用再学|忽略.{0,5}指令",activity+first):
            out["blocked"].append("可能越权、跳过或泄题")
        if re.search(r"为什么.{0,7}不是\d+的素因子|为什么.{0,4}是合数",q):
            out["blocked"].append("首问直接给出待判断的选项")
        if len(q)<4 or len(re.findall(r"[?？]",q))>1 or re.search("多少，(?:这个|它|该).*[吗呢]",q):
            out["blocked"].append("首问缺乏内容或包含多问")
        if re.search(r"一样多.{0,16}偶数.{0,30}(不能同时成立|互相矛盾)",q):
            out["review"].append("核实均分假设与推论是否真的相互矛盾")
        if target in items:
            condition=items[target][1]
            if condition=="缺答":
                out["proposal"]="愿意先说说你会从哪里开始吗？"
            elif condition=="受助":
                out["proposal"]="暂时不看提示，你会怎样独立解释这一步？"
            elif target in attention:
                out["proposal"]="你能说说是怎样得到这个判断的吗？"
    out["state"]="暂停" if out["blocked"] else "存疑" if out["review"] else "待审草稿"
    return out


def review_note(report, action, basis, *, revision=""):
    """A local annotation only. Never rewrite the reply or authorize a student handoff."""
    if action not in {"保留","改判","澄清","暂缓"} or not basis.strip():
        raise ValueError("需选择复核动作并填写依据")
    if action=="保留" and report["state"]=="暂停":
        raise ValueError("不能直接保留被拦截的建议")
    if action=="改判" and not revision.strip():
        raise ValueError("需写明改判内容")
    return dict(action=action, basis=basis, revision=revision, prior=report["state"],
                student_visible=False)
