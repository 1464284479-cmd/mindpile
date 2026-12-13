# -*- coding: utf-8 -*-
"""SQLite persistence for demo accounts, sessions, and cognitive events."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import time
import re
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable


BASE_DIR = Path(__file__).resolve().parent
DEFAULT_DB = BASE_DIR / "cognitive_studio.db"
SESSION_DAYS = 30
PBKDF2_ITERATIONS = 260_000


def db_path() -> Path:
    return Path(os.environ.get("COGNITIVE_DB", str(DEFAULT_DB))).resolve()


@contextmanager
def connect():
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA foreign_keys=ON")
    try:
        yield connection
        connection.commit()
    finally:
        connection.close()


def init_db() -> None:
    with connect() as connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                salt TEXT NOT NULL,
                display_name TEXT NOT NULL DEFAULT '',
                profession TEXT NOT NULL DEFAULT '',
                industry TEXT NOT NULL DEFAULT '',
                career_stage TEXT NOT NULL DEFAULT '',
                focus_goal TEXT NOT NULL DEFAULT '',
                avatar_data TEXT NOT NULL DEFAULT '',
                preferences_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS auth_sessions (
                token_hash TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                expires_at INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS cognitive_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                client_id TEXT NOT NULL,
                module TEXT NOT NULL,
                event_type TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
                UNIQUE (user_id, client_id)
            );

            CREATE INDEX IF NOT EXISTS idx_events_user_time
            ON cognitive_events(user_id, created_at DESC);

            CREATE INDEX IF NOT EXISTS idx_sessions_expiry
            ON auth_sessions(expires_at);

            CREATE TABLE IF NOT EXISTS user_memory (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                kind TEXT NOT NULL,
                module TEXT NOT NULL,
                memory_key TEXT NOT NULL,
                content TEXT NOT NULL,
                strength REAL NOT NULL DEFAULT 0,
                last_seen TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
                UNIQUE (user_id, kind, module, memory_key)
            );

            CREATE INDEX IF NOT EXISTS idx_memory_user_strength
            ON user_memory(user_id, strength DESC, last_seen DESC);

            CREATE TABLE IF NOT EXISTS memory_records (
                id TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                kind TEXT NOT NULL,
                module TEXT NOT NULL,
                title TEXT NOT NULL,
                content TEXT NOT NULL,
                category TEXT NOT NULL DEFAULT 'profile',
                subject TEXT NOT NULL DEFAULT 'self',
                source_type TEXT NOT NULL DEFAULT 'user',
                source_id TEXT NOT NULL DEFAULT '',
                confidence REAL NOT NULL DEFAULT 0.8,
                importance REAL NOT NULL DEFAULT 0.6,
                practice_scope INTEGER NOT NULL DEFAULT 1,
                sensitivity TEXT NOT NULL DEFAULT 'normal',
                learned_weight REAL NOT NULL DEFAULT 1.0,
                access_count INTEGER NOT NULL DEFAULT 0,
                helpful_count INTEGER NOT NULL DEFAULT 0,
                unhelpful_count INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'active',
                created_at TEXT NOT NULL,
                last_used TEXT NOT NULL,
                resolved_at TEXT NOT NULL DEFAULT '',
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_memory_records_user
            ON memory_records(user_id, status, learned_weight DESC, last_used DESC);

            CREATE TABLE IF NOT EXISTS memory_changes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                memory_id TEXT NOT NULL,
                change_type TEXT NOT NULL,
                before_json TEXT NOT NULL DEFAULT '{}',
                after_json TEXT NOT NULL DEFAULT '{}',
                source_type TEXT NOT NULL DEFAULT '',
                source_id TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_memory_changes_user
            ON memory_changes(user_id, created_at DESC);

            CREATE TABLE IF NOT EXISTS assistant_threads (
                id TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                title TEXT NOT NULL DEFAULT '',
                kind TEXT NOT NULL DEFAULT 'general',
                project_key TEXT NOT NULL DEFAULT '',
                project_label TEXT NOT NULL DEFAULT '',
                summary TEXT NOT NULL DEFAULT '',
                pinned INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'active',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                last_message_at TEXT NOT NULL DEFAULT '',
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_assistant_threads_user_activity
            ON assistant_threads(user_id, status, pinned DESC, last_message_at DESC);

            CREATE TABLE IF NOT EXISTS assistant_messages (
                id TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                thread_id TEXT NOT NULL DEFAULT '',
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                intent TEXT NOT NULL DEFAULT '',
                memory_ids_json TEXT NOT NULL DEFAULT '[]',
                action_json TEXT NOT NULL DEFAULT '{}',
                token_estimate INTEGER NOT NULL DEFAULT 0,
                tokens_saved INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_assistant_messages_user
            ON assistant_messages(user_id, created_at DESC);

            CREATE TABLE IF NOT EXISTS assistant_feedback (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                message_id TEXT NOT NULL,
                memory_ids_json TEXT NOT NULL DEFAULT '[]',
                rating TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_assistant_feedback_user
            ON assistant_feedback(user_id, created_at DESC);

            CREATE TABLE IF NOT EXISTS memory_weights (
                user_id INTEGER NOT NULL,
                memory_key TEXT NOT NULL,
                module TEXT NOT NULL DEFAULT 'all',
                learned_weight REAL NOT NULL DEFAULT 1.0,
                update_count INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (user_id, memory_key),
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS proactive_feedback (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                insight_key TEXT NOT NULL,
                category TEXT NOT NULL,
                action TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_proactive_feedback_user_time
            ON proactive_feedback(user_id, created_at DESC);

            CREATE TABLE IF NOT EXISTS practice_sessions (
                sid TEXT PRIMARY KEY,
                user_id INTEGER,
                track TEXT NOT NULL,
                mode TEXT NOT NULL,
                scenario_json TEXT NOT NULL DEFAULT '{}',
                memory_ids_json TEXT NOT NULL DEFAULT '[]',
                summary_json TEXT NOT NULL DEFAULT '{}',
                status TEXT NOT NULL DEFAULT 'active',
                started_at TEXT NOT NULL,
                finished_at TEXT NOT NULL DEFAULT '',
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_practice_sessions_user
            ON practice_sessions(user_id, started_at DESC);

            CREATE TABLE IF NOT EXISTS practice_turns (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                user_id INTEGER,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                evaluation_json TEXT NOT NULL DEFAULT '{}',
                memory_ids_json TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL,
                FOREIGN KEY (session_id) REFERENCES practice_sessions(sid) ON DELETE CASCADE,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_practice_turns_session
            ON practice_turns(session_id, id);

            CREATE TABLE IF NOT EXISTS data_analyses (
                id TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                dataset_id TEXT NOT NULL,
                dataset_name TEXT NOT NULL,
                title TEXT NOT NULL,
                alias TEXT NOT NULL DEFAULT '',
                question TEXT NOT NULL,
                chart_type TEXT NOT NULL,
                method TEXT NOT NULL DEFAULT '',
                summary TEXT NOT NULL,
                insights_json TEXT NOT NULL DEFAULT '[]',
                quality_json TEXT NOT NULL DEFAULT '{}',
                spec_json TEXT NOT NULL DEFAULT '{}',
                snapshot_json TEXT NOT NULL DEFAULT '{}',
                memory_id TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'active',
                created_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_data_analyses_user_time
            ON data_analyses(user_id, created_at DESC);
            """
        )
        existing = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(users)").fetchall()
        }
        migrations = {
            "display_name": "ALTER TABLE users ADD COLUMN display_name TEXT NOT NULL DEFAULT ''",
            "profession": "ALTER TABLE users ADD COLUMN profession TEXT NOT NULL DEFAULT ''",
            "industry": "ALTER TABLE users ADD COLUMN industry TEXT NOT NULL DEFAULT ''",
            "career_stage": "ALTER TABLE users ADD COLUMN career_stage TEXT NOT NULL DEFAULT ''",
            "focus_goal": "ALTER TABLE users ADD COLUMN focus_goal TEXT NOT NULL DEFAULT ''",
            "avatar_data": "ALTER TABLE users ADD COLUMN avatar_data TEXT NOT NULL DEFAULT ''",
            "preferences_json": "ALTER TABLE users ADD COLUMN preferences_json TEXT NOT NULL DEFAULT '{}'",
        }
        for column, sql in migrations.items():
            if column not in existing:
                connection.execute(sql)
        assistant_columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(assistant_messages)").fetchall()
        }
        if "tokens_saved" not in assistant_columns:
            connection.execute(
                "ALTER TABLE assistant_messages ADD COLUMN tokens_saved INTEGER NOT NULL DEFAULT 0"
            )
        if "thread_id" not in assistant_columns:
            connection.execute(
                "ALTER TABLE assistant_messages ADD COLUMN thread_id TEXT NOT NULL DEFAULT ''"
            )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_assistant_messages_thread "
            "ON assistant_messages(user_id, thread_id, created_at DESC)"
        )
        legacy_threads = connection.execute(
            """
            SELECT user_id, MIN(created_at) AS created_at, MAX(created_at) AS last_message_at
            FROM assistant_messages
            WHERE thread_id = ''
            GROUP BY user_id
            """
        ).fetchall()
        for row in legacy_threads:
            thread_id = f"thread_main_{int(row['user_id'])}"
            connection.execute(
                """
                INSERT OR IGNORE INTO assistant_threads(
                    id, user_id, title, kind, project_key, project_label,
                    summary, pinned, status, created_at, updated_at, last_message_at
                ) VALUES (?, ?, '主对话', 'general', '', '', '', 1, 'active', ?, ?, ?)
                """,
                (
                    thread_id,
                    int(row["user_id"]),
                    row["created_at"] or _utc_now(),
                    row["last_message_at"] or _utc_now(),
                    row["last_message_at"] or "",
                ),
            )
            connection.execute(
                """
                UPDATE assistant_messages
                SET thread_id = ?
                WHERE user_id = ? AND thread_id = ''
                """,
                (thread_id, int(row["user_id"])),
            )
        memory_columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(memory_records)").fetchall()
        }
        memory_migrations = {
            "category": "ALTER TABLE memory_records ADD COLUMN category TEXT NOT NULL DEFAULT 'profile'",
            "subject": "ALTER TABLE memory_records ADD COLUMN subject TEXT NOT NULL DEFAULT 'self'",
            "practice_scope": "ALTER TABLE memory_records ADD COLUMN practice_scope INTEGER NOT NULL DEFAULT 1",
            "sensitivity": "ALTER TABLE memory_records ADD COLUMN sensitivity TEXT NOT NULL DEFAULT 'normal'",
            "resolved_at": "ALTER TABLE memory_records ADD COLUMN resolved_at TEXT NOT NULL DEFAULT ''",
        }
        for column, sql in memory_migrations.items():
            if column not in memory_columns:
                connection.execute(sql)
        connection.execute(
            """
            UPDATE memory_records
            SET category = CASE kind
                WHEN 'preference' THEN 'preference'
                WHEN 'relationship' THEN 'relationship'
                WHEN 'emotion' THEN 'state'
                WHEN 'event' THEN 'event'
                WHEN 'practice' THEN 'growth'
                ELSE category
            END
            WHERE category = 'profile'
              AND kind IN ('preference', 'relationship', 'emotion', 'event', 'practice')
            """
        )
        category_rules = (
            (
                "goal",
                ("论文", "实验", "研究项目", "课题", "求职", "面试", "项目", "目标", "计划", "截止"),
            ),
            (
                "preference",
                ("偏好", "喜欢", "习惯", "更愿意", "回答风格", "沟通方式"),
            ),
            (
                "relationship",
                ("伴侣", "男朋友", "女朋友", "家人", "朋友", "导师", "同事", "关系", "吵架"),
            ),
            (
                "state",
                ("难过", "焦虑", "压力", "疲惫", "委屈", "生气", "失望", "孤独"),
            ),
            (
                "event",
                ("昨天", "今天", "刚才", "最近", "上周", "见了", "聊了", "收到", "发生"),
            ),
        )
        for category, keywords in category_rules:
            where = " OR ".join("content LIKE ?" for _ in keywords)
            connection.execute(
                f"UPDATE memory_records SET category = ? WHERE category = 'profile' AND ({where})",
                (category, *(f"%{keyword}%" for keyword in keywords)),
            )
        connection.execute(
            "UPDATE memory_records SET category = 'research' WHERE kind LIKE 'research_%'"
        )
        connection.execute(
            "UPDATE memory_records SET category = 'data' WHERE kind = 'data_analysis'"
        )


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _hash_password(password: str, salt_hex: str) -> str:
    return hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        bytes.fromhex(salt_hex),
        PBKDF2_ITERATIONS,
    ).hex()


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _normalize_username(username: str) -> str:
    value = username.strip().lower()
    if not (3 <= len(value) <= 32):
        raise ValueError("用户名需要 3-32 个字符")
    if not all(ch.isalnum() or ch in "._-" for ch in value):
        raise ValueError("用户名只能包含字母、数字、点、下划线或连字符")
    return value


