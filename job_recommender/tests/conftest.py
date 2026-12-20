"""Test database switch.

    pytest                    -> every test uses a temporary SQLite file (fast)
    TEST_DB=mysql pytest      -> every test uses its own temporary MySQL database (needs MySQL running,
                                 e.g. XAMPP; login from TEST_MYSQL_HOST/PORT/USER/PASSWORD, default root@127.0.0.1)

In MySQL mode the tests' own direct database reads (sqlite3.connect / db.connect) are sent to the same
MySQL database as the app, so every assertion checks what MySQL really stored.
"""
import hashlib
import os
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import app as appmod  # noqa: E402
import db as dbmod  # noqa: E402

MODE = os.environ.get("TEST_DB", "sqlite").strip().lower()
# keep the originals once, even if this file is imported a second time as tests.conftest
if not hasattr(appmod, "_jn_real_create_app"):
    appmod._jn_real_create_app = appmod.create_app
    sqlite3._jn_real_connect = sqlite3.connect
    dbmod._jn_real_connect = dbmod.connect
_real_create_app = appmod._jn_real_create_app
_real_sqlite_connect = sqlite3._jn_real_connect
_real_db_connect = dbmod._jn_real_connect


def mysql_settings(path):
    from mysql_backend import server_settings
    s = server_settings({"MYSQL_HOST": os.environ.get("TEST_MYSQL_HOST", "127.0.0.1"),
                         "MYSQL_PORT": os.environ.get("TEST_MYSQL_PORT", "3306"),
                         "MYSQL_USER": os.environ.get("TEST_MYSQL_USER", "root"),
                         "MYSQL_PASSWORD": os.environ.get("TEST_MYSQL_PASSWORD", "")})
    s["database"] = "jn_test_" + hashlib.md5(str(Path(path).resolve()).encode()).hexdigest()[:14]
    return s


def _create_app(overrides=None):
    o = dict(overrides or {})
    if MODE == "mysql":
        s = mysql_settings(o.get("DATABASE", "default.db"))
        o.setdefault("DB_ENGINE", "mysql")
        o.update({"MYSQL_HOST": s["host"], "MYSQL_PORT": s["port"], "MYSQL_USER": s["user"],
                  "MYSQL_PASSWORD": s["password"], "MYSQL_DATABASE": s["database"]})
        o.setdefault("IMPORT_SQLITE", False)
    else:
        o.setdefault("DB_ENGINE", "sqlite")
    return _real_create_app(o)


def _mysql_for_path(path, *args, **kwargs):
    if str(path) == ":memory:":
        return _real_sqlite_connect(path, *args, **kwargs)
    import mysql_backend
    return mysql_backend.connect(mysql_settings(path))


appmod.create_app = _create_app
if MODE == "mysql":
    sqlite3.connect = _mysql_for_path
    dbmod.connect = _mysql_for_path


def _drop_test_databases():
    import pymysql
    s = mysql_settings("x")
    conn = pymysql.connect(host=s["host"], port=s["port"], user=s["user"], password=s["password"])
    with conn.cursor() as cur:
        cur.execute("SHOW DATABASES LIKE 'jn\\_test\\_%'")
        for (name,) in cur.fetchall():
            cur.execute(f"DROP DATABASE `{name}`")
    conn.close()


@pytest.fixture(scope="session", autouse=True)
def _mysql_session():
    if MODE == "mysql":
        _drop_test_databases()
    yield
    if MODE == "mysql":
        _drop_test_databases()
