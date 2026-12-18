"""Small reproducible format fixture, with editable text, a native table and embedded graphic."""

from io import BytesIO

import pymupdf as fitz
from pptx import Presentation
from pptx.util import Inches, Pt


def slides():
    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[6])

    def line(txt, y):
        p = slide.shapes.add_textbox(
            Inches(0.8), Inches(y), Inches(8), Inches(0.6)
        ).text_frame.paragraphs[0]
        p.text = txt
        p.font.name = "Microsoft YaHei"
        p.font.size = Pt(24)

    line("定义（偶数）", 0.8)
    line("若存在整数 k 使 n = 2k，则 n 是偶数。", 1.7)
    table = slide.shapes.add_table(
        3, 2, Inches(1), Inches(3), Inches(4), Inches(2)
    ).table
    for i, row in enumerate([("k", "n"), ("2", "4"), ("3", "6")]):
        for j, s in enumerate(row):
            table.cell(i, j).text = s
    with fitz.open() as doc:
        page = doc.new_page(width=180, height=100)
        for x in [30, 90, 150]:
            for y in [25, 75]:
                page.draw_circle((x, y), 15, fill=(0, 0.4, 0.6))
        slide.shapes.add_picture(
            BytesIO(page.get_pixmap().tobytes("png")), Inches(6), Inches(3), Inches(3)
        )
    slide = deck.slides.add_slide(deck.slide_layouts[6])
    line("例", 1)
    line("6 = 2 × 3，所以 6 是偶数。", 2)
    out = BytesIO()
    deck.save(out)
    return out.getvalue()
