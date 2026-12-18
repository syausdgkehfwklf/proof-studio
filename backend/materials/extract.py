"""Read a presentation as numbered pages. Preserve original glyphs and normalized geometry."""

import itertools
import json
import re
import shutil
import subprocess
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import RLock
from zipfile import ZipFile

import olefile
import pymupdf as fitz
from pptx import Presentation

from .. import db, notation

LOCK = RLock()  # MuPDF is not thread safe.
MAX_BYTES = 64 * 1024 * 1024
MAX_PAGES = 300
MODEL = "hybrid"
MATH = re.compile(
    r"[∈∉±×∩∪⊂⊆∅∣∤≡∏∑≠≤≥=÷∧∨√∞∃∀∥→≅]|[𝑀-𝟿]|[A-Za-z0-9]\s*[+^<>/|−]\s*[0-9A-Za-z]"
)
FOOTER = re.compile(r"^\s*\d+\s*/\s*\d+\s*$")


def digest(data):
    return sha256(data).hexdigest()


def office():
    candidates = [
        db.DATA / "office/program/soffice.com",
        db.DATA / "office/program/soffice.exe",
        Path("C:/Program Files/LibreOffice/program/soffice.com"),
    ]
    found = next((str(x) for x in candidates if x.is_file()), None)
    if not found:
        found = shutil.which("soffice")
    if not found:
        raise ValueError("本机缺少 LibreOffice 演示转换程序，请安装后重试。")
    return found


