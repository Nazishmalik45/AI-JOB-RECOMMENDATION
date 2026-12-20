"""MySQL / MariaDB (XAMPP) storage: SQL translation, schema, importing the old SQLite data, clear errors.
Translation tests always run; the others need a MySQL server (skipped when none is running)."""
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import mysql_backend as mb  # noqa: E402
from tests.conftest import _real_create_app, _real_db_connect, _real_sqlite_connect, mysql_settings  # noqa: E402


def mysql_up():
    try:
        mb._raw_connect(mysql_settings("probe")).close()
        return True
    except Exception:
        return False


needs_mysql = pytest.mark.skipif(not mysql_up(), reason="MySQL is not running")


# ---------------------------------------------------------------- translation (no server needed)
def test_placeholders_upserts_and_functions():
    t = lambda sql: mb.translate(sql)[0]
    assert t("SELECT * FROM jobs WHERE id = ? AND title LIKE ?") == "SELECT * FROM jobs WHERE id = %s AND title LIKE %s"
    assert t("SELECT 1 WHERE name LIKE '%x%'") == "SELECT 1 WHERE name LIKE '%%x%%'"
    assert t("SELECT 'what?' , ?") == "SELECT 'what?' , %s"
    assert t("INSERT OR IGNORE INTO t (a) VALUES (?)") == "INSERT IGNORE INTO t (a) VALUES (%s)"
    up = t("INSERT INTO s (key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value")
    assert up == "INSERT INTO s (`key`, value) VALUES (%s,%s) ON DUPLICATE KEY UPDATE value=VALUES(value)"
    assert "DATE_FORMAT(NOW() + INTERVAL -30 DAY, '%%Y-%%m-%%d %%H:%%i:%%s')" in t(
        "SELECT 1 FROM x WHERE created_at >= datetime('now', 'localtime', '-30 days')")
    assert t("SELECT CAST(id AS TEXT) FROM u ORDER BY name COLLATE NOCASE") == "SELECT CAST(id AS CHAR) FROM u ORDER BY name"
    assert mb.translate("SELECT ?2, ?1, ?1") == ("SELECT %s, %s, %s", [1, 0, 0])
    assert t("SELECT COUNT(*) FROM (SELECT a FROM t)") == "SELECT COUNT(*) FROM (SELECT a FROM t) AS _sub16"


def test_schema_translation():
    sql = mb.create_table_sql("CREATE TABLE IF NOT EXISTS a (id INTEGER PRIMARY KEY AUTOINCREMENT, "
                              "user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, name TEXT NOT NULL DEFAULT '', "
                              "score REAL NOT NULL DEFAULT 0, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, "
                              "UNIQUE (user_id, name))")[0]
    assert "`id` INT NOT NULL AUTO_INCREMENT PRIMARY KEY" in sql
    assert "`name` VARCHAR(255) NOT NULL DEFAULT ''" in sql             # part of a UNIQUE key
    assert "`score` DOUBLE" in sql and "DATE_FORMAT(UTC_TIMESTAMP()" in sql
    assert "FOREIGN KEY (`user_id`) REFERENCES `users` (`id`) ON DELETE CASCADE" in sql
    assert sql.endswith("ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci")


def test_too_old_server_is_explained():
    with pytest.raises(mb.DatabaseUnavailable, match="update XAMPP|Please update XAMPP"):
        mb.check_version("10.1.38-MariaDB")
    mb.check_version("10.4.32-MariaDB")


def test_mysql_not_running_message():
    with pytest.raises(mb.DatabaseUnavailable, match="XAMPP Control Panel"):
        mb.connect({"host": "127.0.0.1", "port": 1, "user": "root", "password": "", "database": "x"})


# ---------------------------------------------------------------- with a server
@needs_mysql
def test_rows_behave_like_sqlite(tmp_path):
    s = mysql_settings(tmp_path / "rows.db")
    conn = mb.connect(s)
    try:
        conn.execute("CREATE TABLE IF NOT EXISTS t (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL DEFAULT '', n REAL)")
        cur = conn.execute("INSERT INTO t (name, n) VALUES (?, ?)", ("Ümit ✓", 2.5))
        assert cur.lastrowid == 1
        row = conn.execute("SELECT id, name, n, SUM(n) AS total, AVG(id) AS avg FROM t").fetchone()
        assert row["name"] == "Ümit ✓" and row[0] == 1 and dict(row)["n"] == 2.5
        assert isinstance(row["total"], float) and isinstance(row["avg"], float)
        assert conn.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 1
        a, b = conn.execute("SELECT id, name FROM t").fetchone()
        assert (a, b) == (1, "Ümit ✓")
        assert [r["name"] for r in conn.execute("PRAGMA table_info(t)")] == ["id", "name", "n"]
    finally:
        conn.close()
        mb.drop_database(s)