def _clean_avatar(value: Any) -> str:
    avatar = str(value or "")
    if not avatar:
        return ""
    if not re.match(r"^data:image/(?:png|jpeg|jpg|webp);base64,", avatar, re.I):
        raise ValueError("头像格式无效")
    if len(avatar) > 420_000:
        raise ValueError("头像文件过大")
    return avatar


def _clean_preferences(value: Any) -> dict[str, str]:
    if not isinstance(value, dict):
        return {}
    allowed = {
        "practice_track",
        "research_focus",
        "data_focus",
        "memory_style",
        "interests",
        "preferred_chart",
        "response_style",
        "explanation_depth",
        "proactivity",
    }
    return {
        key: str(value.get(key, "")).strip()[:120]
        for key in allowed
        if str(value.get(key, "")).strip()
    }


def _decode_preferences(value: Any) -> dict[str, str]:
    if isinstance(value, dict):
        return _clean_preferences(value)
    try:
        parsed = json.loads(str(value or "{}"))
    except json.JSONDecodeError:
        parsed = {}
    return _clean_preferences(parsed)


def register_user(
    username: str,
    password: str,
    profile: dict[str, Any] | None = None,
) -> tuple[int, str]:
    normalized = _normalize_username(username)
    if len(password) < 8:
        raise ValueError("密码至少需要 8 个字符")
    profile = profile or {}
    display_name = str(profile.get("display_name", "")).strip()[:40]
    profession = str(profile.get("profession", "")).strip()[:60]
    industry = str(profile.get("industry", "")).strip()[:60]
    career_stage = str(profile.get("career_stage", "")).strip()[:40]
    focus_goal = str(profile.get("focus_goal", "")).strip()[:100]
    avatar_data = _clean_avatar(profile.get("avatar_data", ""))
    preferences_json = json.dumps(
        _clean_preferences(profile.get("preferences", {})),
        ensure_ascii=False,
    )
    salt = secrets.token_hex(16)
    password_hash = _hash_password(password, salt)
    with connect() as connection:
        try:
            cursor = connection.execute(
                """
                INSERT INTO users(
                    username, password_hash, salt, display_name, profession,
                    industry, career_stage, focus_goal, avatar_data,
                    preferences_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    normalized,
                    password_hash,
                    salt,
                    display_name,
                    profession,
                    industry,
                    career_stage,
                    focus_goal,
                    avatar_data,
                    preferences_json,
                    _utc_now(),
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise ValueError("该用户名已存在") from exc
        user_id = int(cursor.lastrowid)
    return user_id, create_session(user_id)


def authenticate(username: str, password: str) -> tuple[int, str] | None:
    normalized = username.strip().lower()
    with connect() as connection:
        row = connection.execute(
            "SELECT id, password_hash, salt FROM users WHERE username = ?",
            (normalized,),
        ).fetchone()
    if not row:
        return None
    candidate = _hash_password(password, row["salt"])
    if not hmac.compare_digest(candidate, row["password_hash"]):
        return None
    user_id = int(row["id"])
    return user_id, create_session(user_id)


def create_session(user_id: int) -> str:
    token = secrets.token_urlsafe(36)
    expires_at = int(time.time()) + SESSION_DAYS * 24 * 3600
    with connect() as connection:
        connection.execute(
            "INSERT INTO auth_sessions(token_hash, user_id, expires_at, created_at) VALUES (?, ?, ?, ?)",
            (_token_hash(token), user_id, expires_at, _utc_now()),
        )
        connection.execute("DELETE FROM auth_sessions WHERE expires_at < ?", (int(time.time()),))
    return token


def revoke_session(token: str) -> None:
    if not token:
        return
    with connect() as connection:
        connection.execute("DELETE FROM auth_sessions WHERE token_hash = ?", (_token_hash(token),))


def resolve_session(token: str) -> dict[str, Any] | None:
    if not token:
        return None
    with connect() as connection:
        row = connection.execute(
            """
            SELECT u.id, u.username, u.display_name, u.profession, u.industry,
                   u.career_stage, u.focus_goal, u.avatar_data,
                   u.preferences_json, u.created_at, s.expires_at
            FROM auth_sessions s
            JOIN users u ON u.id = s.user_id
            WHERE s.token_hash = ? AND s.expires_at > ?
            """,
            (_token_hash(token), int(time.time())),
        ).fetchone()
    if not row:
        return None
    return {
        "id": int(row["id"]),
        "username": row["username"],
        "display_name": row["display_name"],
        "profession": row["profession"],
        "industry": row["industry"],
        "career_stage": row["career_stage"],
        "focus_goal": row["focus_goal"],
        "avatar_data": row["avatar_data"],
        "preferences": _decode_preferences(row["preferences_json"]),
        "created_at": row["created_at"],
    }


def update_profile(user_id: int, profile: dict[str, Any]) -> dict[str, Any] | None:
    with connect() as connection:
        existing = connection.execute(
            """
            SELECT display_name, profession, industry, career_stage,
                   focus_goal, avatar_data, preferences_json
            FROM users WHERE id = ?
            """,
            (user_id,),
        ).fetchone()
        if not existing:
            return None
        fields = {
            "display_name": str(
                profile.get("display_name", existing["display_name"])
            ).strip()[:40],
            "profession": str(
                profile.get("profession", existing["profession"])
            ).strip()[:60],
            "industry": str(
                profile.get("industry", existing["industry"])
            ).strip()[:60],
            "career_stage": str(
                profile.get("career_stage", existing["career_stage"])
            ).strip()[:40],
            "focus_goal": str(
                profile.get("focus_goal", existing["focus_goal"])
            ).strip()[:100],
            "avatar_data": _clean_avatar(
                profile.get("avatar_data", existing["avatar_data"])
            ),
            "preferences": _clean_preferences(
                profile.get(
                    "preferences",
                    _decode_preferences(existing["preferences_json"]),
                )
            ),
        }
        connection.execute(
            """
            UPDATE users
            SET display_name = ?, profession = ?, industry = ?,
                career_stage = ?, focus_goal = ?, avatar_data = ?,
                preferences_json = ?
            WHERE id = ?
            """,
            (
                fields["display_name"],
                fields["profession"],
                fields["industry"],
                fields["career_stage"],
                fields["focus_goal"],
                fields["avatar_data"],
                json.dumps(fields["preferences"], ensure_ascii=False),
                user_id,
            ),
        )
        row = connection.execute(
            """
            SELECT id, username, display_name, profession, industry,
                   career_stage, focus_goal, avatar_data, preferences_json,
                   created_at
            FROM users WHERE id = ?
            """,
            (user_id,),
        ).fetchone()
    if not row:
        return None
    result = dict(row)
    result["preferences"] = _decode_preferences(result.pop("preferences_json", "{}"))
    return result


def _clean_event(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    client_id = str(raw.get("id") or "").strip()
    module = str(raw.get("module") or "").strip()
    event_type = str(raw.get("type") or "").strip()
    if not client_id or not module or not event_type:
        return None
    if len(client_id) > 128 or len(module) > 32 or len(event_type) > 64:
        return None
    payload = raw.get("payload", {})
    if not isinstance(payload, dict):
        payload = {"value": payload}
    encoded = json.dumps(payload, ensure_ascii=False)
    if len(encoded) > 60_000:
        encoded = json.dumps({"truncated": True}, ensure_ascii=False)
    return {
        "id": client_id,
        "module": module,
        "type": event_type,
        "payload": json.loads(encoded),
        "created_at": str(raw.get("createdAt") or _utc_now())[:40],
    }


def merge_events(user_id: int, events: Iterable[Any]) -> int:
    inserted = 0
    with connect() as connection:
        for raw in list(events)[:2_000]:
            event = _clean_event(raw)
            if not event:
                continue
            cursor = connection.execute(
                """
                INSERT OR IGNORE INTO cognitive_events
                (user_id, client_id, module, event_type, payload_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    user_id,
                    event["id"],
                    event["module"],
                    event["type"],
                    json.dumps(
                        {
                            **event["payload"],
                            "title": raw.get("title", ""),
                            "summary": raw.get("summary", ""),
                        },
                        ensure_ascii=False,
                    ),
                    event["created_at"],
                ),
            )
            inserted += cursor.rowcount
    return inserted


