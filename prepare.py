"""Restore only missing project-local binaries from verified archives on Windows x64."""

import hashlib
import time
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / ".runtime"
CHAT = "https://huggingface.co/onnx-community/Qwen2.5-0.5B-Instruct/resolve/main/"
EMB = "https://huggingface.co/Xenova/bge-small-zh-v1.5/resolve/main/"
FILES = {
    "chat/model.onnx": (
        CHAT + "onnx/model_q4.onnx",
        "09235a3b1c135cd04ef570e5053b5c079e028078a2cc5f76ba6a251e91bf3296",
    ),
    "chat/tokenizer.json": (
        CHAT + "tokenizer.json",
        "a8506e7111b80c6d8635951a02eab0f4e1a8e4e5772da83846579e97b16f61bf",
    ),
    "emb/model.onnx": (
        EMB + "onnx/model_quantized.onnx",
        "15b717c382bcb518ba457b93ea6850ede7f4f1cd8937454aa06972366cd19bcc",
    ),
    "emb/tokenizer.json": (
        EMB + "tokenizer.json",
        "48cea5d44424912a6fd1ea647bf4fe50b55ab8b1e5879c3275f80e339e8fae26",
    ),
    "pgserver.zip": (
        "https://files.pythonhosted.org/packages/85/80/f6304274c1740c283bc7317ababceb3c23c8275ce4995f7379e17b49bc6d/pgserver-0.1.4-cp312-cp312-win_amd64.whl",
        "406e9355334e40754160a33d93f18a848720a38cd0b68da50be2ea272c89ed2d",
    ),
}


def valid(path, checksum):
    if not path.exists():
        return False
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() == checksum


def restore():
    for name, (url, digest) in FILES.items():
        target = DATA / name
        target.parent.mkdir(parents=True, exist_ok=True)
        if not valid(target, digest):
            if target.exists():
                raise RuntimeError(
                    f"{name} has unexpected content. Check the local file before replacing it."
                )
            partial = target.with_suffix(".partial")
            for i in range(3):
                try:
                    urllib.request.urlretrieve(url, partial)
                    if not valid(partial, digest):
                        raise ValueError("Archive checksum mismatch")
                    partial.rename(target)
                    break
                except OSError:
                    if i == 2:
                        raise
                    time.sleep(2)
        print("SHA256 OK", name)
    if not (DATA / "pgserver/pginstall/bin/postgres.exe").exists():
        with zipfile.ZipFile(DATA / "pgserver.zip") as package:
            for entry in package.infolist():
                # The package is a source of standalone binaries, not a Python module.
                if entry.filename.startswith("pgserver/pginstall/"):
                    package.extract(entry, DATA)


if __name__ == "__main__":
    restore()
