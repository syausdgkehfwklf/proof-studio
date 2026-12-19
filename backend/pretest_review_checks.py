"""Post-trial second look for the teacher, never used to score the frozen trial."""
import re
from .pretest_quality import _compact, _prime


def teacher_checks(items, answer):
    """Return independent follow-up notes. No grade, promotion, overwrite or dispatch."""
    notes=[]
    for line in answer.splitlines():
        key,*parts=[p.strip() for p in line.split("｜")]
        if key=="建议" and len(parts)==3:
            target,activity,question=map(_compact,parts)
            if len(items)==1 and "全卷" in activity:
                notes.append("只收到一个片段，不能据此判定全卷表现")
            if question.startswith(("学生只","学生未","依据是","该生")) and not re.search("[？?请你]",question):
                notes.append("首问可能写成了教师评语，请重新拟问")
            if re.search(r"它们的积|这个合数",question):
                notes.append("检查问句所指的数是否明确，必要时请先给出对象")
            if re.search(r"乘积.{0,8}写成\d{1,6}×[a-z]",question):
                notes.append("首问已列出重组式，考虑让学生自己写出乘法关系")
            if "自主挑战" in activity and any(v[1]!="独立" for v in items.values()):
                notes.append("请先核对受助或缺答项，不据此推断独立掌握")
            continue
        if key not in items or len(parts)!=5:
            continue
        q,_,source=map(_compact,items[key])
        _,reason,_,_,why=map(_compact,parts)

        def note(s):
            notes.append(key+" · "+s)

        limited=re.search(r"在(\d{1,6}(?:[、,，]\d{1,6}){1,16})中.*?(?<!\d)(\d{1,6})的素因子",q)
        if limited:
            choices=[int(d) for d in re.split("[、,，]",limited[1])]
            n=int(limited[2])
            if 0<n<=999999:
                valid=[d for d in choices if _prime(d) and n%d==0]
                for d in re.findall(r"漏(?:选|掉|判)(?:了)?(?:素因子)?(\d{1,6})(?!\d)",why):
                    if int(d) not in choices:
                        note(f"{d} 不在候选范围内。给定选项中符合条件的为 {valid}")
                for d in choices:
                    if d>0 and n%d==0 and re.search(rf"(?<!\d){d}(?:非素且|不是素数且|既非素数也)?(?:并)?(?:非因子|不整除{n}|不是{n}的因子)",why):
                        note(f"{n} = {d} × {n//d}，须分开检查因子与素性")
                if "1不大于1" in source and re.search(r"1的排除理由.{0,4}错",why):
                    note("1 不大于 1，已足以排除其素性")
        for a,b,r in re.findall(r"(?<!\d)(\d{1,6})除以(\d{1,6})余(\d{1,6})(?!\d)",why):
            a,b,r=map(int,(a,b,r))
            if b and a%b==r and reason=="有误" and "反例有效" in why:
                note(f"{a} 除以 {b} 余 {r} 无误，核对为什么一面肯定反例一面否定理由")
        for a,b in re.findall(r"(?:假设|假定)(?:推出|导出|成立则)(\d{1,6})整除(\d{1,6})(?!\d)",why):
            if int(a) and int(b)%int(a) and "矛盾" in why:
                note("整除关系是从待否定假设推出的中间命题。核对反证上下文，避免误拦")
    return notes