def list_events(user_id: int, limit: int = 1_000) -> list[dict[str, Any]]:
    with connect() as connection:
        rows = connection.execute(
            """
            SELECT client_id, module, event_type, payload_json, created_at
            FROM cognitive_events
            WHERE user_id = ?
            ORDER BY created_at DESC
            LIMIT ?
            """,
            (user_id, max(1, min(limit, 2_000))),
        ).fetchall()
    events: list[dict[str, Any]] = []
    for row in rows:
        try:
            payload = json.loads(row["payload_json"])
        except json.JSONDecodeError:
            payload = {}
        events.append(
            {
                "id": row["client_id"],
                "module": row["module"],
                "type": row["event_type"],
                "payload": payload,
                "title": payload.pop("title", "") if isinstance(payload, dict) else "",
                "summary": payload.pop("summary", "") if isinstance(payload, dict) else "",
                "createdAt": row["created_at"],
            }
        )
    return events


def create_practice_session(
    *,
    sid: str,
    user_id: int | None,
    track: str,
    mode: str,
    scenario: dict[str, Any],
    memory_ids: list[str],
) -> None:
    with connect() as connection:
        connection.execute(
            """
            INSERT OR REPLACE INTO practice_sessions(
                sid, user_id, track, mode, scenario_json, memory_ids_json,
                summary_json, status, started_at, finished_at
            ) VALUES (?, ?, ?, ?, ?, ?, '{}', 'active', ?, '')
            """,
            (
                sid,
                user_id,
                track,
                mode,
                json.dumps(scenario, ensure_ascii=False),
                json.dumps(memory_ids, ensure_ascii=False),
                _utc_now(),
            ),
        )


