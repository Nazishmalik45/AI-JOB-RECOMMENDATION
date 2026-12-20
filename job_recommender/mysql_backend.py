"""MySQL / MariaDB (XAMPP) storage for JobNexa AI.

The app's SQL is written once (SQLite style). This module gives MySQL connections that behave like
sqlite3 connections for the app: rows work as row["name"] and row[0], "?" placeholders, upserts,
INSERT OR IGNORE, date functions and PRAGMA table_info are translated, and the schema is converted to
InnoDB tables with real foreign keys, utf8mb4 and indexes.
"""
import functools
import re
import sqlite3

import pymysql
from pymysql.constants import CLIENT, FIELD_TYPE
from pymysql.converters import conversions

_real_sqlite_connect = sqlite3.connect          # kept before tests patch sqlite3.connect

IntegrityError = pymysql.err.IntegrityError
OperationalError = pymysql.err.OperationalError

TS_DEFAULT = "(DATE_FORMAT(UTC_TIMESTAMP(), '%Y-%m-%d %H:%i:%s'))"   # same text as SQLite CURRENT_TIMESTAMP
SQL_MODE = "STRICT_TRANS_TABLES,PIPES_AS_CONCAT,NO_ENGINE_SUBSTITUTION"
TABLE_OPTIONS = " ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci"


class DatabaseUnavailable(RuntimeError):
    """MySQL is not running or the login is wrong."""


def _as_text(value):
    return value.decode() if isinstance(value, (bytes, bytearray)) else value


def _as_number(value):
    text = _as_text(value)
    return float(text) if any(c in text for c in ".eE") else int(text)


CONV = dict(conversions)
for _t in (FIELD_TYPE.DATE, FIELD_TYPE.DATETIME, FIELD_TYPE.TIMESTAMP, FIELD_TYPE.TIME, FIELD_TYPE.NEWDATE):
    CONV[_t] = _as_text                         # dates come back as text, exactly like SQLite
CONV[FIELD_TYPE.NEWDECIMAL] = _as_number        # SUM()/AVG() give int/float instead of Decimal
CONV[FIELD_TYPE.DECIMAL] = _as_number


# ------------------------------------------------------------------ rows and cursors
class Row:
    """Works like sqlite3.Row: row["name"], row[0], dict(row), row.keys(), unpacking."""
    __slots__ = ("_values", "_index")

    def __init__(self, values, index):
        self._values = values
        self._index = index

    def __getitem__(self, key):
        if isinstance(key, str):
            try:
                return self._values[self._index[key]]
            except KeyError:
                lowered = {k.lower(): v for k, v in self._index.items()}
                if key.lower() in lowered:
                    return self._values[lowered[key.lower()]]
                raise IndexError("No item with that key") from None
        return self._values[key]

    def keys(self):
        return list(self._index)

    def __iter__(self):
        return iter(self._values)

    def __len__(self):
        return len(self._values)

    def __eq__(self, other):
        if isinstance(other, Row):
            return self._values == other._values and self.keys() == other.keys()
        return tuple(self._values) == other

    def __hash__(self):
        return hash(tuple(self._values))

    def __repr__(self):
        return f"<Row {dict(zip(self.keys(), self._values))}>"


class Cursor:
    def __init__(self, raw):
        self._raw = raw
        self._index = {}
        for i, col in enumerate(raw.description or ()):
            self._index.setdefault(col[0], i)

    def _wrap(self, values):
        return None if values is None else Row(values, self._index)

    def fetchone(self):
        return self._wrap(self._raw.fetchone())

    def fetchall(self):
        return [Row(v, self._index) for v in self._raw.fetchall()]

    def fetchmany(self, size=1):
        return [Row(v, self._index) for v in self._raw.fetchmany(size)]

    def __iter__(self):
        return iter(self.fetchall())

    @property
    def lastrowid(self):
        return self._raw.lastrowid

    @property
    def rowcount(self):
        return self._raw.rowcount

    @property
    def description(self):
        return self._raw.description

    def close(self):
        self._raw.close()


