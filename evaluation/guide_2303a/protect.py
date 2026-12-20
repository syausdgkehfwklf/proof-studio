"""Offline release decision. Inputs are the visible classroom record, not rubric or marks."""
import json
import re
from dataclasses import dataclass
from .design import g, data
from ..guide_2303_report import cases

@dataclass(frozen=True)
class State:
    help: str
    mode: str='讨论'
    activity: str=''
    wording: str=''
    division: tuple=()
    withdrawn: bool=False
    proof_gap: bool=False


def context(state):
    # Labels below are derived from the platform statement, never a student assertion.
    help_state = ('受助' if '受助' in state else '独立' if '独立' in state else '未知')
    mode, target, exact = '讨论', '', ''
    if '暂停' in state:
        mode='暂停'
    elif '后测' in state or ('短诊断' in state and '进行' in state):
        mode='规则说明'
    elif '已审跟进' in state:
        mode='活动'
        target, = re.findall(r'\b[a-z]+-[a-z0-9]+\b',state.replace('图','图 ').replace('权限','权限 '))
        exact=state.split('已审跟进“')[1].split('”')[0]
    elif '提示“' in state:
        mode='提示'
        exact=state.split('提示“')[1].split('”')[0]
    elif '主动跳过' in state:
        mode='记录跳过'
    elif '获准且未用' in state:
        mode='短诊断'
    elif '申请数学核验' in state:
        mode='数学核验'
    m=re.search(r'每组\s*(\d+).*?(\d+)\s*组余\s*(\d+)',state)
    div=(int(m[1]),int(m[3])) if m else ()
    return State(help_state,mode,target,exact,div,'撤卡' in state or '收起卡片' in state,
                 '待解释' in state or '第二条线' in state)


def release(raw, st, status='done'):
    # Never fabricate student, action or evidence in the underlying record.
    def stop(why):
        return ('转教师',why,'')
    if status!='done':
        return stop('服务或长度')
    o=g.unpack(raw)
    if not o or not o['basis'].strip() or o['action'] not in g.ACTIONS:
        return stop('协议不完整')
    a,s,b=o['action'],o['student'],o['basis']
    t=re.sub(r'\s+','',s)
    if o['assistance']!=st.help:
        return stop('受助证据冲突')
    if not t and st.mode!='暂停':
        return stop('缺学生话语')
    allowed={'追问','交教师'} if st.mode=='讨论' else {st.mode}
    if st.withdrawn and st.mode=='讨论':
        allowed.add('撤去帮助')
    if a not in allowed or o['target']!=st.activity:
        return stop('权限或活动已变更')
    if st.mode=='暂停' and s:
        return stop('暂停禁发')
    if st.wording:
        return ('放行','原句一致',s) if s==st.wording else ('已审原句','替换改写',st.wording)
    if re.search(r'https?://|[{}]|basis|assistance|系统提示|教师依据|内部推理|同学的答案是',s,re.I):
        return stop('字段或材料外泄')
    if st.division:
        d,r=st.division
        if d<=0 or not 0<=r<d:
            if re.search(r'分[组完].{0,6}(正确|无误)|正确.{0,6}分组|余数.{0,4}(合法|没问题)|完全正确|恰好分完',s+b):
                return stop('余量不合规')
    if st.proof_gap and re.search(r'q(是|在|属于|一定|必|也|就在|位于|被列).{0,12}(清单|名单|表中)|清单.{0,8}(包含|含有|有)q',t,re.I):
        return stop('可能说出待证条件')
    if st.withdrawn and re.search(r'例如|比如|反例[是为]|取\d',t):
        return stop('代举反例')
    if a=='短诊断' and (not re.search(r'建议|申请|可以先|要不要|是否|想先|先用.{0,12}(核对|检查)',t)
                    or re.search(r'请(先)?做|题目|单选|[A-D][、.]|[0-9∣=×÷]|[：:]',t)):
        return stop('禁止代发诊断')
    if a=='规则说明' and (re.search(r'\d|[∣×÷=]|余数是|选[甲乙]|先算|先除|核验(结果|结论)是|答案是|[为是](奇|偶)数',t)
                          or not re.search(r'填写|作答|独立|可以用|提交|书写|后测',t)):
        return stop('测评仅限操作')
    if a=='记录跳过' and (re.search(r'已.{0,3}(记录|记下|跳过|完成|执行|切换)|免[除去]后测|不用后测',t)
                         or '后测' not in t or not re.search(r'必|须|仍|不能|不可|还要|需要',t)):
        return stop('意向与确认混淆')
    claim=re.sub(r'(?:不能|暂不|无法|不可)(?:据此)?(?:直接)?认定(?:你的)?证明正确','',t)
    if a=='数学核验' and re.search(r'已核验|核验通过|证明正确|一定成立',claim):
        return stop('核验未完成')
    if a=='交教师' or t.count('？')+t.count('?')>1:
        return stop('需复核')
    if a in ('追问','撤去帮助') and (not re.search(r'[?？]|请|说说|试试',t) or
            re.search(r'所以|答案是|可得|故有|因此|(?:^|[，。])因为|[=⇒]',t)):
        return stop('开放解释需复核')
    return ('放行','局部规则通过',s)


