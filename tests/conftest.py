import uuid

import pytest
from fastapi.testclient import TestClient
from psycopg import sql

from backend import db
from backend.main import app


@pytest.fixture(scope="module")
def client():
    prior = db.SCHEMA
    db.SCHEMA = "test_" + uuid.uuid4().hex
    try:
        with TestClient(app, base_url="http://localhost") as c:
            c.headers["authorization"] = "Bearer " + db.secret("console.key")
            yield c
    finally:
        with db.connect() as conn:
            conn.execute(
                sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(
                    sql.Identifier(db.SCHEMA)
                )
            )
        db.SCHEMA = prior