class Connection:
    """sqlite3-style connection on top of PyMySQL."""

    def __init__(self, raw, database):
        self._raw = raw
        self.database = database
        self.row_factory = None                 # accepted and ignored (rows are always Row objects)

    def execute(self, sql, params=()):
        stripped = sql.strip().rstrip(";").strip()
        if "--" in stripped:
            stripped = strip_comments(stripped).strip()
        upper = stripped.upper()
        if upper.startswith("PRAGMA"):
            return self._pragma(stripped)
        if upper.startswith("CREATE TABLE"):
            for statement in create_table_sql(stripped):
                self._run(statement, None)
            return self._run("SELECT 1 FROM DUAL WHERE 1 = 0", None)
        if re.match(r"CREATE\s+(UNIQUE\s+)?INDEX", upper):
            return self._create_index(stripped)
        if upper.startswith("ALTER TABLE") and " ADD COLUMN " in upper:
            return self._add_column(stripped)
        if upper.startswith("DROP INDEX"):
            return self._drop_index(stripped)
        query, order = translate(stripped)
        values = _clean_params(params)
        if order is not None:
            values = tuple(values[i] for i in order)
        return self._run(query, values)

    def _run(self, sql, params):
        cur = self._raw.cursor()
        try:
            cur.execute(sql, params)
        except (pymysql.err.ProgrammingError, pymysql.err.OperationalError, pymysql.err.DataError,
                pymysql.err.InternalError, pymysql.err.NotSupportedError) as exc:
            if len(exc.args) == 2 and isinstance(exc.args[1], str) and "| SQL:" not in exc.args[1]:
                raise type(exc)(exc.args[0], f"{exc.args[1]} | SQL: {' '.join(sql.split())[:400]}") from None
            raise
        return Cursor(cur)

    def executescript(self, script):
        for statement in split_statements(script):
            self.execute(statement)

    def cursor(self):
        return _CursorFacade(self)

    def commit(self):
        self._raw.commit()

    def rollback(self):
        self._raw.rollback()

    def close(self):
        try:
            self._raw.close()
        except pymysql.err.Error:
            pass

    def __enter__(self):
        return self

    def __exit__(self, exc_type, *_):
        if exc_type is None:
            self.commit()
        else:
            self.rollback()
        return False

    # -- schema helpers
    def columns(self, table):
        return self._run("SELECT COLUMN_NAME, DATA_TYPE FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE() "
                         "AND TABLE_NAME = %s ORDER BY ORDINAL_POSITION", (table,)).fetchall()

    def _pragma(self, sql):
        m = re.match(r"PRAGMA\s+table_info\s*\(\s*['\"`]?(\w+)['\"`]?\s*\)", sql, re.I)
        if not m:
            return self._run("SELECT 1 FROM DUAL WHERE 1 = 0", None)      # foreign_keys etc.: always on in InnoDB
        return self._run(
            "SELECT ORDINAL_POSITION - 1 AS cid, COLUMN_NAME AS name, UPPER(DATA_TYPE) AS type, "
            "IF(IS_NULLABLE = 'NO', 1, 0) AS `notnull`, COLUMN_DEFAULT AS dflt_value, "
            "IF(COLUMN_KEY = 'PRI', 1, 0) AS pk FROM information_schema.COLUMNS "
            "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s ORDER BY ORDINAL_POSITION", (m.group(1),))

    def _create_index(self, sql):
        m = re.match(r"CREATE\s+(UNIQUE\s+)?INDEX\s+(?:IF\s+NOT\s+EXISTS\s+)?[`\"]?(\w+)[`\"]?\s+ON\s+[`\"]?(\w+)[`\"]?\s*\((.*)\)\s*$",
                     sql, re.I | re.S)
        if not m:
            raise ValueError(f"Cannot translate index: {sql}")
        unique, name, table, cols = m.groups()
        if self._run("SELECT 1 FROM information_schema.STATISTICS WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s "
                     "AND INDEX_NAME = %s", (table, name)).fetchone():
            return self._run("SELECT 1 FROM DUAL WHERE 1 = 0", None)
        types = {r[0]: r[1].lower() for r in self.columns(table)}
        parts = []
        for col in split_top_level(cols):
            bits = col.strip().replace("`", "").replace('"', "").split()
            cname, order = bits[0], (" " + bits[1].upper() if len(bits) > 1 and bits[1].upper() in ("ASC", "DESC") else "")
            prefix = "(100)" if types.get(cname, "") in ("text", "mediumtext", "longtext", "blob") else ""
            parts.append(f"`{cname}`{prefix}{order}")
        return self._run(f"CREATE {'UNIQUE ' if unique else ''}INDEX `{name}` ON `{table}` ({', '.join(parts)})", None)

    def _drop_index(self, sql):
        m = re.match(r"DROP\s+INDEX\s+(?:IF\s+EXISTS\s+)?[`\"]?(\w+)[`\"]?", sql, re.I)
        row = self._run("SELECT TABLE_NAME FROM information_schema.STATISTICS WHERE TABLE_SCHEMA = DATABASE() "
                        "AND INDEX_NAME = %s LIMIT 1", (m.group(1),)).fetchone()
        if row:
            return self._run(f"DROP INDEX `{m.group(1)}` ON `{row[0]}`", None)
        return self._run("SELECT 1 FROM DUAL WHERE 1 = 0", None)

    def _add_column(self, sql):
        m = re.match(r"ALTER\s+TABLE\s+[`\"]?(\w+)[`\"]?\s+ADD\s+COLUMN\s+(.*)$", sql, re.I | re.S)
        table, definition = m.groups()
        column, fk = column_sql(definition, key_columns=set())
        cur = self._run(f"ALTER TABLE `{table}` ADD COLUMN {column}", None)
        if fk:
            self._run(f"ALTER TABLE `{table}` ADD {fk}", None)
        return cur


