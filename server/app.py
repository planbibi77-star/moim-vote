"""moim-vote API — 외부 공개 참석/미참석 투표 (Render Free Web Service).

- 저장소: SQLite (기본 /tmp/moim_vote.db — Render 무료 인스턴스의 임시 디스크)
- 라우트:
    GET  /healthz                     -> {"ok": true}
    GET  /api/polls/<poll_id>         -> 일정 정보 + yes/no 명단 + 인원수
    POST /api/polls                   -> 투표 생성 (poll_id 반환)
    POST /api/polls/<poll_id>/vote    -> {name, status} upsert 후 최신 현황 반환
"""
import os
import re
import secrets
import sqlite3
import string
from datetime import datetime, timezone

from flask import Flask, jsonify, request
from flask_cors import CORS

DB_PATH = os.environ.get("MOIM_VOTE_DB", "/tmp/moim_vote.db")

app = Flask(__name__)
CORS(app)

_ID_ALPHABET = string.ascii_lowercase + string.digits
_ID_LEN = 8
MAX_NAME_LEN = 30
MAX_VOTES_PER_POLL = 300


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _connect():
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    return conn


def _init_db():
    parent = os.path.dirname(os.path.abspath(DB_PATH))
    if parent:
        os.makedirs(parent, exist_ok=True)
    conn = _connect()
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS polls (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                date TEXT NOT NULL DEFAULT '',
                place TEXT NOT NULL DEFAULT '',
                map_url TEXT NOT NULL DEFAULT '',
                group_name TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS votes (
                poll_id TEXT NOT NULL,
                name TEXT NOT NULL,
                status TEXT NOT NULL CHECK (status IN ('yes', 'no')),
                updated_at TEXT NOT NULL,
                PRIMARY KEY (poll_id, name)
            );
            CREATE INDEX IF NOT EXISTS idx_votes_poll ON votes (poll_id);
            """
        )
        conn.commit()
    finally:
        conn.close()


def _ensure_db():
    if not os.path.exists(DB_PATH):
        _init_db()


def _clean(value, limit):
    """공백 정리 후 길이 제한. 모든 값은 문자열로만 다룬다."""
    if value is None:
        return ""
    text = " ".join(str(value).split())
    return text[:limit]


def _poll_state(conn, poll_id):
    row = conn.execute("SELECT * FROM polls WHERE id = ?", (poll_id,)).fetchone()
    if row is None:
        return None
    votes = conn.execute(
        "SELECT name, status FROM votes WHERE poll_id = ? ORDER BY updated_at, name",
        (poll_id,),
    ).fetchall()
    yes = [v["name"] for v in votes if v["status"] == "yes"]
    no = [v["name"] for v in votes if v["status"] == "no"]
    return {
        "id": row["id"],
        "pollId": row["id"],
        "title": row["title"],
        "date": row["date"],
        "place": row["place"],
        "mapUrl": row["map_url"],
        "groupName": row["group_name"],
        "yes": yes,
        "no": no,
        "yesCount": len(yes),
        "noCount": len(no),
        "totalCount": len(yes) + len(no),
    }


@app.after_request
def _no_store(resp):
    if request.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-store"
    return resp


@app.get("/")
def home():
    return jsonify(ok=True, service="moim-vote-api")


@app.get("/healthz")
def healthz():
    return jsonify(ok=True)


@app.post("/api/polls")
def create_poll():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        data = {}

    title = _clean(data.get("title"), 120)
    if not title:
        return jsonify(ok=False, error="title_required"), 400

    date = _clean(data.get("date"), 60)
    place = _clean(data.get("place"), 120)
    group_name = _clean(data.get("groupName"), 80)
    map_url = _clean(data.get("mapUrl"), 500)
    if map_url and not re.match(r"^https?://", map_url, re.IGNORECASE):
        map_url = ""

    _ensure_db()
    conn = _connect()
    try:
        poll_id = None
        for _ in range(10):
            candidate = "".join(secrets.choice(_ID_ALPHABET) for _ in range(_ID_LEN))
            try:
                conn.execute(
                    "INSERT INTO polls (id, title, date, place, map_url, group_name, created_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (candidate, title, date, place, map_url, group_name, _now()),
                )
                conn.commit()
                poll_id = candidate
                break
            except sqlite3.IntegrityError:
                continue
        if poll_id is None:
            return jsonify(ok=False, error="id_generation_failed"), 500
        state = _poll_state(conn, poll_id)
    finally:
        conn.close()

    return jsonify(ok=True, pollId=poll_id, poll_id=poll_id, poll=state), 201


@app.get("/api/polls/<poll_id>")
def get_poll(poll_id):
    poll_id = str(poll_id or "").strip()[:64]
    _ensure_db()
    conn = _connect()
    try:
        state = _poll_state(conn, poll_id)
    finally:
        conn.close()
    if state is None:
        return jsonify(ok=False, error="poll_not_found"), 404
    return jsonify(ok=True, **state)


@app.post("/api/polls/<poll_id>/vote")
def vote(poll_id):
    poll_id = str(poll_id or "").strip()[:64]
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        data = {}

    name = _clean(data.get("name"), MAX_NAME_LEN)
    status = str(data.get("status") or "").strip().lower()

    if not name:
        return jsonify(ok=False, error="name_required"), 400
    if status not in ("yes", "no"):
        return jsonify(ok=False, error="status_must_be_yes_or_no"), 400

    _ensure_db()
    conn = _connect()
    try:
        exists = conn.execute("SELECT id FROM polls WHERE id = ?", (poll_id,)).fetchone()
        if exists is None:
            return jsonify(ok=False, error="poll_not_found"), 404

        prev = conn.execute(
            "SELECT status FROM votes WHERE poll_id = ? AND name = ?",
            (poll_id, name),
        ).fetchone()

        if prev is None:
            total = conn.execute(
                "SELECT COUNT(*) AS c FROM votes WHERE poll_id = ?", (poll_id,)
            ).fetchone()["c"]
            if total >= MAX_VOTES_PER_POLL:
                return jsonify(ok=False, error="too_many_votes"), 400

        conn.execute(
            "INSERT INTO votes (poll_id, name, status, updated_at) VALUES (?, ?, ?, ?)"
            " ON CONFLICT(poll_id, name) DO UPDATE SET status = excluded.status, updated_at = excluded.updated_at",
            (poll_id, name, status, _now()),
        )
        conn.commit()

        changed = prev is None or prev["status"] != status
        state = _poll_state(conn, poll_id)
    finally:
        conn.close()

    return jsonify(ok=True, changed=changed, yourName=name, yourStatus=status, **state)


@app.errorhandler(404)
def _not_found(_e):
    return jsonify(ok=False, error="not_found"), 404


@app.errorhandler(405)
def _method_not_allowed(_e):
    return jsonify(ok=False, error="method_not_allowed"), 405


@app.errorhandler(500)
def _server_error(_e):
    return jsonify(ok=False, error="server_error"), 500


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "5000")))
