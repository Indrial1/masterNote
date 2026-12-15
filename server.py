#!/usr/bin/env python3
"""masterNote - small self-hosted master's grade calculator (multi-user).

Only uses the Python standard library: http.server + sqlite3.
"""
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import time
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

DATA_DIR = Path(os.environ.get("DATA_DIR", "/data"))
DB_PATH = DATA_DIR / "masternote.db"
STATIC_DIR = Path(__file__).resolve().parent / "static"
PORT = int(os.environ.get("PORT", "8080"))
ALLOW_REGISTRATION = os.environ.get("ALLOW_REGISTRATION", "true").lower() in ("1", "true", "yes")
INVITE_CODE = os.environ.get("INVITE_CODE", "").strip()
SECURE_COOKIE = os.environ.get("SECURE_COOKIE", "false").lower() in ("1", "true", "yes")
SESSION_DAYS = 30
PBKDF2_ROUNDS = 200_000

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  username TEXT UNIQUE NOT NULL COLLATE NOCASE,
  pw_hash TEXT NOT NULL,
  pw_salt TEXT NOT NULL,
  created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
  token_hash TEXT PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  expires_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (
  user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
  program TEXT NOT NULL DEFAULT 'My master',
  total_credits REAL NOT NULL DEFAULT 120,
  truncate INTEGER NOT NULL DEFAULT 1,
  target REAL
);
CREATE TABLE IF NOT EXISTS areas (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  name TEXT NOT NULL,
  required_credits REAL,
  sort INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS courses (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  area_id INTEGER NOT NULL REFERENCES areas(id) ON DELETE CASCADE,
  name TEXT NOT NULL,
  semester TEXT NOT NULL DEFAULT '',
  credits REAL NOT NULL DEFAULT 5,
  status TEXT NOT NULL DEFAULT 'done',
  graded INTEGER NOT NULL DEFAULT 1,
  grade REAL,
  exam TEXT NOT NULL DEFAULT '',
  note TEXT NOT NULL DEFAULT '',
  sort INTEGER NOT NULL DEFAULT 0
);
"""

VALID_STATUS = ("done", "planned")


def db():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with db() as conn:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(SCHEMA)


def hash_pw(password, salt=None):
    salt = salt or secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), PBKDF2_ROUNDS).hex()
    return h, salt


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


# ---------- validation helpers ----------

def _num(value, field, lo=None, hi=None, allow_none=False):
    if value is None or value == "":
        if allow_none:
            return None
        raise ApiError(400, f"{field} is required")
    try:
        n = float(str(value).replace(",", "."))
    except ValueError:
        raise ApiError(400, f"{field} must be a number")
    if (lo is not None and n < lo) or (hi is not None and n > hi):
        raise ApiError(400, f"{field} must be between {lo} and {hi}")
    return n


def _text(value, field, maxlen=200, required=False):
    s = str(value if value is not None else "").strip()
    if required and not s:
        raise ApiError(400, f"{field} is required")
    return s[:maxlen]


def clean_course(body):
    status = body.get("status", "done")
    if status not in VALID_STATUS:
        raise ApiError(400, "status must be 'done' or 'planned'")
    graded = bool(body.get("graded", True))
    grade = _num(body.get("grade"), "grade", 1.0, 5.0, allow_none=True) if graded else None
    return {
        "name": _text(body.get("name"), "name", required=True),
        "semester": _text(body.get("semester"), "semester", 20),
        "credits": _num(body.get("credits"), "credits", 0, 120),
        "status": status,
        "graded": 1 if graded else 0,
        "grade": grade,
        "exam": _text(body.get("exam"), "exam", 100),
        "note": _text(body.get("note"), "note", 500),
    }


def clean_area(body):
    return {
        "name": _text(body.get("name"), "name", required=True),
        "required_credits": _num(body.get("required_credits"), "required credits", 0, 1000, allow_none=True),
    }


# ---------- data access ----------

def user_data(conn, uid):
    s = conn.execute("SELECT program, total_credits, truncate, target FROM settings WHERE user_id=?", (uid,)).fetchone()
    areas = [dict(r) for r in conn.execute(
        "SELECT id, name, required_credits, sort FROM areas WHERE user_id=? ORDER BY sort, id", (uid,))]
    courses = [dict(r) for r in conn.execute(
        "SELECT id, area_id, name, semester, credits, status, graded, grade, exam, note, sort "
        "FROM courses WHERE user_id=? ORDER BY sort, id", (uid,))]
    for c in courses:
        c["graded"] = bool(c["graded"])
    settings = dict(s) if s else {"program": "My master", "total_credits": 120, "truncate": 1, "target": None}
    settings["truncate"] = bool(settings["truncate"])
    return {"settings": settings, "areas": areas, "courses": courses}


def export_data(conn, uid):
    d = user_data(conn, uid)
    areas = []
    for a in d["areas"]:
        cs = [{k: c[k] for k in ("name", "semester", "credits", "status", "graded", "grade", "exam", "note")}
              for c in d["courses"] if c["area_id"] == a["id"]]
        areas.append({"name": a["name"], "required_credits": a["required_credits"], "courses": cs})
    return {"format": "masternote-1", "settings": d["settings"], "areas": areas}


def import_data(conn, uid, payload):
    if not isinstance(payload, dict) or not isinstance(payload.get("areas"), list):
        raise ApiError(400, "Not a masterNote export file")
    areas = [(clean_area(a), [clean_course(c) for c in (a.get("courses") or [])]) for a in payload["areas"]]
    conn.execute("DELETE FROM areas WHERE user_id=?", (uid,))
    if isinstance(payload.get("settings"), dict):
        save_settings(conn, uid, payload["settings"])
    for i, (a, cs) in enumerate(areas):
        aid = conn.execute("INSERT INTO areas (user_id, name, required_credits, sort) VALUES (?,?,?,?)",
                           (uid, a["name"], a["required_credits"], i)).lastrowid
        for j, c in enumerate(cs):
            conn.execute(
                "INSERT INTO courses (user_id, area_id, name, semester, credits, status, graded, grade, exam, note, sort) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (uid, aid, c["name"], c["semester"], c["credits"], c["status"], c["graded"], c["grade"],
                 c["exam"], c["note"], j))


def save_settings(conn, uid, body):
    cur = user_data(conn, uid)["settings"]
    program = _text(body.get("program", cur["program"]), "program", 100) or "My master"
    total = _num(body.get("total_credits", cur["total_credits"]), "total credits", 1, 1000)
    trunc = 1 if bool(body.get("truncate", cur["truncate"])) else 0
    target = _num(body.get("target", cur["target"]), "target", 1.0, 4.0, allow_none=True)
    conn.execute(
        "INSERT INTO settings (user_id, program, total_credits, truncate, target) VALUES (?,?,?,?,?) "
        "ON CONFLICT(user_id) DO UPDATE SET program=excluded.program, total_credits=excluded.total_credits, "
        "truncate=excluded.truncate, target=excluded.target",
        (uid, program, total, trunc, target))


def own(conn, table, rid, uid):
    row = conn.execute(f"SELECT id FROM {table} WHERE id=? AND user_id=?", (rid, uid)).fetchone()
    if not row:
        raise ApiError(404, "Not found")


# ---------- HTTP ----------

class Handler(BaseHTTPRequestHandler):
    server_version = "masterNote/1.0"

    def log_message(self, fmt, *args):
        if os.environ.get("QUIET") != "1":
            super().log_message(fmt, *args)

    # -- plumbing --
    def send_json(self, status, obj, extra_headers=None):
        body = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra_headers or []):
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def read_json(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length > 2_000_000:
            raise ApiError(413, "Request too large")
        raw = self.rfile.read(length) if length else b"{}"
        try:
            return json.loads(raw or b"{}")
        except json.JSONDecodeError:
            raise ApiError(400, "Invalid JSON")

    def session_token(self):
        c = cookies.SimpleCookie(self.headers.get("Cookie") or "")
        return c["mn_session"].value if "mn_session" in c else None

    def current_user(self, conn):
        tok = self.session_token()
        if not tok:
            return None
        row = conn.execute(
            "SELECT u.id, u.username FROM sessions s JOIN users u ON u.id = s.user_id "
            "WHERE s.token_hash=? AND s.expires_at>?", (token_hash(tok), int(time.time()))).fetchone()
        return dict(row) if row else None

    def cookie_header(self, token, max_age):
        parts = [f"mn_session={token}", "Path=/", "HttpOnly", "SameSite=Lax", f"Max-Age={max_age}"]
        if SECURE_COOKIE:
            parts.append("Secure")
        return ("Set-Cookie", "; ".join(parts))

    def start_session(self, conn, uid):
        tok = secrets.token_urlsafe(32)
        conn.execute("DELETE FROM sessions WHERE expires_at<?", (int(time.time()),))
        conn.execute("INSERT INTO sessions (token_hash, user_id, expires_at) VALUES (?,?,?)",
                     (token_hash(tok), uid, int(time.time()) + SESSION_DAYS * 86400))
        return self.cookie_header(tok, SESSION_DAYS * 86400)

    # -- static --
    def serve_static(self, path):
        if path in ("", "/"):
            path = "/index.html"
        target = (STATIC_DIR / path.lstrip("/")).resolve()
        if STATIC_DIR not in target.parents or not target.is_file():
            target = STATIC_DIR / "index.html"
        ctype = {".html": "text/html", ".js": "application/javascript", ".css": "text/css",
                 ".svg": "image/svg+xml", ".json": "application/json", ".png": "image/png",
                 ".webmanifest": "application/manifest+json"}.get(target.suffix, "application/octet-stream")
        data = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", ctype + ("; charset=utf-8" if ctype.startswith(("text", "application/j")) else ""))
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(data)

    # -- dispatch --
    def do_GET(self):
        if self.path.startswith("/api/"):
            return self.api("GET")
        self.serve_static(self.path.split("?")[0])

    def do_POST(self):
        self.api("POST")

    def do_PUT(self):
        self.api("PUT")

    def do_DELETE(self):
        self.api("DELETE")

    def api(self, method):
        path = self.path.split("?")[0].rstrip("/")
        try:
            with db() as conn:
                self.route(conn, method, path)
        except ApiError as e:
            self.send_json(e.status, {"error": e.message})
        except Exception as e:  # pragma: no cover
            self.log_error("error: %r", e)
            self.send_json(500, {"error": "Server error"})

    def route(self, conn, method, path):
        # --- public ---
        if path == "/api/config" and method == "GET":
            return self.send_json(200, {"registration": ALLOW_REGISTRATION, "invite": bool(INVITE_CODE)})

        if path == "/api/register" and method == "POST":
            if not ALLOW_REGISTRATION:
                raise ApiError(403, "Registration is closed")
            b = self.read_json()
            if INVITE_CODE and not hmac.compare_digest(str(b.get("invite", "")).strip(), INVITE_CODE):
                raise ApiError(403, "Wrong invite code")
            username = str(b.get("username", "")).strip()
            password = str(b.get("password", ""))
            if not re.fullmatch(r"[A-Za-z0-9_.\-]{2,32}", username):
                raise ApiError(400, "Username: 2–32 letters, digits, . _ -")
            if len(password) < 6:
                raise ApiError(400, "Password must be at least 6 characters")
            if conn.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone():
                raise ApiError(409, "Username already taken")
            h, salt = hash_pw(password)
            uid = conn.execute("INSERT INTO users (username, pw_hash, pw_salt, created_at) VALUES (?,?,?,?)",
                               (username, h, salt, int(time.time()))).lastrowid
            save_settings(conn, uid, {})
            return self.send_json(201, {"username": username}, [self.start_session(conn, uid)])

        if path == "/api/login" and method == "POST":
            b = self.read_json()
            row = conn.execute("SELECT id, username, pw_hash, pw_salt FROM users WHERE username=?",
                               (str(b.get("username", "")).strip(),)).fetchone()
            ok = False
            if row:
                h, _ = hash_pw(str(b.get("password", "")), row["pw_salt"])
                ok = hmac.compare_digest(h, row["pw_hash"])
            else:
                hash_pw("dummy-password")  # keep timing similar
            if not ok:
                raise ApiError(401, "Wrong username or password")
            return self.send_json(200, {"username": row["username"]}, [self.start_session(conn, row["id"])])

        if path == "/api/logout" and method == "POST":
            tok = self.session_token()
            if tok:
                conn.execute("DELETE FROM sessions WHERE token_hash=?", (token_hash(tok),))
            return self.send_json(200, {"ok": True}, [self.cookie_header("", 0)])

        # --- authenticated ---
        user = self.current_user(conn)
        if not user:
            raise ApiError(401, "Not logged in")
        uid = user["id"]

        if path == "/api/me" and method == "GET":
            return self.send_json(200, {"username": user["username"]})

        if path == "/api/data" and method == "GET":
            return self.send_json(200, user_data(conn, uid))

        if path == "/api/settings" and method == "PUT":
            save_settings(conn, uid, self.read_json())
            return self.send_json(200, user_data(conn, uid))

        if path == "/api/password" and method == "POST":
            b = self.read_json()
            row = conn.execute("SELECT pw_hash, pw_salt FROM users WHERE id=?", (uid,)).fetchone()
            h, _ = hash_pw(str(b.get("old", "")), row["pw_salt"])
            if not hmac.compare_digest(h, row["pw_hash"]):
                raise ApiError(403, "Current password is wrong")
            new = str(b.get("new", ""))
            if len(new) < 6:
                raise ApiError(400, "Password must be at least 6 characters")
            h, salt = hash_pw(new)
            conn.execute("UPDATE users SET pw_hash=?, pw_salt=? WHERE id=?", (h, salt, uid))
            return self.send_json(200, {"ok": True})

        if path == "/api/export" and method == "GET":
            return self.send_json(200, export_data(conn, uid), [
                ("Content-Disposition", f'attachment; filename="masternote-{user["username"]}.json"')])

        if path == "/api/import" and method == "POST":
            import_data(conn, uid, self.read_json())
            return self.send_json(200, user_data(conn, uid))

        if path == "/api/areas" and method == "POST":
            a = clean_area(self.read_json())
            sort = conn.execute("SELECT COALESCE(MAX(sort),-1)+1 FROM areas WHERE user_id=?", (uid,)).fetchone()[0]
            conn.execute("INSERT INTO areas (user_id, name, required_credits, sort) VALUES (?,?,?,?)",
                         (uid, a["name"], a["required_credits"], sort))
            return self.send_json(201, user_data(conn, uid))

        m = re.fullmatch(r"/api/areas/(\d+)", path)
        if m:
            aid = int(m.group(1))
            own(conn, "areas", aid, uid)
            if method == "PUT":
                b = self.read_json()
                if "move" in b:  # reorder: -1 up, +1 down
                    ids = [r[0] for r in conn.execute("SELECT id FROM areas WHERE user_id=? ORDER BY sort, id", (uid,))]
                    i = ids.index(aid)
                    j = max(0, min(len(ids) - 1, i + (1 if b["move"] > 0 else -1)))
                    ids[i], ids[j] = ids[j], ids[i]
                    for k, x in enumerate(ids):
                        conn.execute("UPDATE areas SET sort=? WHERE id=?", (k, x))
                else:
                    a = clean_area(b)
                    conn.execute("UPDATE areas SET name=?, required_credits=? WHERE id=?",
                                 (a["name"], a["required_credits"], aid))
            elif method == "DELETE":
                conn.execute("DELETE FROM areas WHERE id=?", (aid,))
            else:
                raise ApiError(405, "Method not allowed")
            return self.send_json(200, user_data(conn, uid))

        if path == "/api/courses" and method == "POST":
            b = self.read_json()
            aid = int(_num(b.get("area_id"), "area"))
            own(conn, "areas", aid, uid)
            c = clean_course(b)
            sort = conn.execute("SELECT COALESCE(MAX(sort),-1)+1 FROM courses WHERE area_id=?", (aid,)).fetchone()[0]
            conn.execute(
                "INSERT INTO courses (user_id, area_id, name, semester, credits, status, graded, grade, exam, note, sort) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (uid, aid, c["name"], c["semester"], c["credits"], c["status"], c["graded"], c["grade"],
                 c["exam"], c["note"], sort))
            return self.send_json(201, user_data(conn, uid))

        m = re.fullmatch(r"/api/courses/(\d+)", path)
        if m:
            cid = int(m.group(1))
            own(conn, "courses", cid, uid)
            if method == "PUT":
                b = self.read_json()
                c = clean_course(b)
                aid = b.get("area_id")
                if aid is not None:
                    aid = int(aid)
                    own(conn, "areas", aid, uid)
                    conn.execute("UPDATE courses SET area_id=? WHERE id=?", (aid, cid))
                conn.execute(
                    "UPDATE courses SET name=?, semester=?, credits=?, status=?, graded=?, grade=?, exam=?, note=? "
                    "WHERE id=?",
                    (c["name"], c["semester"], c["credits"], c["status"], c["graded"], c["grade"],
                     c["exam"], c["note"], cid))
            elif method == "DELETE":
                conn.execute("DELETE FROM courses WHERE id=?", (cid,))
            else:
                raise ApiError(405, "Method not allowed")
            return self.send_json(200, user_data(conn, uid))

        raise ApiError(404, "Not found")


def main():
    init_db()
    srv = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    print(f"masterNote listening on :{PORT} (data: {DB_PATH}, registration: {ALLOW_REGISTRATION}, "
          f"invite code: {'yes' if INVITE_CODE else 'no'})", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
