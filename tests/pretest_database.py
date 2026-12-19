"""Private throwaway cluster for this suite. Never use the platform DSN or data directory."""
import os
import secrets
import socket
import subprocess
from contextlib import contextmanager

import psycopg
from psycopg.rows import dict_row
import pytest

from backend.db import PG


@pytest.fixture(scope="module")
def private_pg(tmp_path_factory):
    root = tmp_path_factory.mktemp("pretest_pg")
    data = root / "cluster"
    pwfile = root / "password"
    password = secrets.token_urlsafe(32)
    pwfile.write_text(password, encoding="ascii")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("PG")}

    def command(name, *args):
        subprocess.run([PG / (name + ".exe"), "-D", data, *args], cwd=root,
                       check=True, timeout=60, env=env, stdout=subprocess.DEVNULL,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

    command("initdb", "--locale=C", "--encoding=UTF8", "--no-sync",
            "--auth=scram-sha-256", "--pwfile", pwfile, "-U", "pt_fixture")
    pwfile.unlink()
    command("pg_ctl", "-l", root / "log", "-o",
            f"-h 127.0.0.1 -p {port} -c log_statement=none -c log_parameter_max_length_on_error=0",
            "-w", "start")

    @contextmanager
    def connect():
        with psycopg.connect(host="127.0.0.1", port=port, user="pt_fixture", dbname="postgres",
                             password=password, connect_timeout=5, row_factory=dict_row) as conn:
            yield conn

    try:
        with connect() as conn:
            assert conn.info.user == "pt_fixture"
        yield connect
    finally:
        command("pg_ctl", "-m", "fast", "-w", "stop")