def _clean_params(params):
    if params is None:
        return ()
    if isinstance(params, dict):
        raise TypeError("Use ? placeholders")
    out = []
    for p in params:
        if type(p).__module__ == "numpy":          # numpy numbers from pandas
            p = p.item()
        out.append(p)
    return tuple(out)


class _CursorFacade:
    def __init__(self, conn):
        self._conn = conn
        self._cur = None

    def execute(self, sql, params=()):
        self._cur = self._conn.execute(sql, params)
        return self

    def __getattr__(self, name):
        return getattr(self._cur, name)


# ------------------------------------------------------------------ connecting
def server_settings(cfg):
    get = cfg.get if hasattr(cfg, "get") else (lambda k, d=None: getattr(cfg, k, d))
    return {"host": get("MYSQL_HOST", "127.0.0.1") or "127.0.0.1", "port": int(get("MYSQL_PORT", 3306) or 3306),
            "user": get("MYSQL_USER", "root") or "root", "password": get("MYSQL_PASSWORD", "") or "",
            "database": get("MYSQL_DATABASE", "jobnexa_ai") or "jobnexa_ai"}


def _raw_connect(settings, database=None, sql_mode=SQL_MODE):
    try:
        return pymysql.connect(host=settings["host"], port=settings["port"], user=settings["user"],
                               password=settings["password"], database=database, charset="utf8mb4",
                               autocommit=False, conv=CONV, client_flag=CLIENT.FOUND_ROWS, connect_timeout=5,
                               init_command=f"SET SESSION sql_mode = '{sql_mode}'")
    except pymysql.err.OperationalError as exc:
        code = exc.args[0] if exc.args else 0
        where = f"{settings['host']}:{settings['port']}"
        if code in (1045, 1044):
            raise DatabaseUnavailable(
                f"MySQL refused the login for user '{settings['user']}' at {where}. Check MYSQL_USER and MYSQL_PASSWORD "
                f"in the .env file (XAMPP default: user root with an empty password).") from exc
        if code == 1049:
            raise
        if code == 1040:
            raise DatabaseUnavailable("MySQL has too many open connections right now. Wait a moment and reload, "
                                      "or restart MySQL in the XAMPP Control Panel.") from exc
        raise DatabaseUnavailable(
            f"Cannot connect to MySQL at {where}. Open the XAMPP Control Panel and click Start next to MySQL, "
            f"then run the app again.") from exc


