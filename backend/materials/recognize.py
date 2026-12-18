"""Local OCR fallback. No provider credentials or external services."""

from functools import lru_cache
from io import BytesIO

from PIL import Image

from .. import notation
from .extract import drawing_box


@lru_cache(maxsize=1)
def engine():
    from rapidocr_onnxruntime import RapidOCR

    return RapidOCR(intra_op_num_threads=2, inter_op_num_threads=1)


def read_image(image):
    with Image.open(BytesIO(image)) as im:
        w, h = im.size
    result, _ = engine()(image)
    blocks = []
    for points, text, score in result or []:
        if not text.strip():
            continue
        xs, ys = zip(*points, strict=True)
        box = drawing_box([min(xs), min(ys), max(xs), max(ys)], w, h)
        blocks.append(
            {
                "text": text,
                "display": notation.normalize(text),
                "box": box,
                "size": round((max(ys) - min(ys)) * 0.4, 2),
                "white": False,
                "source": "ocr",
                "confidence": round(float(score), 4),
            }
        )
    return blocks
