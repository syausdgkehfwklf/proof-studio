import hashlib
import hmac
import os
import secrets
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / ".runtime"
DATA.mkdir(exist_ok=True)
PG = DATA / "pgserver" / "pginstall" / "bin"
CLUSTER = DATA / "data"
PORT = 55473
SCHEMA = "teaching"
URL = os.getenv("TEACHING_DATABASE_URL")


def secret(filename):
    path = DATA / filename
    if not path.exists():
        with path.open("x", encoding="ascii") as f:
            f.write(secrets.token_urlsafe(36))
    return path.read_text("ascii").strip()


def control(*args, check=True):
    return subprocess.run(
        [PG / "pg_ctl.exe", "-D", CLUSTER, *args],
        check=check,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def start():
    if URL:
        return
    secret("pg.pass")
    if not (CLUSTER / "PG_VERSION").exists():
        subprocess.run(
            [
                PG / "initdb.exe",
                "-D",
                CLUSTER,
                "-U",
                "platform",
                "--encoding=UTF8",
                "--locale=C",
                "--auth=scram-sha-256",
                "--pwfile",
                DATA / "pg.pass",
            ],
            check=True,
        )
    if control("status", check=False).returncode:
        result = control(
            "-l",
            DATA / "postgres.log",
            "-o",
            f"-p {PORT} -h 127.0.0.1 -c log_statement=none -c log_parameter_max_length_on_error=0",
            "-w",
            "start",
            check=False,
        )
        if result.returncode:
            raise RuntimeError(
                "启动数据库失败，请检查 .runtime/postgres.log 和端口 55473"
            )


def stop():
    if (
        not URL
        and (CLUSTER / "PG_VERSION").exists()
        and not control("status", check=False).returncode
    ):
        control("stop", "-m", "fast", "-w")


@contextmanager
def connect():
    settings = (
        {}
        if URL
        else dict(
            host="127.0.0.1",
            port=PORT,
            dbname="postgres",
            user="platform",
            password=secret("pg.pass"),
        )
    )
    with psycopg.connect(
        URL or "", **settings, row_factory=dict_row, connect_timeout=5
    ) as con:
        con.execute(
            sql.SQL("SET search_path TO {}, public").format(sql.Identifier(SCHEMA))
        )
        yield con


def init():
    start()
    with connect() as con:
        con.execute("CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public")
        con.execute(
            sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(sql.Identifier(SCHEMA))
        )
        con.execute((ROOT / "backend" / "schema.sql").read_text("utf-8"))


def all_rows(query, params=()):
    with connect() as con:
        return con.execute(query, params).fetchall()


def one(query, params=()):
    with connect() as con:
        return con.execute(query, params).fetchone()


def fingerprint(value):
    return hashlib.sha256(value.encode()).hexdigest()


def ticket(expiry=None):
    expires = str(expiry or (int(time.time()) + 8 * 3600))
    signature = hmac.digest(
        secret("console.key").encode(), ("browser-" + expires).encode(), "sha256"
    )
    return expires + "." + signature.hex()


def authorized(token):
    if hmac.compare_digest(token.encode(), secret("console.key").encode()):
        return True
    expiry = token.split(".")[0]
    return (
        expiry.isascii()
        and expiry.isdigit()
        and len(expiry) == 10
        and int(expiry) > time.time()
        and hmac.compare_digest(token.encode(), ticket(expiry).encode())
    )


if __name__ == "__main__":
    start()
    with connect() as conn:
        conn.execute("CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public")
        print(
            conn.execute(
                "SELECT version(),extversion FROM pg_extension WHERE extname='vector'"
            ).fetchone()
        )