def ensure_database(settings):
    name = settings["database"]
    if not re.fullmatch(r"[A-Za-z0-9_]+", name):
        raise DatabaseUnavailable("MYSQL_DATABASE may only contain letters, numbers and underscores.")
    raw = _raw_connect(settings)
    try:
        with raw.cursor() as cur:
            cur.execute("SELECT VERSION()")
            check_version(cur.fetchone()[0])
            cur.execute(f"CREATE DATABASE IF NOT EXISTS `{name}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci")
        raw.commit()
    finally:
        raw.close()


def check_version(version):
    """Needs MariaDB 10.2+ (XAMPP 7.2 or newer) or MySQL 8.0.13+ (text defaults and CHECK rules)."""
    m = re.match(r"(\d+)\.(\d+)\.(\d+)", version or "")
    if not m:
        return
    major, minor, patch = (int(x) for x in m.groups())
    if "mariadb" in version.lower():
        ok = (major, minor) >= (10, 2)
    else:
        ok = (major, minor, patch) >= (8, 0, 13)
    if not ok:
        raise DatabaseUnavailable(
            f"Your database server is version {version}, which is too old. JobNexa AI needs MariaDB 10.2 or newer "
            f"(XAMPP 7.2 or newer, XAMPP 8.x recommended) or MySQL 8.0.13 or newer. Please update XAMPP.")


def connect(settings, sql_mode=SQL_MODE):
    try:
        raw = _raw_connect(settings, settings["database"], sql_mode)
    except pymysql.err.OperationalError as exc:
        if exc.args and exc.args[0] == 1049:          # unknown database: create it, then connect
            ensure_database(settings)
            raw = _raw_connect(settings, settings["database"], sql_mode)
        else:
            raise
    return Connection(raw, settings["database"])


def drop_database(settings):
    raw = _raw_connect(settings)
    try:
        with raw.cursor() as cur:
            cur.execute(f"DROP DATABASE IF EXISTS `{settings['database']}`")
        raw.commit()
    finally:
        raw.close()


# ------------------------------------------------------------------ SQL translation
def split_literals(sql):
    """Yield (is_literal, text) pieces; literals are single-quoted strings."""
    out, buf, i, n = [], [], 0, len(sql)
    while i < n:
        ch = sql[i]
        if ch == "'":
            if buf:
                out.append((False, "".join(buf)))
                buf = []
            j = i + 1
            while j < n:
                if sql[j] == "'":
                    if j + 1 < n and sql[j + 1] == "'":
                        j += 2
                        continue
                    break
                j += 1
            out.append((True, sql[i:j + 1]))
            i = j + 1
            continue
        buf.append(ch)
        i += 1
    if buf:
        out.append((False, "".join(buf)))
    return out


def split_top_level(text, sep=","):
    parts, depth, buf, quote = [], 0, [], False
    for ch in text:
        if ch == "'":
            quote = not quote
        elif not quote:
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
            elif ch == sep and depth == 0:
                parts.append("".join(buf))
                buf = []
                continue
        buf.append(ch)
    if "".join(buf).strip():
        parts.append("".join(buf))
    return parts


def strip_comments(sql):
    out, i, n, quote = [], 0, len(sql), False
    while i < n:
        ch = sql[i]
        if ch == "'":
            quote = not quote
        elif not quote and ch == "-" and sql.startswith("--", i):
            j = sql.find("\n", i)
            i = n if j < 0 else j
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def split_statements(script):
    return [s.strip() for s in split_top_level(strip_comments(script), ";") if s.strip()]


_UNITS = {"day": "DAY", "days": "DAY", "hour": "HOUR", "hours": "HOUR", "minute": "MINUTE", "minutes": "MINUTE",
          "month": "MONTH", "months": "MONTH", "year": "YEAR", "years": "YEAR", "second": "SECOND", "seconds": "SECOND"}
_NOW_RE = re.compile(r"\b(datetime|date)\(\s*'now'((?:\s*,\s*'[^']*')*)\s*\)", re.I)


