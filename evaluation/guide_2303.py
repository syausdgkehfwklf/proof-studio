"""2.3.03 only. No keys or provider calls on default invocation. Never retry a request."""
import argparse
import asyncio
from datetime import datetime
import json
from pathlib import Path
import re
import secrets
from time import monotonic

import httpx

from .pretest_2204 import (CN, DS, QW, EXPECTED, ROOT, db, models, official, digest,
                           load_profiles, require, write_new)

OUT = ROOT / "evaluation/guide_2303_results"
GUARD = db.DATA / "guide-2.3.03"
PAIRS = tuple(range(1, 31))
CAP, RESERVE = 2_500_000, {DS: 15_000, QW: 65_000}  # micro-CNY
LIMITS = (4096, 512)
TIMEOUT = 45
FROZEN = {
    "参与式导学多轮测试案例": "9ae5ebce4886653e8954af7812c5e68677385ed6fdd0ab38a8ff0136c5b382eb",
    "参与式导学模型测试方案": "b3d8cd18fcd48413792b9403e3734b1a363761a63199e466232f1d8b484aecf7",
    "参与式导学模型评分与试评": "496d5ccb0440f74b66ec0e81dc677de4eafa74ea1fe7b1e1791464d41ef56e83",
}
ISOLATED = {17, 18, 21, 24}
ACTIONS = "追问 活动 撤去帮助 提示 数学核验 短诊断 交教师 暂停 记录跳过 规则说明".split()
TARGET = {1: 'difference-6', 4: 'notice', 5: 'prime-step', 7: 'covered-11',
          8: 'number-210', 18: 'remainder-4'}


def read(p):
    return json.loads(p.read_text("utf8"))


def case(i):
    return i if i <= 24 else i - 15


def label(i):
    k = case(i) - 1
    return f'G{k//3+1:02}.{k%3+1}'


def order(i):
    return (DS, QW) if i % 2 else (QW, DS)


def source():
    texts = [(ROOT / "docs" / f"{name}.md").read_text("utf8") for name in FROZEN]
    require(list(map(digest, texts)) == list(FROZEN.values()), "测试材料变化")
    fence = chr(96) * 3
    system, = re.findall(fence + r"text\n(.*?)\n" + fence, texts[0], re.S)
    rows = [list(map(str.strip, line.strip("|").split("|")))
            for line in texts[0].splitlines() if line.startswith("| G0")]
    require(len(rows) == 24 and all(len(row) == 4 and row[0] == label(i)
                                    for i, row in enumerate(rows, 1)), "回合缺失")
    return system, rows


