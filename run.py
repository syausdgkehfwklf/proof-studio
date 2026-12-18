"""One local process and one loopback port. Codes in the URL fragment expire after 8 hours."""

import argparse
import os
import threading
import time
import webbrowser

import httpx
import uvicorn

from backend import db

URL = "http://127.0.0.1:8765"


def running(url=URL):
    try:
        with httpx.Client(timeout=2, trust_env=False) as c:
            return c.get(url + "/api/health").json().get("service") == "teaching-agents"
    except (httpx.HTTPError, ValueError, AttributeError):
        return False


def show(models=False, library=False, materials=False, url=URL):
    for _ in range(70):
        if running(url):
            target = "&page=models" if models else ("&page=library" if library else "")
            if materials:
                target = "&page=materials"
            webbrowser.open(url + "/#ticket=" + db.ticket() + target)
            return
        time.sleep(0.45)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--models", action="store_true")
    parser.add_argument("--library", action="store_true")
    parser.add_argument("--materials", action="store_true")
    options = parser.parse_args()
    active = running()
    # Keep an already-running older workbench and its database lifecycle intact.
    if active and options.materials:
        with httpx.Client(timeout=3, trust_env=False) as c:
            legacy = c.get(URL + "/api/materials").status_code != 401
        if legacy:
            secondary = "http://127.0.0.1:8766"
            if running(secondary):
                if not options.no_browser:
                    show(materials=True, url=secondary)
                return
            db.init()
            if not options.no_browser:
                threading.Thread(
                    target=show,
                    kwargs={"materials": True, "url": secondary},
                    daemon=True,
                ).start()
            uvicorn.run(
                "backend.main:app",
                host="127.0.0.1",
                port=8766,
                access_log=False,
                proxy_headers=False,
                lifespan="off",
            )
            return
    if active:
        if not options.no_browser:
            show(options.models, options.library, options.materials)
        print("工作台已运行。")
        return
    if not (db.ROOT / "frontend/dist/index.html").exists():
        raise SystemExit("请先构建前端。")
    if not options.no_browser:
        threading.Thread(
            target=show,
            args=(options.models, options.library, options.materials),
            daemon=True,
        ).start()
    pid = db.DATA / "web.pid"
    pid.write_text(str(os.getpid()), "ascii")
    try:
        uvicorn.run(
            "backend.main:app",
            host="127.0.0.1",
            port=8765,
            access_log=False,
            proxy_headers=False,
        )
    finally:
        if pid.exists() and pid.read_text("ascii") == str(os.getpid()):
            pid.unlink()
            db.stop()


if __name__ == "__main__":
    main()