def convert(data, ext, target="pdf"):
    """Use a fresh restricted office profile and a server-selected path, never a user filename."""
    with TemporaryDirectory(prefix="ta-", ignore_cleanup_errors=True) as folder:
        root = Path(folder).resolve()
        src = root / ("source." + ext)
        src.write_bytes(data)
        profile = root / "profile"
        (profile / "user").mkdir(parents=True)
        (profile / "user/registrymodifications.xcu").write_text(
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<oor:items xmlns:oor="http://openoffice.org/2001/registry">'
            '<item oor:path="/org.openoffice.Office.Common/Security/Scripting">'
            '<prop oor:name="MacroSecurityLevel" oor:op="fuse"><value>3</value></prop>'
            '<prop oor:name="DisableMacrosExecution" oor:op="fuse"><value>true</value></prop></item>'
            '<item oor:path="/org.openoffice.Office.Common/Security">'
            '<prop oor:name="BlockUntrustedRefererLinks" oor:op="fuse"><value>true</value></prop></item>'
            "</oor:items>",
            encoding="utf8",
        )
        export = (
            'pdf:impress_pdf_Export:{"ExportHiddenSlides":{"type":"boolean","value":"true"}}'
            if target == "pdf"
            else "ppt:MS PowerPoint 97"
        )
        try:
            result = subprocess.run(
                [
                    office(),
                    "-env:UserInstallation=" + profile.as_uri(),
                    "--headless",
                    "--norestore",
                    "--nodefault",
                    "--nofirststartwizard",
                    "--convert-to",
                    export,
                    "--outdir",
                    str(root),
                    str(src),
                ],
                timeout=115,
                check=False,
                capture_output=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except subprocess.TimeoutExpired:
            raise ValueError("演示文稿转换超时，请检查文件或拆分后重试。") from None
        path = root / ("source." + target)
        if (
            result.returncode
            or not path.is_file()
            or path.stat().st_size > MAX_BYTES * 4
        ):
            raise ValueError("无法转换演示文件，请检查文件是否加密、损坏或过大。")
        return path.read_bytes()


def drawing_box(rect, width, height):
    return [
        round(min(1, max(0, v / size)), 5)
        for v, size in zip(rect, (width, height, width, height), strict=True)
    ]


def slide_info(data):
    """Native slide geometry supplements the PDF render, e.g. for borderless tables."""
    with ZipFile(BytesIO(data)) as z:
        if (
            len(z.infolist()) > 12000
            or sum(f.file_size for f in z.infolist()) > 300 * 1024**2
        ):
            raise ValueError("PPTX 解包大小超限。")
        for name in z.namelist():
            if name.lower().endswith("vbaproject.bin"):
                raise ValueError("请移除演示文稿中的宏后导入。")
            if name.endswith(".rels"):
                from lxml import etree

                rels = etree.fromstring(
                    z.read(name),
                    etree.XMLParser(resolve_entities=False, no_network=True),
                )
                if any(
                    r.get("TargetMode") == "External"
                    and not r.get("Type", "").endswith("/hyperlink")
                    for r in rels
                ):
                    raise ValueError("请先把外链图片或媒体嵌入课件。")
    prs = Presentation(BytesIO(data))
    if len(prs.slides) > MAX_PAGES:
        raise ValueError("演示文稿页数超限。")
    result = []
    for slide in prs.slides:
        objects = []
        for s in slide.shapes:
            if not (s.has_table or s.has_chart or s.shape_type == 13):
                continue
            if None in (s.left, s.top, s.width, s.height):
                continue
            box = drawing_box(
                [s.left, s.top, s.left + s.width, s.top + s.height],
                prs.slide_width,
                prs.slide_height,
            )
            item = {
                "kind": "表格" if s.has_table else "图表" if s.has_chart else "插图",
                "box": box,
            }
            if s.has_table:
                item["cells"] = [[c.text for c in row.cells] for row in s.table.rows]
            objects.append(item)
        result.append(objects)
    return result


def prepare(data, suffix):
    if not data or len(data) > MAX_BYTES:
        raise ValueError("请上传非空且不超过 64 MB 的课件。")
    native = []
    if suffix == "pptx":
        native = slide_info(data)
    elif suffix == "ppt":
        with olefile.OleFileIO(BytesIO(data)) as doc:
            if not doc.exists("PowerPoint Document") or any(
                "VBA" in part.upper() for path in doc.listdir() for part in path
            ):
                raise ValueError("请选择不含宏的原生 PPT 文稿。")
    elif suffix != "pdf" or b"%PDF-" not in data[:1024]:
        raise ValueError("仅支持 PDF、PPTX、PPT。")
    pdf = data if suffix == "pdf" else convert(data, suffix)
    with LOCK, fitz.open(stream=pdf, filetype="pdf") as doc:
        if doc.needs_pass or not 1 <= len(doc) <= MAX_PAGES:
            raise ValueError("请提供未加密的 1 至 300 页文档。")
        if native and len(doc) != len(native):
            raise ValueError("演示转换后页数与原件不一致，请核对隐藏页。")
        return pdf, native, len(doc)


def display_line(spans):
    """Derive a searchable script-aware rendering. Keep literal spans separately."""
    anchor = max((s for s in spans if s["text"].strip()), key=lambda x: x["size"])
    baseline = anchor["origin"][1]
    out = []
    for span in spans:
        text = notation.normalize(span["text"])
        if not text:
            continue
        dy = (span["origin"][1] - baseline) / anchor["size"]
        if (
            span["size"] < 0.91 * anchor["size"]
            and abs(dy) > 0.075
            and re.fullmatch(r"[a-zA-Z0-9α-ω+−=-]+", text)
        ):
            text = notation.normalize(("_" if dy > 0 else "^") + "{" + text + "}")
        out.append(text)
    return "".join(out)


def lines(page):
    result = []
    for block in page.get_text(
        "dict", flags=fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES
    )["blocks"]:
        for line in block.get("lines", []):
            spans = line["spans"]
            raw = "".join(s["text"] for s in spans).strip().replace("\x00", "�")
            if not raw:
                continue
            size = max(s["size"] for s in spans)
            box = drawing_box(
                fitz.Rect(line["bbox"]) * page.rotation_matrix,
                page.rect.width,
                page.rect.height,
            )
            result.append(
                {
                    "text": raw,
                    "display": display_line(spans),
                    "box": box,
                    "size": round(size, 2),
                    "white": spans[0]["color"] == 16777215,
                    "source": "text",
                }
            )
    return result


def visuals(page, native):
    objects = list(native)
    w, h = page.rect.width, page.rect.height

    def add(kind, bbox, **more):
        box = drawing_box(fitz.Rect(bbox) * page.rotation_matrix, w, h)
        if not any(
            x["kind"] == kind
            and max(abs(a - b) for a, b in zip(x["box"], box, strict=True)) < 0.025
            for x in objects
        ):
            objects.append(dict(kind=kind, box=box, **more))

    for image in page.get_image_info():
        r = fitz.Rect(image["bbox"])
        # PDF slide templates often paint the shadow of each panel as a thin raster strip.
        if (
            r.width * r.height > w * h * 0.003
            and r.width > w * 0.04
            and r.height > h * 0.04
        ):
            add("插图", image["bbox"])
    if not any(o["kind"] == "表格" for o in objects):
        # Some binary presentations export cells with fills but no explicit grid.
        groups = {}
        for x0, y0, x1, y1, word, *_ in page.get_text("words"):
            groups.setdefault(round(y0 / 3), []).append((x0, y0, x1, y1, word))
        candidates = []
        for group in groups.values():
            row = sorted(group)
            if len(row) < 2 or any(
                b[0] - a[2] < w * 0.045 for a, b in itertools.pairwise(row)
            ):
                candidates = []
                continue
            if candidates and (
                len(candidates[-1]) != len(row)
                or any(
                    abs(a[0] - b[0]) > w * 0.025 for a, b in zip(candidates[-1], row)
                )
            ):
                candidates = []
            candidates.append(row)
            if len(candidates) >= 3:
                r = fitz.Rect(candidates[0][0][:4])
                for line in candidates:
                    for cell in line:
                        r.include_rect(fitz.Rect(cell[:4]))
                add(
                    "表格",
                    r,
                    cells=[[c[-1] for c in line] for line in candidates],
                    inferred=True,
                )
                break
    drawings = page.get_drawings()
    if not any(o["kind"] == "表格" for o in objects) and len(drawings) > 3:
        for table in page.find_tables(strategy="lines").tables:
            if table.row_count >= 2 and table.col_count >= 2:
                cells = table.extract()
                if sum(bool(v) for row in cells for v in row) >= 3:
                    add("表格", table.bbox, cells=cells)
    # Keep vector illustrations as crops of the original page, excluding slide furniture.
    strokes = [
        d
        for d in drawings
        if d["type"] == "s"
        and d["rect"].y1 < h * 0.88
        and d["rect"].y0 > h * 0.1
        and (d["rect"].width > 5 or d["rect"].height > 5)
    ]
    if len(strokes) >= 4 and not any(o["kind"] == "表格" for o in objects):
        rect = fitz.Rect(strokes[0]["rect"])
        for d in strokes[1:]:
            rect.include_rect(d["rect"])
        if rect.width * rect.height > w * h * 0.015:
            add("矢量图", rect)
    return objects


def page_record(page, native, model=MODEL, previous=None):
    if model not in {"native", "hybrid", "ocr"}:
        raise ValueError("未知解析模式")
    scale = min(2.9, 1440 / max(page.rect.width, page.rect.height))
    pix = page.get_pixmap(
        matrix=fitz.Matrix(scale, scale), alpha=False, colorspace=fitz.csRGB
    )
    image = pix.tobytes("png")
    blocks = lines(page)
    # Scan the rendered page and text layer for changes before repeating OCR,
    # table analysis or diagram detection. Include native slide cells in the key.
    signature = digest(
        image + json.dumps([model, native, blocks], sort_keys=True).encode()
    )
    if previous and previous["status"] != "failed":
        cached = previous["detail"]
        matched = cached.get("input_hash") == signature
        if "input_hash" not in cached and not native and cached["mode"] == model:
            # First-generation native PDF pages predate the input fingerprint.
            fields = ("text", "display", "size", "white", "box", "source")
            matched = previous["hash"] == digest(
                image + previous["raw"].encode()
            ) and blocks == [{k: b[k] for k in fields} for b in cached["blocks"]]
        if matched:
            return {**previous, "image": image, "reused_from": previous["source"]}
    issues = []
    try:
        objects = visuals(page, native)
    except Exception:  # noqa: BLE001 - preserve the rendered page on a damaged drawing
        objects = list(native)
        issues.append("图表结构提取异常，请核对原图")
    if (
        model == "ocr"
        or model == "hybrid"
        and (not blocks or "�" in "".join(x["text"] for x in blocks))
    ):
        from .recognize import read_image

        try:
            ocr = read_image(image)
            if ocr:
                blocks = ocr
                issues.append("图像识别结果需对照原图确认")
        except Exception:  # noqa: BLE001 - an OCR failure is recoverable per page
            issues.append("图像识别异常，可切换识别模式重试")
    if not blocks:
        issues.append("未识别出文字，保留整页图像")
    if re.search(r"(?:密码|口令|密钥)(?:为|[：:])", "".join(b["text"] for b in blocks)):
        issues.append("含访问凭据，限制原件，仅提取任务说明")
    if any(
        re.search(r"[\^_]\{[^}]*\}[\^_⁰¹²³⁴-⁹]|\b[ΠΣ]\^|[∏∑]", b["display"])
        for b in blocks
    ):
        issues.append("含多层上下标或求和、连乘，需核对二维排版")
    raw = ""
    for b in blocks:
        if raw:
            raw += "\n"
        b["start"] = len(raw)
        raw += b["text"]
        b["end"] = len(raw)
        b["formula"] = bool(MATH.search(b["text"])) and not bool(
            FOOTER.fullmatch(b["text"])
        )
        if "�" in b["text"] and "含无法解码的字符" not in issues:
            issues.append("含无法解码的字符")
    record = {
        "input_hash": signature,
        "blocks": blocks,
        "objects": objects,
        "issues": issues,
        "mode": model,
        "width": pix.width,
        "height": pix.height,
    }
    return {
        "raw": raw,
        "image": image,
        "detail": record,
        "status": "review" if issues else "ok",
        "hash": digest(image + raw.encode()),
    }


def parse_page(pdf, number, native=None, model=MODEL, previous=None):
    with LOCK, fitz.open(stream=pdf, filetype="pdf") as document:
        if not 1 <= number <= len(document):
            raise ValueError("页码超出范围")
        try:
            return page_record(document[number - 1], native or [], model, previous)
        except Exception as exc:  # noqa: BLE001 - isolate damaged pages
            return {
                "raw": "",
                "image": None,
                "status": "failed",
                "hash": "",
                "detail": {
                    "blocks": [],
                    "objects": [],
                    "mode": model,
                    "issues": [
                        f"页面解析失败（{type(exc).__name__}），请切换模式或重试"
                    ],
                },
            }
