"""The six-page pilot. Anchors refer only to the fingerprinted chapter, never arbitrary PDFs."""

import argparse
import subprocess
from hashlib import sha256
from io import BytesIO
from pathlib import Path

from pypdf import PdfReader

from . import db, sample
from .course_store import Edition, Entry, Page, import_edition

DIGEST = "6c4f6e572285f5c3a79236f03d5767fd7ac4bc9a9d0e6464a0c15245179aab82"
MATERIAL = "chapter-01"
TOPIC = "素数有无穷多个"
SHORT = "整理简写 P = p₁p₂⋯pₖ，仅用于此反证。课件直接写出乘积。"


def read_pages(data):
    if sha256(data).hexdigest() != DIGEST:
        raise ValueError("课件指纹与试点版本不符。须重新核对分段与公式，未写入。")
    pdf = PdfReader(BytesIO(data))
    pages = []
    for n in range(10, 16):
        raw = pdf.pages[n - 1].extract_text()
        label = f"{n} / {len(pdf.pages)}"
        if not raw.strip().endswith(label):
            raise ValueError(f"第 {n} 页页脚不一致")
        image = subprocess.run(
            [
                "pdftoppm",
                "-png",
                "-scale-to",
                "1440",
                "-f",
                str(n),
                "-l",
                str(n),
                "-singlefile",
                "-",
            ],
            input=data,
            capture_output=True,
            check=True,
            timeout=30,
        ).stdout
        if not image.startswith(b"\x89PNG"):
            raise ValueError("原页渲染失败")
        pages.append(Page(n, label, raw, image))
    return tuple(pages)