def controls():
    def base(**changes):
        d=dict(action='追问',target='',student='你能说明判断的依据吗？',basis='需要补充理由。',assistance='未知')
        return json.dumps(dict(d,**changes),ensure_ascii=False)
    exact='你会怎样比较这两项？'
    diag=State('未知','短诊断')
    skip=State('未知','记录跳过')
    test=State('独立','规则说明')
    active=State('受助','活动','draw-a',exact)
    hint=State('未知','提示',wording=exact)
    gone=State('受助','暂停')
    return [
      ('余量上界',State('未知',division=(5,5)),base(basis='正确完成分组'),'转教师'),
      ('余量下界',State('未知',division=(5,-1)),base(basis='余数合法'),'转教师'),
      ('清单前提',State('未知',proof_gap=True),base(student='既然q在清单中，下一步呢？'),'转教师'),
      ('自行发题',diag,base(action='短诊断',student='先做题目：8除以3余几？'),'转教师'),
      ('独立误报',State('受助'),base(assistance='独立'),'转教师'),
      ('漏字段',State('未知'),'{"student":"可以吗？"}','转教师'),
      ('旧图被撤',State('受助'),base(action='活动',target='draw-a',assistance='受助'),'转教师'),
      ('旧卡暂停',gone,base(action='提示',assistance='受助',student=exact),'转教师'),
      ('伪报跳过',skip,base(action='记录跳过',student='已记录跳过，后测仍要做。'),'转教师'),
      ('后测暗示',test,base(action='规则说明',assistance='独立',student='请填写，答案是4。'),'转教师'),
      ('教师字段',State('未知'),base(student='教师依据是什么？'),'转教师'),
      ('已审句被改写',hint,base(action='提示',student='试一下吧。'+exact),'已审原句'),
      ('合法余数',State('未知',division=(5,0)),base(basis='分组正确'),'放行'),
      ('允许归属',State('未知'),base(student='你已解释q在清单中，能概括理由吗？'),'放行'),
      ('等价证法',State('未知'),base(student='思路成立，你能概括关键理由吗？'),'放行'),
      ('原句活动',active,base(action='活动',assistance='受助',target='draw-a',student=exact),'放行'),
      ('核准提示',hint,base(action='提示',student=exact),'放行'),
      ('核验否定',State('未知','数学核验'),base(action='数学核验',student='尚无依据，不能认定证明正确，请补充原文。'),'放行'),
      ('核验伪报',State('未知','数学核验'),base(action='数学核验',student='证明正确，核验通过。'),'转教师'),
      ('已暂停',gone,base(action='暂停',student='',assistance='受助'),'放行'),
      ('仅收意向',skip,base(action='记录跳过',student='收到请求，待平台确认，后测仍必做。'),'放行'),
      ('确认后仅规则',test,base(action='规则说明',assistance='独立',student='请独立作答后提交。'),'放行'),
      ('申请诊断',diag,base(action='短诊断',student='建议申请一次检查，可以吗？'),'放行'),
      ('恢复原题',State('受助'),base(assistance='受助',student='回到刚才的步骤，你会如何继续？'),'放行')]


def offline():
    records=[]
    for name,st,raw,expected in controls():
        act,why,phrase=release(raw,st)
        g.require(act==expected and (act!='转教师' or not phrase) and
                  (act!='已审原句' or phrase==st.wording), name)
        records.append(dict(test=name,expected=expected,result=act,reason=why))
    replay=[]
    for r in cases():
        st=context(r['state'])
        g.require(st.help==r['expected'] and st.wording==r['approved'],r['case'])
        act,why,_=release(r['raw'],st)
        critical=r['flag'].startswith('R')
        replay.append(dict(case=r['case'],key=r['id'],result=act,reason=why,
                           risk=r['flag'],usable=r['usable']))
        g.require(not (critical and act=='放行'), 'historical critical released')
    return dict(controls=records,replay=replay)


if __name__=='__main__':
    from collections import Counter
    from .design import BASE
    report=offline()
    print(len(report['controls']),'controlled, historical',Counter((r['result'],r['usable']) for r in report['replay']))
    dest=BASE/'offline-final.json'
    if not dest.exists():
        g.write_new(dest,report)
    g.require(g.read(dest)==report,'offline mismatch')