def append_practice_turn(
    *,
    session_id: str,
    user_id: int | None,
    role: str,
    content: str,
    evaluation: dict[str, Any] | None = None,
    memory_ids: list[str] | None = None,
) -> None:
    with connect() as connection:
        connection.execute(
            """
            INSERT INTO practice_turns(
                session_id, user_id, role, content, evaluation_json,
                memory_ids_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                session_id,
                user_id,
                role[:24],
                str(content or "")[:8_000],
                json.dumps(evaluation or {}, ensure_ascii=False),
                json.dumps(memory_ids or [], ensure_ascii=False),
                _utc_now(),
            ),
        )


def finish_practice_session(
    *,
    sid: str,
    user_id: int | None,
    summary: dict[str, Any],
) -> None:
    with connect() as connection:
        connection.execute(
            """
            UPDATE practice_sessions
            SET summary_json = ?, status = 'finished', finished_at = ?
            WHERE sid = ? AND (user_id = ? OR user_id IS NULL)
            """,
            (
                json.dumps(summary, ensure_ascii=False),
                _utc_now(),
                sid,
                user_id,
            ),
        )


def list_practice_turns(session_id: str, user_id: int | None = None) -> list[dict[str, Any]]:
    with connect() as connection:
        rows = connection.execute(
            """
            SELECT role, content, evaluation_json, memory_ids_json, created_at
            FROM practice_turns
            WHERE session_id = ? AND (user_id = ? OR user_id IS NULL)
            ORDER BY id
            """,
            (session_id, user_id),
        ).fetchall()
    result: list[dict[str, Any]] = []
    for row in rows:
        try:
            evaluation = json.loads(row["evaluation_json"] or "{}")
        except json.JSONDecodeError:
            evaluation = {}
        try:
            memory_ids = json.loads(row["memory_ids_json"] or "[]")
        except json.JSONDecodeError:
            memory_ids = []
        result.append(
            {
                "role": row["role"],
                "content": row["content"],
                "evaluation": evaluation,
                "memory_ids": memory_ids,
                "created_at": row["created_at"],
            }
        )
    return result


def save_data_analysis(user_id: int, analysis: dict[str, Any]) -> dict[str, Any]:
    with connect() as connection:
        connection.execute(
            """
            INSERT OR REPLACE INTO data_analyses(
                id, user_id, dataset_id, dataset_name, title, alias, question,
                chart_type, method, summary, insights_json, quality_json,
                spec_json, snapshot_json, memory_id, status, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                analysis["id"],
                user_id,
                analysis["dataset_id"],
                analysis["dataset_name"],
                analysis["title"],
                analysis.get("alias", ""),
                analysis["question"],
                analysis["chart_type"],
                analysis.get("method", ""),
                analysis["summary"],
                json.dumps(analysis.get("insights", []), ensure_ascii=False),
                json.dumps(analysis.get("quality", {}), ensure_ascii=False),
                json.dumps(analysis.get("spec", {}), ensure_ascii=False),
                json.dumps(analysis.get("snapshot", {}), ensure_ascii=False),
                analysis.get("memory_id", ""),
                analysis.get("status", "active"),
                analysis.get("created_at") or _utc_now(),
            ),
        )
        row = connection.execute(
            "SELECT * FROM data_analyses WHERE id = ? AND user_id = ?",
            (analysis["id"], user_id),
        ).fetchone()
    return _public_data_analysis(dict(row))