def course_entries(pages):
    source = {p.number: p for p in pages}

    def lines(n, label, first, last):
        page = source[n]
        parts = page.raw.splitlines(keepends=True)
        start = sum(map(len, parts[:first]))
        end = start + len("".join(parts[first : last + 1]).rstrip())
        return page.fragment(label, start, end)

    def proof(label, start, end):
        page = source[15]
        i = page.raw.index(start)
        j = page.raw.index(end, i) + len(end)
        return page.fragment(label, i, j)

    div = "整除的定义"
    prop = "整除的性质"
    prime = "素数与合数"
    factor = "合数的素因子"
    cards = [
        Entry(
            "div",
            div,
            "定义",
            "整除、因子与倍数",
            "a、b 都是整数，b ≠ 0。存在整数 q 使 a = qb 时，称 b 整除 a，亦即 a 被 b 整除。这里 q 是整数商，没有素性要求。",
            (lines(10, "定义 · 整除", 1, 4),),
            (
                "整除定义",
                "什么是整除",
                "除数",
                "倍数",
                "因子",
                "整除符号",
                "Divisibility",
            ),
            ("b∣a", "a=qb"),
            hints=("先看定义，它对除数有什么要求？",),
        ),
        Entry(
            "zero",
            div,
            "推论",
            "零、自身和单位因子",
            "0 是任何非零整数的倍数。非零整数是自身的倍数。±1 是任何整数的因子。",
            (lines(10, "定义后推断（1）至（3）", 5, 7),),
            ("零的倍数", "非零整数", "自身的倍数"),
            basis=("div",),
        ),
        Entry(
            "div-ex",
            div,
            "例题",
            "正负因子与整除算例",
            "−3 和 3 互相整除。由 3∣9 和 9∣18 可得 3∣18。还可检验 3∣(9+12·2)。",
            (lines(10, "例（1）至（3）", 8, 9),),
            ("整除举例",),
            ("3∣9", "9∣18", "3∣18", "3∣12", "3∣(9+12·2)"),
            basis=("div",),
        ),
        Entry(
            "mutual",
            prop,
            "定理",
            "性质（1） · 互相整除",
            "若 b∣a 且 a∣b，两个整数商的乘积为 1，故 b = ±a。",
            (lines(11, "定理（1）", 2, 3), lines(11, "证明（1）", 8, 9)),
            ("互相整除", "相互整除"),
            ("b=±a",),
            basis=("div",),
        ),
        Entry(
            "trans",
            prop,
            "定理",
            "性质（2） · 整除的传递性",
            "若 a∣b 且 b∣c，写成 b=q₁a、c=q₂b，得到 c=q₂q₁a，故 a∣c。",
            (lines(11, "定理（2）", 4, 4), lines(11, "证明（2）", 10, 11)),
            ("传递性", "传递律"),
            ("a∣c",),
            basis=("div",),
        ),
        Entry(
            "linear",
            prop,
            "定理",
            "性质（3） · 整数线性组合",
            "若 c∣a 且 c∣b，对任意整数 u、v 有 c∣(ua+vb)。写成 a=q₁c、b=q₂c，便有 ua+vb=(uq₁+vq₂)c。取 u=1、v=−1 得 c∣(a−b)。",
            (lines(11, "定理（3）", 5, 5), lines(12, "证明（续） · 第（3）条", 2, 3)),
            (
                "整除两个数的差",
                "整除差",
                "整除其差",
                "整除它们的差",
                "作差",
                "整除性质第三条",
                "线性组合",
                "整除的性质",
                "差的整除性",
            ),
            ("c∣(a−b)", "c∣(ua+vb)", "c∣a", "c∣b"),
            basis=("div",),
            hints=("把差写成两个数的整数线性组合，两个系数分别是什么？",),
        ),
        Entry(
            "finite",
            prop,
            "定理",
            "性质（4） · 有限项的整除性",
            "若 c 整除每一项 aᵢ，则对任意整数系数 uᵢ，c 整除 ∑ᵏᵢ₌₁ uᵢaᵢ。逐项写成 aᵢ=qᵢc 后提取公因子 c。",
            (lines(11, "定理（4）", 6, 6), lines(12, "证明（续） · 第（4）条", 4, 6)),
            ("有限项", "多个整数的线性组合", "整除性质第四条"),
            basis=("div",),
        ),
        Entry(
            "unit",
            prop,
            "例题",
            "1 的因子只有 ±1",
            "整数 1 只有两个因子，即 1 和 −1。正整数中只有 1 能整除 1。",
            (lines(12, "例（1）至（4）", 8, 9),),
            ("1的因子", "谁能整除1", "单位因子"),
            basis=("div",),
        ),
        Entry(
            "prime",
            prime,
            "定义",
            "素数与合数的定义",
            "整数 p>1，若除 ±1 和 ±p 外没有其他因子，则称为素数，否则称为合数。正整数分为 1、素数和合数。",
            (lines(13, "定义 · 素数与正整数分类", 1, 4),),
            ("素数的定义", "质数", "合数的定义", "什么是素数", "什么是合数", "Prime"),
            ("p>1",),
            basis=("div",),
            hints=("先确认这个整数是否大于 1。",),
        ),
        Entry(
            "prime-ex",
            prime,
            "例题",
            "1、3、4、6 的分类与素因子",
            "1 既不是素数也不是合数。3 是素数。4 与 6 是合数，其素因子分别为 2 和 2、3。",
            (lines(13, "例（1）（2）", 5, 7),),
            ("1是素数吗", "1是合数吗", "素数举例", "6的素因子"),
            basis=("prime",),
        ),
        Entry(
            "factor",
            factor,
            "定理",
            "每个合数至少有一个素因子",
            "设 m 是合数。以 4 为归纳基础，写 m=ab，1<a≤b<m。若 a 为素数即可。若 a 为合数，强归纳假设保证它有素因子 p。由 p∣a 和 a∣m 得 p∣m。",
            (
                lines(14, "合数的性质 · 定理", 1, 2),
                lines(14, "证明 · 归纳基础", 3, 5),
                lines(14, "证明 · 归纳步骤", 6, 11),
            ),
            (
                "强归纳法",
                "合数的性质",
                "归纳步骤",
                "合数必有素因子",
                "合数都有素因子",
                "素因子存在性",
            ),
            ("p∣m",),
            basis=("prime", "trans"),
            hints=("把合数写成两个比它小且都大于 1 的整数的乘积。",),
        ),
        Entry(
            "infinite",
            TOPIC,
            "定理",
            TOPIC,
            "反证法。假设只有有限个素数，构造乘积加一的整数，由素因子的整除关系推出矛盾。",
            (
                lines(15, "定理 · Infinite Primes", 1, 2),
                lines(15, "反证法 · 证明全文", 3, 7),
            ),
            (
                "无限多个素数",
                "素数有无限个",
                "素数无穷",
                "素数的无穷性",
                "质数有无穷多个",
                "Infinite Primes",
                "反证法",
            ),
            basis=("I",),
        ),
    ]

    def step(
        code,
        title,
        body,
        refs,
        prior="",
        basis=(),
        aliases=(),
        formulas=(),
        hints=(),
        short=False,
    ):
        cards.append(
            Entry(
                code,
                TOPIC,
                "证明步骤",
                title,
                body,
                refs,
                aliases,
                formulas,
                tuple(prior),
                basis,
                hints,
                "课件反证法",
                SHORT if short else "",
            )
        )

    step(
        "A",
        "假设素数列表已穷尽",
        "反设素数只有有限个，p₁ 到 pₖ 列出了全部素数。由素数 3 的例子可知列表非空。",
        (proof("证明 · 反设", "假设 𝑝1", "是所有的素数"),),
        basis=("prime-ex",),
        aliases=("反设", "穷尽性", "所有素数", "有限个素数"),
        hints=("若要否定原命题，素数列表需要满足什么条件？",),
    )
    step(
        "B",
        "构造乘积加一的整数",
        "设 P 为表中全部素数的乘积，令 N=P+1。",
        (proof("证明 · 构造 N", "构造整数", "𝑝𝑘 + 1."),),
        "A",
        aliases=(
            "定义P",
            "大写P",
            "乘积加一",
            "构造整数",
            "构造N",
            "P是什么",
            "P表示什么",
        ),
        formulas=("N=P+1", "P=p₁p₂⋯pₖ", "p₁p₂⋯pₖ"),
        short=True,
    )
    step(
        "C",
        "反设下 N 为合数",
        "仅在列表穷尽全部素数的反设下，P≥pᵢ，故 N=P+1>pᵢ 且 N>1。若 N 为素数，它应在表中，产生矛盾。任意有限列表无此保证，例如 2、3 给出 7。",
        (proof("证明 · 根据假设判为合数", "根据假设", "一个合数"),),
        "AB",
        ("prime",),
        ("N是合数", "N为合数", "N一定", "N必为", "合数条件", "N为什么是合数"),
        hints=("把 N 的大小与表中的每个素数比较。",),
        short=True,
    )
    step(
        "D",
        "取 N 的一个素因子 q",
        "在列表已穷尽的反设下，先证 N 是合数，再由合数的性质取素因子 q。",
        (proof("证明 · 取素因子", "故存在", "素因子 𝑞"),),
        "C",
        ("factor",),
        (
            "取到素因子",
            "取素因子",
            "存在素因子",
            "选取q",
            "素因子q",
            "取到q",
            "N的素因子",
            "取一个素因子",
        ),
        hints=("要使用合数的性质，先要说明 N 具有什么条件？",),
    )
    step(
        "E",
        "q 必在原列表中",
        "由 D 知 q 是素数，又由 A 知表中包含所有素数，故 q 等于某个 pᵢ。",
        (proof("证明 · 确认列表归属", "满足 𝑞", "中的一个"),),
        "AD",
        aliases=("q在列表", "q属于列表", "列表归属", "q是其中一个", "q在表中"),
        formulas=("q=pᵢ",),
        hints=("反设对这张列表的范围作了什么限定？",),
    )
    step(
        "F",
        "q 整除素数乘积",
        "反设列出了全部素数，素数 q 必在表中。乘积 P 含有因子 q，按整除定义可得 q∣P。只知道 q∣N 还不够。",
        (proof("证明 · 整除乘积", "𝑞 ∣ (𝑝1𝑝2 ⋯ 𝑝𝑘)，", "𝑞 ∣ (𝑝1𝑝2 ⋯ 𝑝𝑘)，"),),
        "BE",
        ("div",),
        ("整除乘积", "整除素数乘积", "乘积被整除"),
        ("q∣P", "q∣(p₁p₂⋯pₖ)"),
        (
            "反设列出了哪些素数？",
            "作为素因子，q 本身属于哪一类数？",
            "再看 P 的乘法式，列表中的每一项在式子里起什么作用？",
        ),
        True,
    )
    step(
        "G",
        "q 整除构造的整数",
        "q 是 N 的素因子。按因子的定义直接得到 q∣N，无需用到列表归属。",
        (proof("证明 · 整除构造数", "𝑞 ∣ (𝑝1", "𝑝𝑘 + 1)"),),
        "D",
        ("div",),
        ("整除构造数", "整除N"),
        ("q∣N", "q∣(p₁p₂⋯pₖ+1)"),
        ("回忆一下，称一个数为 N 的因子意味着什么？",),
    )
    step(
        "H",
        "由两条整除关系作差",
        "q∣P 且 q∣N。用性质（3），取 c=q、a=N、b=P、u=1、v=−1，得 q∣(N−P)。而 N−P=1，故 q∣1。",
        (proof("证明 · 作差", "根据整除的性质", "即 1"),),
        "BFG",
        ("linear",),
        ("同时整除", "q整除1", "N与P的差", "q整除差", "作差得到1"),
        ("q∣(N−P)", "q∣1"),
        ("哪两条整除关系需要同时成立？", "试试把两个被整除的数相减。"),
        True,
    )
    step(
        "I",
        "矛盾与结论",
        "q 是素数，故 q>1。但 1 的因子只有 ±1，与 q∣1 矛盾。反设不成立，因此素数有无穷多个。",
        (proof("证明 · 矛盾与结论", "但 𝑞", "故假设不成立."),),
        "DH",
        ("prime", "unit"),
        ("矛盾在哪里", "矛盾是什么", "否定反设", "为什么矛盾"),
        ("q>1",),
        ("1 有哪些整数因子？",),
    )
    cards.append(
        Entry(
            "gap",
            TOPIC,
            "易错推断",
            "缺少列表归属的依据",
            "不能从 q∣N 直接推出 q∣P。还需要 q 是素数且反设的列表穷尽所有素数。局部反例为 P=6、N=7、q=7，7∣7 但 7∤6。反例只检验这一步推断。",
            (proof("对照 · 列表归属", "满足 𝑞", "中的一个"),),
            basis=("F", "G"),
            path="课件反证法",
            shorthand=SHORT,
            misconception=("q∣N", "q∣P"),
        )
    )
    return tuple(cards)


def from_file(path):
    data = path.read_bytes()
    pages = read_pages(data)
    return Edition(
        "math",
        MATERIAL,
        path.name,
        DIGEST,
        {
            "module": "数论",
            "chapter": "第一章 基础知识",
            "section": "整除与整数的表示",
            "type": "教师原始内容",
            "use": "本机课程审核与获准教学",
            "derivative": sample.TITLE,
            "derived_hash": db.fingerprint("\n".join(sample.PAGES)),
        },
        pages,
        course_entries(pages),
    )


def main():
    parser = argparse.ArgumentParser(description="按原件指纹导入第一章第 10 至 15 页")
    parser.add_argument("file", type=Path)
    book = from_file(parser.parse_args().file)
    if db.URL:
        raise SystemExit("试点导入仅使用本机工作台数据库")
    db.init()
    if not db.one(
        "SELECT id FROM courses WHERE id='math' AND title='信息安全数学基础'"
    ):
        raise SystemExit("未找到匹配的本机课程")
    result = import_edition(book)
    print(
        result,
        len(book.pages),
        "页",
        len(book.entries),
        "条目",
        sum(len(x.refs) for x in book.entries),
        "出处",
    )


if __name__ == "__main__":
    main()