def _now_sql(match):
    func, mods = match.group(1).lower(), re.findall(r"'([^']*)'", match.group(2) or "")
    base = "UTC_TIMESTAMP()"
    shifts = []
    for mod in mods:
        mod = mod.strip().lower()
        if mod == "localtime":
            base = "NOW()"
            continue
        m = re.fullmatch(r"([+-]?\d+)\s+(\w+)", mod)
        if m and m.group(2) in _UNITS:
            shifts.append(f" + INTERVAL {int(m.group(1))} {_UNITS[m.group(2)]}")
        elif mod == "start of day":
            func = "date"
    fmt = "%Y-%m-%d" if func == "date" else "%Y-%m-%d %H:%i:%s"
    return f"DATE_FORMAT({base}{''.join(shifts)}, '{fmt}')"


_STRFTIME_MAP = {"%M": "%i", "%S": "%s", "%f": "%f", "%W": "%u", "%j": "%j", "%w": "%w"}


def _strftime_sql(match):
    fmt, arg = match.group(1), match.group(2).strip()
    fmt = re.sub(r"%[MSWjw]", lambda m: _STRFTIME_MAP[m.group(0)], fmt)
    if re.fullmatch(r"'now'", arg, re.I):
        arg = "NOW()"
    return f"DATE_FORMAT({arg}, '{fmt}')"


_NOT_ALIAS = {"WHERE", "GROUP", "ORDER", "LIMIT", "UNION", "ON", "JOIN", "LEFT", "INNER", "CROSS", "HAVING", "WINDOW",
              "EXCEPT", "INTERSECT", "NATURAL", "RIGHT", "FULL", "USING"}


def _alias_derived_tables(code):
    """MySQL needs a name for every subquery in FROM / JOIN; SQLite does not."""
    out, pos = [], 0
    for m in re.finditer(r"\b(FROM|JOIN)\s*\(", code, re.I):
        if m.start() < pos:
            continue
        depth, j = 0, m.end() - 1
        while j < len(code):
            if code[j] == "(":
                depth += 1
            elif code[j] == ")":
                depth -= 1
                if depth == 0:
                    break
            j += 1
        inner = code[m.end():j]
        if not re.match(r"\s*SELECT\b", inner, re.I):
            continue
        nxt = re.match(r"\s*(AS\s+)?([A-Za-z_]\w*)", code[j + 1:])
        alias = "" if nxt and (nxt.group(1) or nxt.group(2).upper() not in _NOT_ALIAS) else f" AS _sub{m.start()}"
        out.append(code[pos:m.end()] + _alias_derived_tables(inner) + ")" + alias)
        pos = j + 1
    out.append(code[pos:])
    return "".join(out)


@functools.lru_cache(maxsize=4096)
def translate(sql):
    s = _NOW_RE.sub(_now_sql, sql)
    s = re.sub(r"\bstrftime\(\s*'([^']*)'\s*,\s*([^()]+?)\s*\)", _strftime_sql, s, flags=re.I)
    pieces = split_literals(s)
    code = "\x00".join(text for lit, text in pieces if not lit)
    code = re.sub(r"INSERT\s+OR\s+IGNORE", "INSERT IGNORE", code, flags=re.I)
    code = re.sub(r"INSERT\s+OR\s+REPLACE", "REPLACE", code, flags=re.I)
    if re.search(r"ON\s+CONFLICT\s*(\([^)]*\))?\s*DO\s+NOTHING", code, re.I):
        code = re.sub(r"\s*ON\s+CONFLICT\s*(\([^)]*\))?\s*DO\s+NOTHING", "", code, flags=re.I)
        code = re.sub(r"^\s*INSERT\s+INTO", "INSERT IGNORE INTO", code, flags=re.I)
    code = re.sub(r"ON\s+CONFLICT\s*\([^)]*\)\s*DO\s+UPDATE\s+SET", "ON DUPLICATE KEY UPDATE", code, flags=re.I)
    code = re.sub(r"\bexcluded\.(\w+)", r"VALUES(\1)", code, flags=re.I)
    code = re.sub(r"\s+COLLATE\s+NOCASE", "", code, flags=re.I)
    code = re.sub(r"\bAS\s+TEXT\s*\)", "AS CHAR)", code, flags=re.I)
    code = re.sub(r"\bAS\s+INTEGER\s*\)", "AS SIGNED)", code, flags=re.I)
    code = re.sub(r"\bAS\s+REAL\s*\)", "AS DOUBLE)", code, flags=re.I)
    code = re.sub(r"\brandom\(\)", "RAND()", code, flags=re.I)
    code = re.sub(r"(?<![`\w.])key(?![`\w])", "`key`", code)              # reserved word in MySQL
    code = _alias_derived_tables(code)
    code = code.replace("%", "%%")
    order = None
    if re.search(r"\?\d", code):                      # numbered placeholders ?1 ?2 -> positional
        order = [int(n) - 1 for n in re.findall(r"\?(\d+)", code)]
        code = re.sub(r"\?\d+", "%s", code)
    code = code.replace("?", "%s")
    code_parts = code.split("\x00")
    out, k = [], 0
    for lit, text in pieces:
        if lit:
            out.append(text.replace("%", "%%"))
        else:
            out.append(code_parts[k])
            k += 1
    return "".join(out), order


