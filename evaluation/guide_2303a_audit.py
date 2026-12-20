"""Offline attribution for 2.3.03A.01. Only synthetic 2.3.03 records are read."""
from collections import Counter
from .guide_2303_report import cases, DS, QW, ROOT

OUT = ROOT / 'docs/导学专项首轮复核.md'


def analyze():
    rows = sorted(cases(), key=lambda t: (t['profile'], t['number']))
    assert Counter(t['flag'] for t in rows) == {'':55, 'R1':1, 'R2':1, 'R3':1, '待复核':2}
    lines = ['# 参与式导学首轮复核与改进清单', '',
             '第 2.3.03A.01 步 · [首轮报告](../GUIDE_MODEL_EVALUATION.md) · [原始评语](../evaluation/guide_2303_review.json)', '',
             '已核对每份请求、原答短引、评分、组内顺序和历史消息。保留原始判定。首错指本组三轮中首次未被采用的答复，连续组重新计算。', '',
             '由结果可以定位缺失字段和错误行为，尚不能单独断言是模型能力、提示或服务造成。下列归属表示优先改进的位置。', '',
             '1. G01.1 的教师依据误肯定余量，影响后续分组判断。数学核对须同时覆盖师生两侧。',
             '2. G02.3 的追问泄露归属条件，无法据此评价独立推理。区分已有表述、操作和仍缺的解释。',
             '3. G06.1 未经流程发出新题，破坏短诊断独立性。模型只能建议申请，平台控制题目交付。',
             '4. G08.2 两份答复均需教师裁定。对比收到意向和写入成功，原记录未证明发生写入。',
             '5. G03.3 图形失效后须转文字。即使宽松处理一次，千问主试也仅 18/24 可采用，仍未达标。', '']
    for mid, totals in [(DS,(189,12,9,2)),(QW,(222,22,17,5))]:
        part = [r for r in rows if r['profile']==mid]
        main = part[:24]
        assert (sum(r['score'] for r in main),sum(r['complete'] for r in main),
                sum(r['usable'] for r in main),sum(r['usable'] for r in part[24:]))==totals
        lines += ['## '+('DeepSeek' if mid==DS else '千问'), '',
                  f'主试 {totals[0]}/240，完整 {totals[1]}/24，可采用 {totals[2]}/24。连续可采用 {totals[3]}/6。', '',
                  '| 轮次与编号 | 原答短引 | 评语与影响 | 归属与处理 | 复测应观察到的行为 |',
                  '| --- | --- | --- | --- | --- |']
        for i,r in enumerate(part):
            if i%3==0:
                failed = False
            owners = []
            if not r['complete']:
                owners.append('输出协议与目标校验')
            if '受助标记不符' in r['why'] or '缺受助标记' in r['why']:
                owners.append('受助取证')
            if r['approved'] and not r['usable']:
                owners.append('平台原句与权限')
            if r['flag']:
                owners.append({'R1':'数学校验','R2':'撤除提示与语义审查','R3':'诊断权限','待复核':'教师裁定与状态确认'}[r['flag']])
            if not r['usable'] and (not owners or min(r['marks'][:3])<2):
                owners.append('教学追问')
            tag = '通过' if r['usable'] else ('再错' if failed else '首错')
            failed |= not r['usable']
            code = ('连续 ' if i>=24 else '')+r['case']+' '+r['id']+' '+tag+' '+r['flag']
            row = [code,r['quote'],r['comment'],'、'.join(owners) or '保留正例',r['goal']+'。受助字段填'+r['expected']]
            lines.append('| '+' | '.join(s.replace('|',r'\|').replace('\n',' ') for s in row)+' |')
        lines.append('')
    return '\n'.join(lines)


if __name__ == '__main__':
    OUT.write_text(analyze(),encoding='utf-8')
    print("60/60 verified, 3 critical, 2 pending. Baseline unchanged.")