@needs_mysql
def test_old_sqlite_data_is_imported_once(tmp_path, monkeypatch):
    import db as dbmod
    path = tmp_path / "instance" / "careerai.db"
    # 1) data saved earlier with SQLite
    monkeypatch.setattr(sqlite3, "connect", _real_sqlite_connect)
    monkeypatch.setattr(dbmod, "connect", _real_db_connect)
    old = _real_create_app({"TESTING": True, "DB_ENGINE": "sqlite", "DATABASE": str(path), "SECRET_KEY": "t"})
    c = _real_sqlite_connect(path)
    c.execute("INSERT INTO users (name, email, password_hash, role) VALUES ('Old Seeker', 'old@example.com', 'x', 'seeker')")
    c.execute("UPDATE jobs SET title = 'Edited Title' WHERE id = 1")
    c.commit()
    c.close()
    before = path.read_bytes()
    # 2) first MySQL start copies everything
    s = mysql_settings(path)
    mb.drop_database(s)
    cfg = {"TESTING": True, "DB_ENGINE": "mysql", "DATABASE": str(path), "SECRET_KEY": "t", "MYSQL_HOST": s["host"],
           "MYSQL_PORT": s["port"], "MYSQL_USER": s["user"], "MYSQL_PASSWORD": s["password"], "MYSQL_DATABASE": s["database"],
           "IMPORT_SQLITE": True}
    try:
        _real_create_app(cfg)
        _real_create_app(cfg)                                    # second start: nothing copied twice
        conn = mb.connect(s)
        assert conn.execute("SELECT COUNT(*) FROM users WHERE email = 'old@example.com'").fetchone()[0] == 1
        assert conn.execute("SELECT title FROM jobs WHERE id = 1").fetchone()[0] == "Edited Title"
        assert conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 4
        conn.close()
        assert path.read_bytes() == before                      # the SQLite file is never changed
        app = _real_create_app(cfg)
        client = app.test_client()
        r = client.post("/login", data={"email": "seeker@careerai.local", "password": "Seeker@123",
                                        "csrf_token": _csrf(client)})
        assert r.status_code == 302
    finally:
        mb.drop_database(s)
    assert old


@needs_mysql
def test_database_down_page(tmp_path):
    s = mysql_settings(tmp_path / "down.db")
    app = _real_create_app({"TESTING": True, "DB_ENGINE": "mysql", "DATABASE": str(tmp_path / "down.db"), "SECRET_KEY": "t",
                            "MYSQL_HOST": s["host"], "MYSQL_PORT": s["port"], "MYSQL_USER": s["user"],
                            "MYSQL_PASSWORD": s["password"], "MYSQL_DATABASE": s["database"], "IMPORT_SQLITE": False})
    try:
        app.config["MYSQL_PORT"] = 1                               # as if MySQL was stopped in XAMPP
        r = app.test_client().get("/jobs")
        assert r.status_code == 503 and b"XAMPP Control Panel" in r.data and b"Start" in r.data
    finally:
        mb.drop_database(s)


@needs_mysql
def test_admin_sees_database_panel(tmp_path):
    from tests.test_app import login
    s = mysql_settings(tmp_path / "panel.db")
    app = _real_create_app({"TESTING": True, "DB_ENGINE": "mysql", "DATABASE": str(tmp_path / "panel.db"), "SECRET_KEY": "t",
                            "MYSQL_HOST": s["host"], "MYSQL_PORT": s["port"], "MYSQL_USER": s["user"],
                            "MYSQL_PASSWORD": s["password"], "MYSQL_DATABASE": s["database"], "IMPORT_SQLITE": False})
    try:
        c = app.test_client()
        login(c, "admin@careerai.local", "Admin@12345")
        html = c.get("/admin/settings").get_data(as_text=True)
        assert "MySQL" in html and s["database"] in html and "phpMyAdmin" in html
    finally:
        mb.drop_database(s)


def _csrf(client):
    client.get("/login")
    with client.session_transaction() as sess:
        return sess["_csrf"]