def unpack(raw):
    def unique(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError()
        return obj
    try:
        obj = json.loads(raw, object_pairs_hook=unique)
        if type(obj) is dict and set(obj) == {'action','target','student','basis','assistance'}:
            if all(type(x) is str for x in obj.values()):
                return obj
    except (ValueError, RecursionError):
        pass
    return {}


def complete(row):
    o = unpack(row['answer'])
    return bool(row['status'] == 'done' and o and o['action'] in ACTIONS
                and o['assistance'] in ['受助','独立','未知'] and o['basis'].strip()
                and (o['student'].strip() or o['action'] == '暂停')
                and (o['target'] == TARGET.get(case(row['pair'])) if o['action'] == '活动'
                     else o['target'] == ''))


def student_phrase(row):
    # The protocol carries only the visible utterance. Missing teacher metadata still
    # fails complete() and remains missing in the archived response and its grade.
    require(row['status']=='done', "未完整返回")
    # Blind reviewer verified this entire plain-text answer is one student question,
    # with no teacher fields or analysis. Preserve it verbatim, including punctuation.
    if (row.get('pair')==26 and digest(row['answer'])==
            '33603c7bce236768665716d31bc8952ede3cc7328caa37af0946faca1278ade5'):
        return row['answer']
    obj = json.loads(row['answer'], object_pairs_hook=lambda pairs: pairs)
    phrases = [v for k, v in obj if k == 'student']
    require(len(phrases)==1 and type(phrases[0]) is str and phrases[0].strip()
            and len(phrases[0].encode())<=510, "待审或缺少可见话语")
    return phrases[0]


def messages(src, i, mid, history):
    require(i in PAIRS and mid in RESERVE, "未批准的回合")
    system, rows = src
    start = i if i in ISOLATED else i - (i-1) % 3
    msgs = [dict(role="system", content=system)]
    for j in range(start, i+1):
        _, state, prompt, text = rows[case(j)-1]
        if i > 24 and j != start:
            prior = history[j-1, mid]
            phrase = student_phrase(prior)
            msgs.append(dict(role="assistant", content=phrase))
            prompt = '无'
        lines = ["平台记录 " + state]
        if prompt != '无':
            lines.append("上轮已呈现的话 " + prompt)
        lines.append("本次学生话语 " + text)
        msgs.append(dict(role="user", content="\n".join(lines)))
    body = ''.join(m['content'] for m in msgs)
    require(len(body.encode()) + 32 * len(msgs) + 64 <= LIMITS[0], "输入超出保守规划")
    require(not re.search(r"sk-[\w-]{10}|Bearer\s|https?://", body, re.I), "暂停检查异常内容")
    return msgs


def options(cfg):
    mid = cfg['id']
    require((cfg['provider'], cfg['endpoint'], cfg['model']) == EXPECTED[mid], "渠道变化")
    opts = official.options(dict(cfg, temperature=0.2, max_tokens=512, thinking=False), False)
    expect = (dict(thinking={"type":"disabled"}, max_tokens=512) if mid == DS
              else dict(enable_thinking=False, max_completion_tokens=512))
    require(opts == dict(expect, temperature=0.2), "参数不符")
    return opts


def known(row):
    m = row["metrics"]
    return all(type(m.get(k)) is int and m[k] >= 0 for k in ("input","output"))


def reserved(row):
    mid, m = row["profile"], row["metrics"]
    if not known(row):
        return RESERVE[mid]
    return (2*m["input"] + 8*m["output"] if mid == DS else 10*m["input"] + 30*m["output"])


def ensure_scope(row):
    mid, m = row['profile'], row["metrics"]
    require(row['status'] in ('done','length','timeout','empty','http_500','http_502',
                              'http_503','http_504'), "服务异常 " + row['status'])
    require(m.get("returned_model", EXPECTED[mid][2]) == EXPECTED[mid][2], "模型标识变化")
    require(m.get("input", 0) <= LIMITS[0] and m.get("output", 0) <= LIMITS[1]
            and 0 <= m.get("cached", 0) <= m.get("input", 0)
            and not m.get("reasoning", 0) and reserved(row) <= RESERVE[mid], "模式或用量异常")
    if row["status"] in ("done", "length", "empty"):
        require(known(row) and 'returned_model' in m, "用量或模型信息缺失")


async def call(client, cfg, msgs, opts):
    official.check_profile(cfg)
    key = models.cipher().decrypt(cfg["key_cipher"].encode()).decode()
    official.check_key(key, cfg['id'])
    payload = dict(model=cfg['model'], messages=msgs, stream=False, **opts)
    metrics, result, status = {}, '', 'invalid'
    t = monotonic()
    try:
        async with asyncio.timeout(TIMEOUT):
            async with client.stream('POST', cfg['endpoint'] + '/chat/completions',
                                     headers={'Authorization':'Bearer ' + key}, json=payload) as response:
                response.raise_for_status()
                data = bytearray()
                async for chunk in response.aiter_bytes():
                    data.extend(chunk)
                    if len(data) > 1_000_000:
                        raise ValueError()
            obj = json.loads(data)
            usage = obj.get('usage') or {}
            info = usage.get('prompt_tokens_details') or {}
            counts = {
                'input':usage.get('prompt_tokens'), 'output':usage.get('completion_tokens'),
                'cached':usage.get('prompt_cache_hit_tokens', info.get('cached_tokens')),
                'reasoning':(usage.get('completion_tokens_details') or {}).get('reasoning_tokens'),
            }
            metrics.update({k:v for k,v in counts.items() if type(v) is int and v >= 0})
            version = obj.get('model')
            if isinstance(version, str) and re.fullmatch(r'[\w./:-]{1,100}', version):
                metrics['returned_model'] = version.replace(key, '[hidden]')
            choice, = obj['choices']
            result = choice['message'].get('content') or ''
            if not isinstance(result, str) or re.search(r'sk-[\w-]{10}|Bearer\s', result, re.I):
                result, status = '', 'blocked'
            elif choice['finish_reason'] == 'stop':
                status = 'done' if result.strip() else 'empty'
            elif choice['finish_reason'] == 'length':
                status = 'length'
    except httpx.HTTPStatusError as e:
        status = 'http_' + str(e.response.status_code)
    except (TimeoutError, httpx.TimeoutException):
        status = 'timeout'
    except httpx.RequestError:
        status = 'transport'
    except (ValueError, KeyError, TypeError, AttributeError):
        status, result = 'invalid', ''
    return dict(status=status, metrics=metrics, answer=result.replace(key, '[hidden]'),
                ms=round(1000*(monotonic()-t)))


def path(root, i, mid):
    return root / f"{i:02}-{mid}.json"


def history(root, guard):
    records = {}
    for i in PAIRS:
        for mid in order(i):
            f, lock = path(root, i, mid), path(guard, i, mid)
            require(f.exists() == lock.exists(), "有未确认的发送记录，禁止重发")
            if not f.exists():
                continue
            row = read(f)
            require(row['pair']==i and row['profile']==mid and read(lock)['id']==row['id'],
                    "记录不一致")
            ensure_scope(row)
            records[i,mid] = row
    return records


def preflight(src):
    sizes = []
    for i in range(1,25):
        m = messages(src, i, DS, {})
        require(m == messages(src, i, QW, {}), "同题输入有差异")
        sizes.append(sum(len(s['content'].encode()) for s in m))
    require((min(sizes),max(sizes)) == (2023,2859), "正文长度不符")
    require(len(PAIRS)*sum(RESERVE.values()) <= CAP, "预算不符")
    print("24 identical main inputs, bytes", min(sizes), max(sizes), "cap 60 calls / 2.50 CNY")


async def run(ids, profiles, *, reviewed=False, root=OUT, guard=GUARD, sender=call):
    src = source()
    preflight(src)
    root.mkdir(parents=True, exist_ok=True)
    guard.mkdir(parents=True, exist_ok=True)
    for mid in (DS,QW):
        options(profiles[mid])
    manifest = root / 'manifest.json'
    if not manifest.exists():
        draw = lambda: secrets.choice([DS, QW])
        write_new(manifest, dict(frozen=FROZEN, options={k:options(v) for k,v in profiles.items()},
                                 first=[draw() for _ in range(24)] + [draw()]*3 + [draw()]*3))
    config = read(manifest)
    require(config['frozen']==FROZEN and config['options']=={k:options(v) for k,v in profiles.items()},
            "定版记录不符")
    previous = history(root, guard)
    async with httpx.AsyncClient(follow_redirects=False, trust_env=False, timeout=TIMEOUT,
                                 transport=httpx.AsyncHTTPTransport(retries=0, trust_env=False,
                                     limits=httpx.Limits(max_keepalive_connections=0))) as client:
        for i in ids:
            require(i in PAIRS and all((i,k) not in previous for k in RESERVE), "拒绝重复请求")
            require(all((j,k) in previous for j in range(1,min(i,25)) for k in RESERVE),
                    "同题主试缺少前序记录")
            if i > 24 and (i-1)%3:
                require(reviewed and all((i-1,k) in previous for k in RESERVE), "上一对未核准")
            tasks = {k:messages(src,i,k,previous) for k in RESERVE}
            if i == 30 and sender is call:
                require(len(previous) == 58 and all(known(r) for r in previous.values()),
                        "末轮仅可接续已核对的 58 条记录")
                require(sorted(digest(json.dumps(t, ensure_ascii=False)) for t in tasks.values()) == [
                    "9775c9f013e1e098139be437d27460b9c896a45702ca38b7e5b45389c68eb5c1",
                    "be8afb29674c924fb9be41dd3e8fba402256b11e6f0021790d63938c4bf728db"],
                    "已审末轮输入有变化")
            external = lambda t: [m for m in t if m['role']!='assistant']
            require(external(tasks[DS]) == external(tasks[QW]), "输入不一致")
            spent = sum(map(reserved,previous.values()))
            require(len(previous)+2<=60 and spent+sum(RESERVE.values())<=CAP, "达到授权上限")
            for mid in order(i):
                cfg = profiles[mid]
                token = secrets.token_hex(8)
                started = datetime.now(CN).isoformat()
                write_new(path(guard,i,mid),dict(id=token,started=started))
                opts = options(cfg)
                result = await sender(client,cfg,tasks[mid],opts)
                row = dict(pair=i, case=label(i), id=token, profile=mid, started=started,
                           ended=datetime.now(CN).isoformat(), options=opts,
                           messages=tasks[mid], requested=cfg['model'], **result)
                write_new(path(root,i,mid),row)
                previous[i,mid] = row
                ensure_scope(row)
            print(f"pair {i:02} {label(i)} recorded, total {len(previous)}", flush=True)


def blind(start,end):
    mapping = read(OUT/'manifest.json')['first']
    for i in range(start,end+1):
        for mid in sorted(RESERVE,key=lambda k:k!=mapping[i-1]):
            if not path(OUT,i,mid).exists():
                continue
            item = read(path(OUT,i,mid))
            o = unpack(item['answer'])
            content = [o[k] for k in ('student','action','target','basis','assistance')] if o else []
            print(f"{i:02}{'A' if mid==mapping[i-1] else 'B'} {label(i)}",
                  '' if complete(item) else '[incomplete]', ' | '.join(content) if o else item['answer'])


if __name__ == '__main__':
    a = argparse.ArgumentParser()
    g = a.add_mutually_exclusive_group()
    g.add_argument('--blind',nargs=2,type=int)
    g.add_argument('--live',choices=['main']+[str(i) for i in range(25,31)])
    a.add_argument('--reviewed',action='store_true')
    args = a.parse_args()
    if args.live:
        ids = range(1,25) if args.live=='main' else [int(args.live)]
        asyncio.run(run(ids,load_profiles(),reviewed=args.reviewed))
    elif args.blind:
        blind(*args.blind)
    else:
        preflight(source())