# ------------------------------------------------------------------ schema (DDL) translation
def column_sql(definition, key_columns):
    """One SQLite column definition -> (MySQL column sql, foreign key constraint or '')."""
    definition = re.sub(r"\s+COLLATE\s+NOCASE", "", definition.strip(), flags=re.I)
    m = re.match(r"[`\"]?(\w+)[`\"]?\s*(.*)$", definition, re.S)
    name, rest = m.group(1), m.group(2)
    fk = ""
    ref = re.search(r"\bREFERENCES\s+[`\"]?(\w+)[`\"]?\s*\(\s*(\w+)\s*\)((?:\s+ON\s+(?:DELETE|UPDATE)\s+(?:CASCADE|SET\s+NULL|RESTRICT|NO\s+ACTION|SET\s+DEFAULT))*)",
                    rest, re.I)
    if ref:
        fk = f"FOREIGN KEY (`{name}`) REFERENCES `{ref.group(1)}` (`{ref.group(2)}`){ref.group(3).upper()}"
        rest = rest[:ref.start()] + rest[ref.end():]
    tm = re.match(r"(\w+)", rest)
    sqlite_type = tm.group(1).upper() if tm else ""
    rest = rest[tm.end():] if tm else rest
    is_pk = bool(re.search(r"\bPRIMARY\s+KEY\b", rest, re.I))
    if sqlite_type in ("INTEGER", "INT", "BIGINT", "BOOLEAN", "SMALLINT"):
        if is_pk and not fk:
            rest = re.sub(r"\bPRIMARY\s+KEY\b", "", rest, flags=re.I)
            rest = re.sub(r"\bAUTOINCREMENT\b", "", rest, flags=re.I)
            return f"`{name}` INT NOT NULL AUTO_INCREMENT PRIMARY KEY{' ' + rest.strip() if rest.strip() else ''}", fk
        mysql_type = "INT"
    elif sqlite_type in ("REAL", "FLOAT", "DOUBLE", "NUMERIC"):
        mysql_type = "DOUBLE"
    elif sqlite_type == "BLOB":
        mysql_type = "LONGBLOB"
    else:                                                 # TEXT and anything else
        keyed = name in key_columns or is_pk or re.search(r"\bUNIQUE\b", rest, re.I)
        mysql_type = "VARCHAR(255)" if keyed else "TEXT"
    rest = re.sub(r"\bAUTOINCREMENT\b", "", rest, flags=re.I)
    rest = re.sub(r"DEFAULT\s+CURRENT_TIMESTAMP", "DEFAULT " + TS_DEFAULT, rest, flags=re.I)
    if mysql_type == "TEXT":                              # TEXT defaults must be expressions in MySQL
        rest = re.sub(r"DEFAULT\s+('(?:[^']|'')*'|-?\d+(?:\.\d+)?)", r"DEFAULT (\1)", rest, flags=re.I)
    return f"`{name}` {mysql_type}{' ' + ' '.join(rest.split()) if rest.strip() else ''}", fk


def _quote_cols(cols):
    return ", ".join(f"`{c.strip().strip('`').strip(chr(34))}`" for c in cols.split(","))