def _public_data_analysis(row: dict[str, Any]) -> dict[str, Any]:
    result = dict(row)
    for source, target, default in (
        ("insights_json", "insights", []),
        ("quality_json", "quality", {}),
        ("spec_json", "spec", {}),
        ("snapshot_json", "snapshot", {}),
    ):
        try:
            result[target] = json.loads(result.pop(source, "null") or "null") or default
        except json.JSONDecodeError:
            result[target] = default
    result["label"] = result.get("alias") or result.get("title") or result.get("question")
    return result


def list_data_analyses(
    user_id: int,
    limit: int = 100,
    *,
    query: str = "",
    status: str = "active",
) -> list[dict[str, Any]]:
    clauses = ["user_id = ?"]
    values: list[Any] = [user_id]
    if status in {"active", "archived", "all"}:
        if status != "all":
            clauses.append("status = ?")
            values.append(status)
    else:
        clauses.append("status = 'active'")
    search = str(query or "").strip()
    if search:
        clauses.append(
            "(title LIKE ? OR alias LIKE ? OR question LIKE ? OR dataset_name LIKE ? OR summary LIKE ?)"
        )
        like = f"%{search[:120]}%"
        values.extend([like] * 5)
    values.append(max(1, min(limit, 300)))
    with connect() as connection:
        rows = connection.execute(
            f"""
            SELECT * FROM data_analyses
            WHERE {" AND ".join(clauses)}
            ORDER BY created_at DESC
            LIMIT ?
            """,
            tuple(values),
        ).fetchall()
    return [_public_data_analysis(dict(row)) for row in rows]


