import re
import threading
import uuid
import zipfile
from functools import lru_cache
from io import BytesIO
from pathlib import Path

import numpy as np
import onnxruntime as ort
from fastapi import HTTPException
from tokenizers import Tokenizer

from . import db, notation


def engine(directory):
    cfg = ort.SessionOptions()
    cfg.intra_op_num_threads = 4
    cfg.inter_op_num_threads = 1
    cfg.log_severity_level = 3
    folder = db.DATA / directory
    return (
        Tokenizer.from_file(str(folder / "tokenizer.json")),
        ort.InferenceSession(
            str(folder / "model.onnx"), cfg, providers=["CPUExecutionProvider"]
        ),
    )


@lru_cache(maxsize=1)
def encoder():
    tokenizer, session = engine("emb")
    tokenizer.enable_truncation(max_length=512)
    return tokenizer, session


def embed(text):
    tokenizer, session = encoder()
    ids = np.array([tokenizer.encode(text).ids], dtype=np.int64)
    inputs = {
        "input_ids": ids,
        "attention_mask": np.ones_like(ids),
        "token_type_ids": np.zeros_like(ids),
    }
    encoded = session.run(None, {k.name: inputs[k.name] for k in session.get_inputs()})[
        0
    ]
    v = encoded[0, 0] if encoded.ndim == 3 else encoded[0]
    return str((v / max(1e-8, np.linalg.norm(v))).tolist())


def pages(filename, data):
    stream = BytesIO(data)
    ext = Path(filename).suffix.lower()
    if ext in (".txt", ".md"):
        return data.decode("utf-8-sig").split("\f")
    if ext == ".pdf":
        from pypdf import PdfReader

        pdf = PdfReader(stream)
        if len(pdf.pages) > 300:
            raise ValueError()
        return [p.extract_text() or "" for p in pdf.pages]
    if ext in (".pptx", ".docx"):
        with zipfile.ZipFile(stream) as z:
            if sum(i.file_size for i in z.infolist()) > 80 * 1024 * 1024:
                raise ValueError()
        stream.seek(0)
        if ext == ".pptx":
            from pptx import Presentation

            return [
                "\n".join(sh.text for sh in slide.shapes if sh.has_text_frame)
                for slide in Presentation(stream).slides
            ]
        from docx import Document

        return ["\n".join(p.text for p in Document(stream).paragraphs)]
    raise HTTPException(415, "支持 PDF、PPTX、DOCX、TXT 和 Markdown 文档")


writer = threading.Lock()


def ingest(title, texts, first=1, replace=None):
    if not title.strip() or len(title) > 140 or first < 1:
        raise HTTPException(422, "请检查标题和起始页码")
    parts = []
    for page_no, text in enumerate(texts, first):
        # NFKC would change 2³ to 23. Preserve the imported mathematical notation.
        body = re.sub(r"\s+", " ", text).strip()
        if not body:
            continue
        for start in range(0, len(body), 340):
            parts.append((page_no, body[start : start + 390]))
            if start + 390 >= len(body):
                break
    if not parts or len(parts) > 600:
        raise HTTPException(
            422, "未提取到文字，或文档超过 600 段。请使用带文字层的较小文档"
        )
    sid = replace or uuid.uuid4().hex
    with writer:
        vectors = [
            (sid, i, p, text, embed(text)) for i, (p, text) in enumerate(parts, 1)
        ]
        with db.connect() as conn:
            if replace:
                if not conn.execute(
                    """UPDATE sources SET title=%s, revision=revision+1, updated=now()
                                        WHERE id=%s""",
                    (title.strip(), sid),
                ).rowcount:
                    raise HTTPException(404, "原资料不存在")
                conn.execute("DELETE FROM chunks WHERE source=%s", (sid,))
            else:
                conn.execute(
                    "INSERT INTO sources(id,title) VALUES (%s,%s)", (sid, title.strip())
                )
            with conn.cursor() as cur:
                cur.executemany(
                    "INSERT INTO chunks VALUES (%s,%s,%s,%s,%s::vector)", vectors
                )
    return {"id": sid, "parts": len(parts), "pages": len({p for p, _ in parts})}


def keywords(text):
    words = re.findall(r"[\u4e00-\u9fff]+|[a-z0-9]+", text.lower())
    return {
        part
        for word in words
        for part in (
            [word]
            if word.isascii() or len(word) < 2
            else [word[i : i + 2] for i in range(len(word) - 1)]
        )
    }


def search(query):
    q = notation.normalize(query)
    if not q:
        return []
    terms = keywords(q)
    formulas = set(notation.relations(q))
    literal = q in notation.symbols(q)
    rows = db.all_rows(
        """SELECT s.id,s.title,s.revision,c.page,c.part,c.body,
                          1-(c.embedding <=> %s::vector) AS similarity
                          FROM chunks c JOIN sources s ON s.id=c.source""",
        (embed(q[:500]),),
    )
    hits = []
    for r in rows:
        text = notation.normalize(r["body"])
        if formulas and not formulas.issubset(notation.relations(text)):
            continue
        if literal and q not in notation.symbols(text):
            continue
        lexical = len(keywords(text) & terms) / max(1, len(terms))
        sem = r.pop("similarity")
        if q in text or sem >= 0.64 or (lexical > 0 and sem > 0.41) or lexical >= 0.45:
            r["score"] = round(
                0.68 * max(0, sem) + 0.32 * (1 if q in text else lexical), 4
            )
            hits.append(r)
    return sorted(hits, key=lambda r: -r["score"])[:5]
