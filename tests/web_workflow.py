"""Runs the UI on an ephemeral port against a fresh temporary schema."""

import os
import socket
import subprocess
import sys
import threading
import time
import uuid
from functools import partial
from pathlib import Path

import httpx
import uvicorn
from psycopg import sql

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend import db, official, sample
from backend.course_pilot import from_file
from backend.course_store import import_edition
from backend.main import app

probes = []


def mock_provider(request):
    probes.append(str(request.url))
    return httpx.Response(
        200,
        json={
            "choices": [{"message": {"content": "21"}, "finish_reason": "stop"}],
            "usage": {"total_tokens": 22},
        },
    )


# The browser exercises the normal backend, but no provider receives a request.
httpx.Client = partial(httpx.Client, transport=httpx.MockTransport(mock_provider))
db.SCHEMA = "ui_test_" + uuid.uuid4().hex
sock = socket.socket()
sock.bind(("127.0.0.1", 0))
port = sock.getsockname()[1]
server = uvicorn.Server(
    uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
)
worker = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
worker.start()
try:
    for _ in range(90):
        if server.started:
            break
        time.sleep(0.25)
    assert server.started
    course_test = "--course" in sys.argv
    if course_test:
        sample.seed()
        path = Path(
            os.environ.get(
                "COURSE_CHAPTER_PDF", Path.home() / "Desktop" / "第一章 基础知识.pdf"
            )
        )
        import_edition(from_file(path))
    subprocess.run(
        ["node", "course-test.mjs" if course_test else "workflow-test.mjs"],
        cwd=db.ROOT / "frontend",
        env=os.environ | {"WORKFLOW_URL": f"http://127.0.0.1:{port}"},
        check=True,
        timeout=150,
    )
    if course_test:
        assert not probes
        assert (
            db.one("SELECT count(*) n FROM kb_events WHERE action='verify'")["n"] == 1
        )
        assert db.one("SELECT count(*) n FROM kb_entries WHERE hints_allowed")["n"] == 1
        print("PASS isolated course workflow, no provider calls")
        sys.exit(0)
    assert db.one("select count(*) as n from evaluations")["n"] == 1
    assert db.one("select count(*) as n from interactions")["n"] == 2
    assert probes == [
        p.endpoint + "/chat/completions" for p in official.PROFILES.values()
    ]
    assert db.one("select count(*) as n from model_calls where status='done'")["n"] == 4
    print(
        "PASS 2 simulated official probes / 2 local calls / 2 interactions / 1 evaluation"
    )
finally:
    server.should_exit = True
    worker.join(10)
    with db.connect() as conn:
        conn.execute(
            sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(
                sql.Identifier(db.SCHEMA)
            )
        )