def get_data_analysis(user_id: int, analysis_id: str) -> dict[str, Any] | None:
    with connect() as connection:
        row = connection.execute(
            "SELECT * FROM data_analyses WHERE id = ? AND user_id = ?",
            (analysis_id, user_id),
        ).fetchone()
    return _public_data_analysis(dict(row)) if row else None


def update_data_analysis(
    user_id: int,
    analysis_id: str,
    *,
    alias: str = "",
    status: str = "",
    title: str = "",
    snapshot: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    with connect() as connection:
        row = connection.execute(
            "SELECT * FROM data_analyses WHERE id = ? AND user_id = ?",
            (analysis_id, user_id),
        ).fetchone()
        if not row:
            return None
        current = dict(row)
        next_status = status if status in {"active", "archived"} else current["status"]
        next_snapshot = snapshot if isinstance(snapshot, dict) else json.loads(current["snapshot_json"] or "{}")
        connection.execute(
            """
            UPDATE data_analyses
            SET alias = ?, status = ?, title = ?, snapshot_json = ?
            WHERE id = ? AND user_id = ?
            """,
            (
                str(alias or current["alias"])[:120],
                next_status,
                str(title or current["title"])[:180],
                json.dumps(next_snapshot, ensure_ascii=False),
                analysis_id,
                user_id,
            ),
        )
        updated = connection.execute(
            "SELECT * FROM data_analyses WHERE id = ? AND user_id = ?",
            (analysis_id, user_id),
        ).fetchone()
    return _public_data_analysis(dict(updated)) if updated else None


def _public_assistant_thread(row: dict[str, Any]) -> dict[str, Any]:
    result = dict(row)
    result["pinned"] = bool(result.get("pinned"))
    result["message_count"] = int(result.get("message_count") or 0)
    computed_last = result.pop("computed_last_message_at", "")
    result["last_message_at"] = (
        result.get("last_message_at")
        or computed_last
        or result.get("updated_at", "")
    )
    return result


def create_assistant_thread(
    user_id: int,
    *,
    title: str = "",
    kind: str = "general",
    project_key: str = "",
    project_label: str = "",
    pinned: bool = False,
) -> dict[str, Any]:
    thread_id = "thread_" + secrets.token_hex(10)
    now = _utc_now()
    safe_kind = kind if kind in {"general", "today", "memory", "practice", "data", "research", "plan"} else "general"
    with connect() as connection:
        connection.execute(
            """
            INSERT INTO assistant_threads(
                id, user_id, title, kind, project_key, project_label,
                summary, pinned, status, created_at, updated_at, last_message_at
            ) VALUES (?, ?, ?, ?, ?, ?, '', ?, 'active', ?, ?, '')
            """,
            (
                thread_id,
                user_id,
                str(title or "").strip()[:80] or "新对话",
                safe_kind,
                str(project_key or "").strip()[:160],
                str(project_label or "").strip()[:160],
                1 if pinned else 0,
                now,
                now,
            ),
        )
        row = connection.execute(
            """
            SELECT t.*, 0 AS message_count
            FROM assistant_threads t
            WHERE t.id = ? AND t.user_id = ?
            """,
            (thread_id, user_id),
        ).fetchone()
    return _public_assistant_thread(dict(row))


def get_assistant_thread(user_id: int, thread_id: str) -> dict[str, Any] | None:
    with connect() as connection:
        row = connection.execute(
            """
            SELECT t.*, COUNT(m.id) AS message_count,
                   MAX(m.created_at) AS computed_last_message_at
            FROM assistant_threads t
            LEFT JOIN assistant_messages m
              ON m.user_id = t.user_id AND m.thread_id = t.id
            WHERE t.id = ? AND t.user_id = ?
            GROUP BY t.id
            """,
            (thread_id, user_id),
        ).fetchone()
    return _public_assistant_thread(dict(row)) if row else None


def ensure_assistant_thread(
    user_id: int,
    thread_id: str = "",
    *,
    kind: str = "general",
    project_key: str = "",
    project_label: str = "",
) -> dict[str, Any]:
    if thread_id:
        existing = get_assistant_thread(user_id, thread_id)
        if existing:
            if (
                int(existing.get("message_count") or 0) == 0
                and (
                    (project_key and not existing.get("project_key"))
                    or (project_label and not existing.get("project_label"))
                )
            ):
                with connect() as connection:
                    connection.execute(
                        """
                        UPDATE assistant_threads
                        SET project_key = CASE WHEN project_key = '' THEN ? ELSE project_key END,
                            project_label = CASE WHEN project_label = '' THEN ? ELSE project_label END,
                            updated_at = ?
                        WHERE id = ? AND user_id = ?
                        """,
                        (
                            str(project_key or "")[:160],
                            str(project_label or "")[:160],
                            _utc_now(),
                            thread_id,
                            user_id,
                        ),
                    )
                existing = get_assistant_thread(user_id, thread_id) or existing
            return existing
    main_id = f"thread_main_{user_id}"
    now = _utc_now()
    with connect() as connection:
        connection.execute(
            """
            INSERT OR IGNORE INTO assistant_threads(
                id, user_id, title, kind, project_key, project_label,
                summary, pinned, status, created_at, updated_at, last_message_at
            ) VALUES (?, ?, '主对话', ?, ?, ?, '', 1, 'active', ?, ?, '')
            """,
            (
                main_id,
                user_id,
                kind if kind in {"general", "today", "memory", "practice", "data", "research", "plan"} else "general",
                str(project_key or "")[:160],
                str(project_label or "")[:160],
                now,
                now,
            ),
        )
    return get_assistant_thread(user_id, main_id) or create_assistant_thread(user_id)


def list_assistant_threads(
    user_id: int,
    *,
    status: str = "active",
    query: str = "",
    limit: int = 80,
) -> list[dict[str, Any]]:
    clauses = ["t.user_id = ?"]
    values: list[Any] = [user_id]
    if status in {"active", "archived", "all"}:
        if status != "all":
            clauses.append("t.status = ?")
            values.append(status)
    else:
        clauses.append("t.status = 'active'")
    search = str(query or "").strip()
    if search:
        like = f"%{search[:120]}%"
        clauses.append(
            "(t.title LIKE ? OR t.project_label LIKE ? OR t.summary LIKE ?)"
        )
        values.extend([like, like, like])
    values.append(max(1, min(limit, 200)))
    with connect() as connection:
        rows = connection.execute(
            f"""
            SELECT t.*, COUNT(m.id) AS message_count,
                   MAX(m.created_at) AS computed_last_message_at
            FROM assistant_threads t
            LEFT JOIN assistant_messages m
              ON m.user_id = t.user_id AND m.thread_id = t.id
            WHERE {" AND ".join(clauses)}
            GROUP BY t.id
            ORDER BY
                t.pinned DESC,
                COALESCE(NULLIF(t.last_message_at, ''), t.updated_at) DESC,
                t.created_at DESC
            LIMIT ?
            """,
            tuple(values),
        ).fetchall()
    return [_public_assistant_thread(dict(row)) for row in rows]


def update_assistant_thread(
    user_id: int,
    thread_id: str,
    *,
    title: str | None = None,
    summary: str | None = None,
    pinned: bool | None = None,
    status: str | None = None,
    project_key: str | None = None,
    project_label: str | None = None,
) -> dict[str, Any] | None:
    assignments = ["updated_at = ?"]
    values: list[Any] = [_utc_now()]
    if title is not None:
        assignments.append("title = ?")
        values.append(str(title).strip()[:80] or "新对话")
    if summary is not None:
        assignments.append("summary = ?")
        values.append(str(summary).strip()[:1200])
    if pinned is not None:
        assignments.append("pinned = ?")
        values.append(1 if pinned else 0)
    if status in {"active", "archived"}:
        assignments.append("status = ?")
        values.append(status)
    if project_key is not None:
        assignments.append("project_key = ?")
        values.append(str(project_key).strip()[:160])
    if project_label is not None:
        assignments.append("project_label = ?")
        values.append(str(project_label).strip()[:160])
    values.extend([thread_id, user_id])
    with connect() as connection:
        cursor = connection.execute(
            f"""
            UPDATE assistant_threads
            SET {", ".join(assignments)}
            WHERE id = ? AND user_id = ?
            """,
            tuple(values),
        )
        if cursor.rowcount == 0:
            return None
    return get_assistant_thread(user_id, thread_id)


def touch_assistant_thread(
    user_id: int,
    thread_id: str,
    *,
    at: str,
    title_if_new: str = "",
) -> None:
    with connect() as connection:
        row = connection.execute(
            "SELECT title FROM assistant_threads WHERE id = ? AND user_id = ?",
            (thread_id, user_id),
        ).fetchone()
        if not row:
            return
        next_title = row["title"]
        if row["title"] in {"", "新对话", "New conversation"} and title_if_new:
            next_title = title_if_new[:80]
        connection.execute(
            """
            UPDATE assistant_threads
            SET title = ?, updated_at = ?, last_message_at = ?
            WHERE id = ? AND user_id = ?
            """,
            (next_title, at, at, thread_id, user_id),
        )


def search_assistant_messages(
    user_id: int,
    query: str,
    *,
    limit: int = 40,
) -> list[dict[str, Any]]:
    search = str(query or "").strip()
    if not search:
        return []
    like = f"%{search[:120]}%"
    with connect() as connection:
        rows = connection.execute(
            """
            SELECT m.id, m.thread_id, m.role, m.content, m.created_at,
                   t.title AS thread_title, t.kind, t.project_label
            FROM assistant_messages m
            JOIN assistant_threads t
              ON t.id = m.thread_id AND t.user_id = m.user_id
            WHERE m.user_id = ?
              AND t.status = 'active'
              AND m.content LIKE ?
            ORDER BY m.created_at DESC, m.rowid DESC
            LIMIT ?
            """,
            (user_id, like, max(1, min(limit, 100))),
        ).fetchall()
    return [dict(row) for row in rows]


def project_thread_summaries(
    user_id: int,
    project_key: str,
    *,
    exclude_thread_id: str = "",
    limit: int = 6,
) -> list[dict[str, Any]]:
    key = str(project_key or "").strip()
    if not key:
        return []
    with connect() as connection:
        rows = connection.execute(
            """
            SELECT id, title, summary, project_label, last_message_at
            FROM assistant_threads
            WHERE user_id = ?
              AND status = 'active'
              AND project_key = ?
              AND id != ?
              AND summary != ''
            ORDER BY last_message_at DESC, updated_at DESC
            LIMIT ?
            """,
            (
                user_id,
                key,
                exclude_thread_id,
                max(1, min(limit, 20)),
            ),
        ).fetchall()
    return [dict(row) for row in rows]


def record_proactive_feedback(
    user_id: int,
    insight_key: str,
    category: str,
    action: str,
) -> None:
    with connect() as connection:
        connection.execute(
            """
            INSERT INTO proactive_feedback(
                user_id, insight_key, category, action, created_at
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (
                user_id,
                str(insight_key or "")[:160],
                str(category or "general")[:40],
                str(action or "seen")[:32],
                _utc_now(),
            ),
        )


def list_proactive_feedback(
    user_id: int,
    limit: int = 120,
) -> list[dict[str, Any]]:
    with connect() as connection:
        rows = connection.execute(
            """
            SELECT insight_key, category, action, created_at
            FROM proactive_feedback
            WHERE user_id = ?
            ORDER BY id DESC
            LIMIT ?
            """,
            (user_id, max(1, min(limit, 300))),
        ).fetchall()
    return [dict(row) for row in rows]
