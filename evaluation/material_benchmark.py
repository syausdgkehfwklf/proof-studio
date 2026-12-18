"""Run locally from the project root with python -m evaluation.material_benchmark FILE.pdf."""

import re
import sys
from pathlib import Path
from time import perf_counter

from backend.materials import extract

from .slide_sample import slides

# Independent labels for scoring only, never imported by the parser.
LABELS = {
    11: ("整除的性质", "b∣a", "a∣c", "证明."),
    12: ("证明(续)", "(3)", "(4)", "c∣(ua+vb)"),
    15: ("素数有无穷多个", "N=p₁p₂⋯pₖ+1", "q∣(p₁p₂⋯pₖ+1)", "q∣(p₁p₂⋯pₖ)"),
    17: ("算术基本定理", "利用反证法", "分解式不唯一", "m=p₁p₂"),
    18: ("证明(续)", "最小正整数", "p₁∤(q₁-p₁)", "矛盾"),
}


def benchmark(path):
    doc = path.read_bytes()
    slides_pdf, native, _ = extract.prepare(slides(), "pptx")
    checks = [(doc, n, [], terms) for n, terms in LABELS.items()]
    checks.append((slides_pdf, 1, native[0], ("偶数", "n=2k", "表格", "插图")))
    with extract.fitz.open() as scan:
        page = scan.new_page(width=720, height=540)
        page.insert_image(page.rect, stream=extract.parse_page(slides_pdf, 2)["image"])
        checks.append((scan.tobytes(), 1, [], ("偶数", "6=2")))
    rows = [
        "# 解析方案实测",
        "",
        "对比第 11、12、15、17、18 页及自制图表页、纯图页。逐项匹配预先列出的 26 个文字、公式与对象标记，忽略空格。统计含渲染的单次本机总耗时，排除格式转换，首次 OCR 含启动开销。命中率只衡量这些样点。",
        "",
        "| 方案 | 各页命中数 | 合计 | 秒 | 外部接口费 |",
        "|---|---|---|---|---|",
    ]
    misses = []
    for model in ("native", "ocr", "hybrid"):
        scores = []
        t = perf_counter()
        for (data, n, objects, terms), label in zip(
            checks, [*LABELS, "图表", "扫描"], strict=True
        ):
            result = extract.parse_page(data, n, objects, model)
            text = re.sub(
                r"\s+", "", "".join(b["display"] for b in result["detail"]["blocks"])
            )
            text += "".join(o["kind"] for o in result["detail"]["objects"])
            missing = [s for s in terms if s not in text]
            if missing:
                misses.append(f"- {model} · {label} 页未命中 " + "、".join(missing))
            scores.append(len(terms) - len(missing))
        rows.append(
            f"| {model} | {' / '.join(map(str, scores))} | {sum(scores)}/26 | {perf_counter() - t:.2f} | 0 元 |"
        )
        print(rows[-1], flush=True)
    rows += [
        "",
        "## 未命中的标记",
        "",
        *misses,
        "",
        "原生层由 PyMuPDF 读取，图像层用 RapidOCR 的中文 PP-OCRv3 本地 ONNX 权重。图表结构由文件对象和线条共同识别。混合模式保留原生公式，仅在缺少文字层或遇到替代符时调用 OCR。图像识别页都进入人工复核。",
    ]
    (extract.db.ROOT / "docs/解析模型实测.md").write_text(
        "\n".join(rows) + "\n", "utf8"
    )


if __name__ == "__main__":
    benchmark(Path(sys.argv[1]))