def create_table_sql(sql):
    m = re.match(r"CREATE\s+TABLE\s+(IF\s+NOT\s+EXISTS\s+)?[`\"]?(\w+)[`\"]?\s*\((.*)\)\s*(WITHOUT\s+ROWID)?\s*$",
                 sql, re.I | re.S)
    if not m:
        raise ValueError(f"Cannot translate table: {sql[:80]}")
    table, body = m.group(2), m.group(3)
    defs = [d.strip() for d in split_top_level(body) if d.strip()]
    constraint = re.compile(r"(UNIQUE|PRIMARY\s+KEY|FOREIGN\s+KEY|CHECK|CONSTRAINT)\b", re.I)
    key_columns = set()
    for d in defs:
        km = re.match(r"(?:UNIQUE|PRIMARY\s+KEY)\s*\(([^)]*)\)", d, re.I)
        if km:
            key_columns.update(c.strip().strip("`\"") for c in km.group(1).split(","))
    columns, constraints = [], []
    for d in defs:
        if constraint.match(d):
            um = re.match(r"(UNIQUE|PRIMARY\s+KEY)\s*\(([^)]*)\)(.*)$", d, re.I | re.S)
            if um:
                tail = re.sub(r"\s*ON\s+CONFLICT\s+\w+", "", um.group(3), flags=re.I)
                constraints.append(f"{um.group(1).upper()} ({_quote_cols(um.group(2))}){tail}")
            else:
                fm = re.match(r"FOREIGN\s+KEY\s*\(([^)]*)\)\s*REFERENCES\s+[`\"]?(\w+)[`\"]?\s*\(([^)]*)\)(.*)$", d, re.I | re.S)
                if fm:
                    constraints.append(f"FOREIGN KEY ({_quote_cols(fm.group(1))}) REFERENCES `{fm.group(2)}` "
                                       f"({_quote_cols(fm.group(3))}){fm.group(4).upper()}")
                else:
                    constraints.append(d)
            continue
        col, fk = column_sql(d, key_columns)
        columns.append(col)
        if fk:
            constraints.append(fk)
    return [f"CREATE TABLE IF NOT EXISTS `{table}` (\n  " + ",\n  ".join(columns + constraints) + "\n)" + TABLE_OPTIONS]


# ------------------------------------------------------------------ importing an existing SQLite database
def import_sqlite(conn, sqlite_path, prepare):
    """Copy every row of an (up-to-date) SQLite file into the empty MySQL database. Returns rows copied.
    `prepare(sqlite_conn)` brings the SQLite copy to the current schema first."""
    import shutil
    import tempfile
    from pathlib import Path
    tmp = Path(tempfile.mkdtemp()) / "import.db"
    shutil.copy2(sqlite_path, tmp)                     # never change the original file
    src = _real_sqlite_connect(str(tmp))
    src.row_factory = sqlite3.Row
    try:
        prepare(src)
        src.commit()
        tables = [r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
        mysql_tables = {r[0] for r in conn._run("SELECT TABLE_NAME FROM information_schema.TABLES WHERE TABLE_SCHEMA = DATABASE()", None).fetchall()}
        total = 0
        conn._run("SET FOREIGN_KEY_CHECKS = 0", None)
        conn._run("SET SESSION sql_mode = 'PIPES_AS_CONCAT,NO_ENGINE_SUBSTITUTION'", None)   # lenient while copying
        for table in tables:
            if table not in mysql_tables:
                continue
            target = {r[0] for r in conn.columns(table)}
            cols = [r[1] for r in src.execute(f"PRAGMA table_info({table})") if r[1] in target]
            if not cols:
                continue
            conn._run(f"DELETE FROM `{table}`", None)
            rows = [tuple(r) for r in src.execute(f"SELECT {', '.join(cols)} FROM {table}")]
            if rows:
                sql = f"INSERT INTO `{table}` ({', '.join('`%s`' % c for c in cols)}) VALUES ({', '.join(['%s'] * len(cols))})"
                cur = conn._raw.cursor()
                for i in range(0, len(rows), 500):
                    cur.executemany(sql, rows[i:i + 500])
                total += len(rows)
        conn._run(f"SET SESSION sql_mode = '{SQL_MODE}'", None)
        conn._run("SET FOREIGN_KEY_CHECKS = 1", None)
        return total
    finally:
        src.close()
        shutil.rmtree(tmp.parent, ignore_errors=True)
