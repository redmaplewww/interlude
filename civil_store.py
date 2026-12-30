# SPDX-License-Identifier: MPL-2.0
"""SQLite-backed question bank, practice scheduler, mistake book and mock exams."""
from __future__ import annotations

import csv
import io
import json
import random
import re
import sqlite3
import threading
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path

from memory_schedule import Memory, review as fsrs_review

SUBJECTS = ("commonsense", "verbal", "quant", "logic", "data")
SUBJECT_NAMES = {
    "commonsense": "常识判断",
    "verbal": "言语理解",
    "quant": "数量关系",
    "logic": "判断推理",
    "data": "资料分析",
}
ANSWER_KEYS = ("A", "B", "C", "D")
PRACTICE_MODES = ("smart", "mistakes", "unseen", "favorites", "random")
MISTAKE_STATES = ("active", "resolved")
NOTE_SCOPES = ("mistakes", "favorites", "notes")
EXPORT_SCOPES = ("all", "mistakes", "favorites", "notes")
EXPORT_FORMATS = ("md", "csv", "json")
DEFAULT_SUBJECT = "all"
DEFAULT_MODE = "smart"
DEFAULT_DAILY_GOAL = 20
DEFAULT_RECOMMENDED_SECONDS = 50
QUESTION_FILE = Path(__file__).resolve().with_name("civil_questions.json")
DAY = 86400
HEATMAP_DAYS = 84
MAX_NOTE_LENGTH = 4000
MAX_KEY_POINT_LENGTH = 500
MAX_RECOMMENDED_SECONDS = 600

MOCK_PRESETS = {
    "quick10": {"title": "10 题碎片快测", "count": 10, "durationSec": 480},
    "module15": {"title": "15 题单模块专项", "count": 15, "durationSec": 720},
    "mini20": {"title": "20 题行测微模考", "count": 20, "durationSec": 1080},
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS questions (
    id TEXT PRIMARY KEY,
    subject TEXT NOT NULL,
    topic TEXT NOT NULL,
    difficulty INTEGER NOT NULL DEFAULT 2,
    stem TEXT NOT NULL,
    options_json TEXT NOT NULL,
    answer TEXT NOT NULL,
    explanation TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'builtin',
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    key_point TEXT NOT NULL DEFAULT '',
    recommended_seconds INTEGER NOT NULL DEFAULT 50,
    material_id TEXT NOT NULL DEFAULT '',
    material_order INTEGER NOT NULL DEFAULT 0,
    material_json TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS attempts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    question_id TEXT NOT NULL,
    chosen TEXT NOT NULL,
    is_correct INTEGER NOT NULL,
    elapsed_ms INTEGER NOT NULL DEFAULT 0,
    mode TEXT NOT NULL DEFAULT 'smart',
    created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS mistakes (
    question_id TEXT PRIMARY KEY,
    wrong_count INTEGER NOT NULL DEFAULT 1,
    streak_correct INTEGER NOT NULL DEFAULT 0,
    mastery_state TEXT NOT NULL DEFAULT 'active',
    note TEXT NOT NULL DEFAULT '',
    last_wrong_at INTEGER NOT NULL,
    next_review_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS favorites (
    question_id TEXT PRIMARY KEY,
    created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS prefs (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS question_notes (
    question_id TEXT PRIMARY KEY,
    note TEXT NOT NULL DEFAULT '',
    updated_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS question_fsrs (
    question_id TEXT PRIMARY KEY,
    state INTEGER,
    step INTEGER,
    stability REAL NOT NULL DEFAULT 0,
    difficulty REAL NOT NULL DEFAULT 0,
    last_review INTEGER NOT NULL DEFAULT 0,
    reviews INTEGER NOT NULL DEFAULT 0,
    lapses INTEGER NOT NULL DEFAULT 0,
    due INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS mock_sessions (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL DEFAULT '',
    preset TEXT NOT NULL DEFAULT 'mini20',
    subject TEXT NOT NULL DEFAULT 'all',
    duration_sec INTEGER NOT NULL DEFAULT 0,
    question_ids_json TEXT NOT NULL DEFAULT '[]',
    answers_json TEXT NOT NULL DEFAULT '{}',
    flags_json TEXT NOT NULL DEFAULT '[]',
    elapsed_ms INTEGER NOT NULL DEFAULT 0,
    score INTEGER NOT NULL DEFAULT 0,
    correct_count INTEGER NOT NULL DEFAULT 0,
    total_count INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'active',
    report_json TEXT NOT NULL DEFAULT '',
    created_at INTEGER NOT NULL,
    finished_at INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_attempts_question ON attempts(question_id);
CREATE INDEX IF NOT EXISTS idx_attempts_created ON attempts(created_at);
"""


def _require_id(value, label="question_id"):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} 必须是非空字符串")
    return value.strip()


def _require_text(value, label, max_length=12000):
    if not isinstance(value, str):
        raise ValueError(f"{label}必须是字符串")
    text = value.strip()
    if not text:
        raise ValueError(f"{label}不能为空")
    if len(text) > max_length:
        raise ValueError(f"{label}过长（最多 {max_length} 字）")
    return text


def _as_int(value, label, minimum=None, maximum=None):
    if isinstance(value, bool):
        raise ValueError(f"{label}必须是整数")
    if isinstance(value, float):
        if not value.is_integer():
            raise ValueError(f"{label}必须是整数")
        number = int(value)
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            raise ValueError(f"{label}必须是整数")
        try:
            number = int(text)
        except ValueError:
            raise ValueError(f"{label}必须是整数") from None
    elif isinstance(value, int):
        number = value
    else:
        raise ValueError(f"{label}必须是整数")
    if minimum is not None and number < minimum:
        raise ValueError(f"{label}不能小于 {minimum}")
    if maximum is not None and number > maximum:
        raise ValueError(f"{label}不能大于 {maximum}")
    return number


def _validate_subject(value, allow_all=True):
    if not isinstance(value, str):
        raise ValueError("科目参数不合法")
    subject = value.strip()
    allowed = ("all", *SUBJECTS) if allow_all else SUBJECTS
    if subject not in allowed:
        raise ValueError(f"不支持的科目: {value}")
    return subject


def _validate_mode(value):
    if not isinstance(value, str) or value.strip() not in PRACTICE_MODES:
        raise ValueError(f"不支持的刷题模式: {value}")
    return value.strip()


def _validate_state(value, allow_all=False):
    if not isinstance(value, str):
        raise ValueError("错题状态参数不合法")
    state = value.strip()
    allowed = (*MISTAKE_STATES, "all") if allow_all else MISTAKE_STATES
    if state not in allowed:
        raise ValueError(f"不支持的错题状态: {value}")
    return state


def _validate_source(value):
    if not isinstance(value, str) or value.strip() not in ("all", "builtin", "custom"):
        raise ValueError(f"不支持的题目来源: {value}")
    return value.strip()


def _validate_search(value):
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError("搜索关键词必须是字符串")
    return value.strip()[:120]


def _validate_topic_filter(value):
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("考点参数必须是字符串")
    topic = value.strip()
    if not topic or topic == "all":
        return None
    if len(topic) > 100:
        raise ValueError("考点过长（最多 100 字）")
    return topic


def _validate_difficulty_filter(value):
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError("难度必须是整数")
    if isinstance(value, str) and value.strip() in ("", "0", "all"):
        return None
    if isinstance(value, int) and value == 0:
        return None
    return _as_int(value, "难度", 1, 3)


def _validate_recommended_seconds(value):
    if value is None:
        return DEFAULT_RECOMMENDED_SECONDS
    return _as_int(value, "建议用时", 5, MAX_RECOMMENDED_SECONDS)


def _validate_key_point(value):
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError("技巧必须是字符串")
    text = value.strip()
    if len(text) > MAX_KEY_POINT_LENGTH:
        raise ValueError(f"技巧过长（最多 {MAX_KEY_POINT_LENGTH} 字）")
    return text


def _validate_note(value, max_length=MAX_NOTE_LENGTH):
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError("笔记必须是字符串")
    text = value.strip()
    if len(text) > max_length:
        raise ValueError(f"笔记过长（最多 {max_length} 字）")
    return text


def _normalize_choice(value, label="选项"):
    if not isinstance(value, str):
        raise ValueError(f"{label}必须为 A、B、C、D 之一")
    choice = value.strip().upper()
    if choice not in ANSWER_KEYS:
        raise ValueError(f"{label}必须为 A、B、C、D 之一")
    return choice


def _parse_options(options):
    if isinstance(options, dict):
        raw_map = {str(key).strip().upper(): value for key, value in options.items()}
    elif isinstance(options, list):
        if len(options) != 4:
            raise ValueError("选项数量必须恰好为 4 个（A、B、C、D）")
        raw_map = {}
        for index, item in enumerate(options):
            fallback_key = ANSWER_KEYS[index]
            if isinstance(item, dict):
                raw_key = item.get("key", fallback_key)
                key = str(raw_key).strip().upper() if raw_key is not None else fallback_key
                raw_map[key] = item.get("text", "")
            elif isinstance(item, str):
                raw_map[fallback_key] = item
            else:
                raise ValueError("选项格式不正确，需提供 A、B、C、D 四个选项")
    else:
        raise ValueError("选项格式不正确，需提供 A、B、C、D 四个选项")

    parsed = []
    texts = set()
    for key in ANSWER_KEYS:
        if key not in raw_map:
            raise ValueError("选项必须包含 A、B、C、D 四项")
        value = raw_map[key]
        if isinstance(value, dict):
            value = value.get("text", "")
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"选项 {key} 不能为空")
        text = value.strip()
        if len(text) > 1000:
            raise ValueError(f"选项 {key} 过长")
        if text in texts:
            raise ValueError("四个选项内容不能重复")
        texts.add(text)
        parsed.append({"key": key, "text": text})
    extra = set(raw_map.keys()) - set(ANSWER_KEYS)
    if extra:
        raise ValueError("选项只能包含 A、B、C、D 四项")
    return parsed


def _load_options(raw):
    try:
        options = json.loads(raw)
    except Exception:
        return []
    return options if isinstance(options, list) else []


def _like_pattern(search):
    escaped = search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _build_material(item):
    """Normalize camelCase/snake_case material fields into one dict or None."""
    if not isinstance(item, dict):
        return None
    nested = item.get("material")
    if isinstance(nested, dict):
        mid = str(nested.get("id") or nested.get("materialId") or "").strip()
        order = nested.get("order", nested.get("materialOrder", 0))
        title = str(nested.get("title", nested.get("materialTitle", "")) or "").strip()
        text = str(nested.get("text", nested.get("materialText", "")) or "").strip()
        table = nested.get("table", nested.get("materialTable"))
    else:
        mid = str(item.get("materialId") or item.get("material_id") or "").strip()
        order = item.get("materialOrder", item.get("material_order", 0))
        title = str(item.get("materialTitle") or item.get("material_title") or "").strip()
        text = str(item.get("materialText") or item.get("material_text") or "").strip()
        table = item.get("materialTable", item.get("material_table"))
    if not mid:
        return None
    try:
        order_number = int(order or 0)
    except (TypeError, ValueError):
        order_number = 0
    if order_number < 0:
        order_number = 0
    if table is not None:
        if not isinstance(table, dict):
            table = None
        else:
            headers = table.get("headers")
            rows = table.get("rows")
            if not isinstance(headers, list) or not isinstance(rows, list):
                table = None
            else:
                table = {
                    "headers": [str(cell) for cell in headers],
                    "rows": [[str(cell) for cell in row] for row in rows if isinstance(row, list)],
                }
    return {"id": mid, "order": order_number, "title": title, "text": text, "table": table}


class CivilStore:
    """Local SQLite store for the civil-service practice plugin."""

    def __init__(self, path):
        self.lock = threading.RLock()
        raw = str(path)
        self.is_memory = raw == ":memory:"
        self.path = Path(path) if not self.is_memory else Path(":memory:")
        if not self.is_memory:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(raw, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        if not self.is_memory:
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.execute("PRAGMA busy_timeout=5000")
            self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript(SCHEMA)
        self._migrate_schema()
        self.db.execute(
            "CREATE INDEX IF NOT EXISTS idx_questions_material ON questions(material_id)"
        )
        self.db.commit()
        self._seed_questions()

    # -- lifecycle ---------------------------------------------------------

    def close(self):
        try:
            self.db.close()
        except Exception:
            pass

    def _migrate_schema(self):
        columns = {row["name"] for row in self.db.execute("PRAGMA table_info(questions)")}
        additions = (
            ("key_point", "TEXT NOT NULL DEFAULT ''"),
            ("recommended_seconds", f"INTEGER NOT NULL DEFAULT {DEFAULT_RECOMMENDED_SECONDS}"),
            ("material_id", "TEXT NOT NULL DEFAULT ''"),
            ("material_order", "INTEGER NOT NULL DEFAULT 0"),
            ("material_json", "TEXT NOT NULL DEFAULT ''"),
        )
        for name, ddl in additions:
            if name not in columns:
                self.db.execute(f"ALTER TABLE questions ADD COLUMN {name} {ddl}")
        # Migrate legacy mistake notes into the all-question note table.
        rows = self.db.execute(
            "SELECT question_id, note, updated_at FROM mistakes WHERE TRIM(note) != ''"
        ).fetchall()
        for row in rows:
            existing = self.db.execute(
                "SELECT note FROM question_notes WHERE question_id = ?", (row["question_id"],)
            ).fetchone()
            if existing is None:
                self.db.execute(
                    "INSERT INTO question_notes (question_id, note, updated_at) VALUES (?, ?, ?)",
                    (row["question_id"], row["note"], int(row["updated_at"] or time.time())),
                )
            elif not (existing["note"] or "").strip():
                self.db.execute(
                    "UPDATE question_notes SET note = ?, updated_at = ? WHERE question_id = ?",
                    (row["note"], int(row["updated_at"] or time.time()), row["question_id"]),
                )

    def _seed_questions(self):
        if not QUESTION_FILE.is_file():
            return
        items = json.loads(QUESTION_FILE.read_text(encoding="utf-8"))
        if not isinstance(items, list):
            raise ValueError("内置题库格式不正确")
        now = int(time.time())
        existing = {
            row["id"]: row["source"]
            for row in self.db.execute("SELECT id, source FROM questions")
        }
        for item in items:
            qid = str(item["id"])
            if existing.get(qid) not in (None, "builtin"):
                continue
            options = _parse_options(item.get("options"))
            material = _build_material(item)
            key_point = _validate_key_point(item.get("keyPoint", item.get("key_point", "")))
            recommended = _validate_recommended_seconds(
                item.get("recommendedSeconds", item.get("recommended_seconds"))
            )
            values = (
                str(item["subject"]),
                str(item.get("topic") or "未分类"),
                int(item.get("difficulty", 2)),
                str(item["stem"]),
                json.dumps(options, ensure_ascii=False),
                str(item["answer"]).strip().upper(),
                str(item.get("explanation") or ""),
                key_point,
                recommended,
                material["id"] if material else "",
                material["order"] if material else 0,
                json.dumps(material, ensure_ascii=False) if material else "",
                now,
            )
            if existing.get(qid) is None:
                self.db.execute(
                    "INSERT INTO questions "
                    "(subject, topic, difficulty, stem, options_json, answer, explanation, "
                    "key_point, recommended_seconds, material_id, material_order, material_json, "
                    "source, created_at, updated_at, id) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'builtin', ?, ?, ?)",
                    (*values[:12], now, now, qid),
                )
            else:
                self.db.execute(
                    "UPDATE questions SET subject = ?, topic = ?, difficulty = ?, stem = ?, "
                    "options_json = ?, answer = ?, explanation = ?, key_point = ?, "
                    "recommended_seconds = ?, material_id = ?, material_order = ?, "
                    "material_json = ?, updated_at = ? WHERE id = ? AND source = 'builtin'",
                    (*values, qid),
                )
        self.db.commit()

    # -- internal helpers --------------------------------------------------

    def _total_questions(self):
        return int(self.db.execute("SELECT COUNT(*) FROM questions").fetchone()[0])

    def _require_question(self, question_id):
        row = self.db.execute("SELECT * FROM questions WHERE id = ?", (question_id,)).fetchone()
        if row is None:
            raise ValueError(f"题目不存在: {question_id}")
        return row

    def _is_favorite(self, question_id):
        return self.db.execute(
            "SELECT 1 FROM favorites WHERE question_id = ?", (question_id,)
        ).fetchone() is not None

    def _mistake_row(self, question_id):
        return self.db.execute(
            "SELECT * FROM mistakes WHERE question_id = ?", (question_id,)
        ).fetchone()

    def _note_for(self, question_id):
        row = self.db.execute(
            "SELECT note FROM question_notes WHERE question_id = ?", (question_id,)
        ).fetchone()
        return (row["note"] or "") if row is not None else ""

    def _count_notes(self):
        return int(
            self.db.execute(
                "SELECT COUNT(*) FROM question_notes WHERE TRIM(note) != ''"
            ).fetchone()[0]
        )

    def _mistake_dict(self, row):
        if row is None:
            return None
        note = self._note_for(row["question_id"])
        if not note:
            note = row["note"] or ""
        return {
            "questionId": row["question_id"],
            "wrongCount": int(row["wrong_count"]),
            "streakCorrect": int(row["streak_correct"]),
            "masteryState": row["mastery_state"],
            "note": note,
            "lastWrongAt": int(row["last_wrong_at"]),
            "nextReviewAt": int(row["next_review_at"]),
            "updatedAt": int(row["updated_at"]),
        }

    def _material_from_row(self, row):
        raw = row["material_json"] if "material_json" in row.keys() else ""
        material = None
        if raw:
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, dict) and parsed.get("id"):
                    material = parsed
            except Exception:
                material = None
        material_id = (row["material_id"] or "").strip() if "material_id" in row.keys() else ""
        if not material_id:
            return None
        if material is None:
            material = {
                "id": material_id,
                "order": int(row["material_order"] or 0) if "material_order" in row.keys() else 0,
                "title": "",
                "text": "",
                "table": None,
            }
        return {
            "id": str(material.get("id") or material_id),
            "order": int(
                material.get("order", row["material_order"] if "material_order" in row.keys() else 0)
                or 0
            ),
            "title": str(material.get("title") or ""),
            "text": str(material.get("text") or ""),
            "table": material.get("table") if isinstance(material.get("table"), dict) else None,
        }

    def _material_siblings(self, row):
        material_id = (row["material_id"] or "").strip() if "material_id" in row.keys() else ""
        if not material_id:
            return []
        rows = self.db.execute(
            "SELECT id, material_order, topic FROM questions WHERE material_id = ? "
            "ORDER BY material_order ASC, id ASC",
            (material_id,),
        ).fetchall()
        return [
            {
                "id": item["id"],
                "order": int(item["material_order"] or 0),
                "topic": item["topic"],
            }
            for item in rows
        ]

    def _question_core(self, row):
        keys = row.keys()
        return {
            "id": row["id"],
            "subject": row["subject"],
            "subjectName": SUBJECT_NAMES.get(row["subject"], row["subject"]),
            "topic": row["topic"],
            "difficulty": int(row["difficulty"]),
            "stem": row["stem"],
            "options": _load_options(row["options_json"]),
            "source": row["source"],
            "keyPoint": (row["key_point"] or "") if "key_point" in keys else "",
            "recommendedSeconds": int(
                row["recommended_seconds"] if "recommended_seconds" in keys
                and row["recommended_seconds"] is not None
                else DEFAULT_RECOMMENDED_SECONDS
            ),
        }

    def _question_for_practice(self, row):
        payload = self._question_core(row)
        payload["isFavorite"] = self._is_favorite(row["id"])
        payload["mistake"] = self._mistake_dict(self._mistake_row(row["id"]))
        payload["note"] = self._note_for(row["id"])
        payload["material"] = self._material_from_row(row)
        payload["materialSiblings"] = self._material_siblings(row)
        return payload

    def _question_full(self, row):
        payload = self._question_core(row)
        payload["answer"] = row["answer"]
        payload["explanation"] = row["explanation"]
        payload["isFavorite"] = self._is_favorite(row["id"])
        payload["note"] = self._note_for(row["id"])
        payload["material"] = self._material_from_row(row)
        return payload

    def _count_mistakes(self, state):
        return int(
            self.db.execute(
                "SELECT COUNT(*) FROM mistakes WHERE mastery_state = ?", (state,)
            ).fetchone()[0]
        )

    def _read_pref(self, key, default):
        row = self.db.execute("SELECT value FROM prefs WHERE key = ?", (key,)).fetchone()
        if row is None:
            return default
        try:
            return json.loads(row["value"])
        except Exception:
            return default

    def _set_pref(self, key, value):
        self.db.execute(
            "INSERT INTO prefs (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, json.dumps(value, ensure_ascii=False)),
        )

    def _prefs_public(self):
        subject = self._read_pref("subject", DEFAULT_SUBJECT)
        if subject not in ("all", *SUBJECTS):
            subject = DEFAULT_SUBJECT
        mode = self._read_pref("practice_mode", DEFAULT_MODE)
        if mode not in PRACTICE_MODES:
            mode = DEFAULT_MODE
        goal = self._read_pref("daily_goal", DEFAULT_DAILY_GOAL)
        try:
            goal = int(goal)
        except (TypeError, ValueError):
            goal = DEFAULT_DAILY_GOAL
        if goal < 1:
            goal = DEFAULT_DAILY_GOAL
        return {"subject": subject, "practiceMode": mode, "dailyGoal": goal}

    @staticmethod
    def _pick_id(ids, exclude_id=None, randomize=False):
        candidates = [qid for qid in ids if qid != exclude_id] or list(ids)
        if not candidates:
            return None
        return random.choice(candidates) if randomize else candidates[0]

    @staticmethod
    def _today_bounds(now=None):
        now = int(time.time()) if now is None else int(now)
        dt = datetime.fromtimestamp(now)
        start = int(datetime(dt.year, dt.month, dt.day).timestamp())
        return start, start + DAY

    @staticmethod
    def _question_filters(subject, topic, difficulty, standalone_only, alias="q"):
        where = []
        params = []
        if subject != "all":
            where.append(f"{alias}.subject = ?")
            params.append(subject)
        if topic is not None:
            where.append(f"{alias}.topic = ?")
            params.append(topic)
        if difficulty is not None:
            where.append(f"{alias}.difficulty = ?")
            params.append(difficulty)
        if standalone_only:
            where.append(f"COALESCE({alias}.material_id, '') = ''")
        clause = " AND ".join(where) if where else "1 = 1"
        return clause, params

    def _apply_mistake_result(self, qid, is_correct, now):
        existing = self._mistake_row(qid)
        if not is_correct:
            if existing is None:
                note = self._note_for(qid)
                self.db.execute(
                    "INSERT INTO mistakes (question_id, wrong_count, streak_correct, "
                    "mastery_state, note, last_wrong_at, next_review_at, updated_at) "
                    "VALUES (?, 1, 0, 'active', ?, ?, ?, ?)",
                    (qid, note, now, now + 600, now),
                )
            else:
                self.db.execute(
                    "UPDATE mistakes SET wrong_count = wrong_count + 1, streak_correct = 0, "
                    "mastery_state = 'active', last_wrong_at = ?, next_review_at = ?, "
                    "updated_at = ? WHERE question_id = ?",
                    (now, now + 600, now, qid),
                )
        elif existing is not None and existing["mastery_state"] == "active":
            streak = int(existing["streak_correct"]) + 1
            mastery = "resolved" if streak >= 2 else "active"
            self.db.execute(
                "UPDATE mistakes SET streak_correct = ?, mastery_state = ?, "
                "next_review_at = ?, updated_at = ? WHERE question_id = ?",
                (streak, mastery, now + 86400, now, qid),
            )

    def _apply_fsrs_result(self, qid, is_correct, now):
        row = self.db.execute(
            "SELECT * FROM question_fsrs WHERE question_id = ?", (qid,)
        ).fetchone()
        memory = None
        if row is not None and row["state"] is not None:
            memory = Memory(
                int(row["state"]),
                None if row["step"] is None else int(row["step"]),
                float(row["stability"]),
                float(row["difficulty"]),
                int(row["last_review"]),
                int(row["reviews"]),
            )
        lapses = int(row["lapses"]) if row is not None else 0
        if not is_correct:
            lapses += 1
        grade = "known" if is_correct else "again"
        existing_due = int(row["due"]) if (row is not None and memory is not None) else 0
        updated, interval = fsrs_review(memory, grade, now, existing_due)
        interval = max(1, int(interval))
        due = now + interval
        self.db.execute(
            "INSERT INTO question_fsrs (question_id, state, step, stability, difficulty, "
            "last_review, reviews, lapses, due) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(question_id) DO UPDATE SET state = excluded.state, "
            "step = excluded.step, stability = excluded.stability, "
            "difficulty = excluded.difficulty, last_review = excluded.last_review, "
            "reviews = excluded.reviews, lapses = excluded.lapses, due = excluded.due",
            (
                qid,
                int(updated.state),
                updated.step,
                float(updated.stability),
                float(updated.difficulty),
                int(updated.last_review),
                int(updated.reviews),
                lapses,
                due,
            ),
        )
        return interval

    @staticmethod
    def _pace_state(elapsed_ms, recommended_seconds):
        rec_ms = max(1, int(recommended_seconds or DEFAULT_RECOMMENDED_SECONDS)) * 1000
        if elapsed_ms <= rec_ms * 0.6:
            return "fast"
        if elapsed_ms <= rec_ms:
            return "normal"
        return "slow"

    def _insert_question(self, subject, topic, difficulty, stem, options, answer, explanation,
                         source, key_point="", recommended_seconds=DEFAULT_RECOMMENDED_SECONDS,
                         material=None, qid=None):
        now = int(time.time())
        qid = qid or self._new_custom_id()
        self.db.execute(
            "INSERT INTO questions "
            "(id, subject, topic, difficulty, stem, options_json, answer, explanation, "
            "source, created_at, updated_at, key_point, recommended_seconds, material_id, "
            "material_order, material_json) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                qid,
                subject,
                topic,
                difficulty,
                stem,
                json.dumps(options, ensure_ascii=False),
                answer,
                explanation,
                source,
                now,
                now,
                key_point,
                recommended_seconds,
                material["id"] if material else "",
                material["order"] if material else 0,
                json.dumps(material, ensure_ascii=False) if material else "",
            ),
        )
        return qid

    # -- summary -----------------------------------------------------------

    def quick_summary(self):
        prefs = self._prefs_public()
        day_start, day_end = self._today_bounds()
        today_done = int(
            self.db.execute(
                "SELECT COUNT(*) FROM attempts WHERE created_at >= ? AND created_at < ?",
                (day_start, day_end),
            ).fetchone()[0]
        )
        daily_goal = int(prefs["dailyGoal"])
        mistake_count = self._count_mistakes("active")
        if prefs["subject"] == "all":
            available = self._total_questions()
        else:
            available = int(
                self.db.execute(
                    "SELECT COUNT(*) FROM questions WHERE subject = ?", (prefs["subject"],)
                ).fetchone()[0]
            )
        return {
            "todayDone": today_done,
            "dailyGoal": daily_goal,
            "goalMet": today_done >= daily_goal,
            "activeMistakes": mistake_count,
            "hasAvailable": available > 0,
        }

    # -- practice ----------------------------------------------------------

    def get_next_question(self, subject=None, mode=None, exclude_id=None, *, topic=None,
                          difficulty=None, standalone_only=False, question_id=None):
        prefs = self._prefs_public()
        chosen_subject = prefs["subject"] if subject is None else _validate_subject(subject, True)
        chosen_mode = prefs["practiceMode"] if mode is None else _validate_mode(mode)
        if exclude_id is not None:
            if not isinstance(exclude_id, str):
                raise ValueError("exclude_id 必须是字符串")
            exclude_id = exclude_id.strip() or None
        topic = _validate_topic_filter(topic)
        difficulty = _validate_difficulty_filter(difficulty)
        if not isinstance(standalone_only, bool):
            standalone_only = bool(standalone_only)

        if question_id is not None:
            qid = _require_id(question_id, "question_id")
            row = self._require_question(qid)
            return {
                "question": self._question_for_practice(row),
                "stats": self.get_stats(),
                "prefs": prefs,
                "emptyReason": None,
            }

        now = int(time.time())
        chosen_id = None
        empty_reason = None
        clause, params = self._question_filters(
            chosen_subject, topic, difficulty, standalone_only, "q"
        )

        if chosen_mode == "smart":
            due_rows = self.db.execute(
                "SELECT q.id FROM mistakes m JOIN questions q ON q.id = m.question_id "
                "WHERE m.mastery_state = 'active' AND m.next_review_at <= ? AND " + clause +
                " ORDER BY m.next_review_at ASC, m.wrong_count DESC, q.id ASC",
                [now, *params],
            ).fetchall()
            chosen_id = self._pick_id([row["id"] for row in due_rows], exclude_id)
            if chosen_id is None:
                unseen_rows = self.db.execute(
                    "SELECT q.id FROM questions q WHERE NOT EXISTS "
                    "(SELECT 1 FROM attempts a WHERE a.question_id = q.id) AND " + clause +
                    " ORDER BY q.id ASC",
                    params,
                ).fetchall()
                chosen_id = self._pick_id([row["id"] for row in unseen_rows], exclude_id)
            if chosen_id is None:
                least_rows = self.db.execute(
                    "SELECT q.id, COALESCE(MAX(a.created_at), 0) AS last_at "
                    "FROM questions q LEFT JOIN attempts a ON a.question_id = q.id "
                    "WHERE " + clause +
                    " GROUP BY q.id ORDER BY last_at ASC, q.id ASC",
                    params,
                ).fetchall()
                chosen_id = self._pick_id([row["id"] for row in least_rows], exclude_id)
            if chosen_id is None:
                empty_reason = "no_questions"
        elif chosen_mode == "mistakes":
            rows = self.db.execute(
                "SELECT q.id FROM mistakes m JOIN questions q ON q.id = m.question_id "
                "WHERE m.mastery_state = 'active' AND " + clause +
                " ORDER BY m.next_review_at ASC, m.wrong_count DESC, q.id ASC",
                params,
            ).fetchall()
            chosen_id = self._pick_id([row["id"] for row in rows], exclude_id)
            if chosen_id is None:
                empty_reason = "no_mistakes"
        elif chosen_mode == "unseen":
            rows = self.db.execute(
                "SELECT q.id FROM questions q WHERE NOT EXISTS "
                "(SELECT 1 FROM attempts a WHERE a.question_id = q.id) AND " + clause +
                " ORDER BY q.id ASC",
                params,
            ).fetchall()
            chosen_id = self._pick_id([row["id"] for row in rows], exclude_id, randomize=True)
            if chosen_id is None:
                empty_reason = "all_seen"
        elif chosen_mode == "favorites":
            rows = self.db.execute(
                "SELECT q.id FROM favorites f JOIN questions q ON q.id = f.question_id "
                "WHERE " + clause +
                " ORDER BY f.created_at DESC, q.id ASC",
                params,
            ).fetchall()
            chosen_id = self._pick_id([row["id"] for row in rows], exclude_id)
            if chosen_id is None:
                empty_reason = "no_favorites"
        else:  # random
            rows = self.db.execute(
                "SELECT q.id FROM questions q WHERE " + clause + " ORDER BY q.id ASC",
                params,
            ).fetchall()
            chosen_id = self._pick_id([row["id"] for row in rows], exclude_id, randomize=True)
            if chosen_id is None:
                empty_reason = "no_questions"

        question = None
        if chosen_id is not None:
            row = self.db.execute("SELECT * FROM questions WHERE id = ?", (chosen_id,)).fetchone()
            if row is not None:
                question = self._question_for_practice(row)
        return {
            "question": question,
            "stats": self.get_stats(),
            "prefs": prefs,
            "emptyReason": empty_reason,
        }

    def submit_answer(self, question_id, chosen, elapsed_ms=0, mode=None):
        qid = _require_id(question_id)
        option = _normalize_choice(chosen)
        elapsed = _as_int(0 if elapsed_ms is None else elapsed_ms, "elapsed_ms", 0, 10**9)
        prefs = self._prefs_public()
        practice_mode = prefs["practiceMode"] if mode is None else _validate_mode(mode)
        row = self._require_question(qid)
        correct_answer = str(row["answer"]).strip().upper()
        is_correct = option == correct_answer
        now = int(time.time())
        self.db.execute(
            "INSERT INTO attempts (question_id, chosen, is_correct, elapsed_ms, mode, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (qid, option, 1 if is_correct else 0, elapsed, practice_mode, now),
        )
        self._apply_mistake_result(qid, is_correct, now)
        next_interval = self._apply_fsrs_result(qid, is_correct, now)
        self.db.commit()
        mistake_row = self._mistake_row(qid)
        recommended = int(
            row["recommended_seconds"]
            if row["recommended_seconds"] is not None
            else DEFAULT_RECOMMENDED_SECONDS
        )
        return {
            "questionId": qid,
            "chosen": option,
            "correctAnswer": correct_answer,
            "isCorrect": is_correct,
            "explanation": row["explanation"],
            "keyPoint": row["key_point"] or "",
            "recommendedSeconds": recommended,
            "elapsedMs": elapsed,
            "paceState": self._pace_state(elapsed, recommended),
            "note": self._note_for(qid),
            "nextReviewSeconds": int(next_interval),
            "mistake": self._mistake_dict(mistake_row),
            "stats": self.get_stats(),
        }

    def save_note(self, question_id, note):
        qid = _require_id(question_id)
        self._require_question(qid)
        cleaned = _validate_note(note)
        now = int(time.time())
        self.db.execute(
            "INSERT INTO question_notes (question_id, note, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(question_id) DO UPDATE SET note = excluded.note, "
            "updated_at = excluded.updated_at",
            (qid, cleaned, now),
        )
        existing = self._mistake_row(qid)
        if existing is not None:
            self.db.execute(
                "UPDATE mistakes SET note = ?, updated_at = ? WHERE question_id = ?",
                (cleaned, now, qid),
            )
        self.db.commit()
        return {"questionId": qid, "note": cleaned, "updatedAt": now}

    def toggle_favorite(self, question_id):
        qid = _require_id(question_id)
        self._require_question(qid)
        exists = self.db.execute(
            "SELECT 1 FROM favorites WHERE question_id = ?", (qid,)
        ).fetchone()
        if exists is None:
            self.db.execute(
                "INSERT INTO favorites (question_id, created_at) VALUES (?, ?)",
                (qid, int(time.time())),
            )
            is_favorite = True
        else:
            self.db.execute("DELETE FROM favorites WHERE question_id = ?", (qid,))
            is_favorite = False
        self.db.commit()
        return {"questionId": qid, "isFavorite": is_favorite}

    def get_stats(self):
        prefs = self._prefs_public()
        now = int(time.time())
        day_start, day_end = self._today_bounds(now)
        today_row = self.db.execute(
            "SELECT COUNT(*) AS done, COALESCE(SUM(is_correct), 0) AS correct "
            "FROM attempts WHERE created_at >= ? AND created_at < ?",
            (day_start, day_end),
        ).fetchone()
        today_done = int(today_row["done"] or 0)
        today_correct = int(today_row["correct"] or 0)
        attempts_row = self.db.execute(
            "SELECT COUNT(*) AS total, COALESCE(SUM(is_correct), 0) AS correct, "
            "COALESCE(SUM(elapsed_ms), 0) AS total_ms FROM attempts"
        ).fetchone()
        total_attempts = int(attempts_row["total"] or 0)
        overall_correct = int(attempts_row["correct"] or 0)
        total_ms = int(attempts_row["total_ms"] or 0)

        recent_rows = self.db.execute(
            "SELECT is_correct FROM attempts ORDER BY id DESC LIMIT 50"
        ).fetchall()
        recent_total = len(recent_rows)
        recent_correct = sum(int(item["is_correct"] or 0) for item in recent_rows)
        latest_rows = self.db.execute(
            "SELECT a.is_correct FROM attempts a JOIN "
            "(SELECT question_id, MAX(id) AS max_id FROM attempts GROUP BY question_id) latest "
            "ON latest.max_id = a.id"
        ).fetchall()
        distinct_total = len(latest_rows)
        distinct_correct = sum(int(item["is_correct"] or 0) for item in latest_rows)

        by_subject = []
        for subject in SUBJECTS:
            total = int(
                self.db.execute(
                    "SELECT COUNT(*) FROM questions WHERE subject = ?", (subject,)
                ).fetchone()[0]
            )
            attempted = int(
                self.db.execute(
                    "SELECT COUNT(DISTINCT a.question_id) FROM attempts a "
                    "JOIN questions q ON q.id = a.question_id WHERE q.subject = ?",
                    (subject,),
                ).fetchone()[0]
            )
            correct = int(
                self.db.execute(
                    "SELECT COUNT(DISTINCT a.question_id) FROM attempts a "
                    "JOIN questions q ON q.id = a.question_id "
                    "WHERE q.subject = ? AND a.is_correct = 1",
                    (subject,),
                ).fetchone()[0]
            )
            active = int(
                self.db.execute(
                    "SELECT COUNT(*) FROM mistakes m JOIN questions q ON q.id = m.question_id "
                    "WHERE q.subject = ? AND m.mastery_state = 'active'",
                    (subject,),
                ).fetchone()[0]
            )
            attempt_row = self.db.execute(
                "SELECT COUNT(*) AS cnt, COALESCE(SUM(a.is_correct), 0) AS cor, "
                "COALESCE(SUM(a.elapsed_ms), 0) AS ms FROM attempts a "
                "JOIN questions q ON q.id = a.question_id WHERE q.subject = ?",
                (subject,),
            ).fetchone()
            attempt_count = int(attempt_row["cnt"] or 0)
            attempt_correct = int(attempt_row["cor"] or 0)
            attempt_ms = int(attempt_row["ms"] or 0)
            rec_row = self.db.execute(
                "SELECT AVG(recommended_seconds) AS rec FROM questions WHERE subject = ?",
                (subject,),
            ).fetchone()
            rec_avg = rec_row["rec"] if rec_row is not None else None
            by_subject.append(
                {
                    "subject": subject,
                    "name": SUBJECT_NAMES[subject],
                    "total": total,
                    "attempted": attempted,
                    "correct": correct,
                    "accuracy": round(correct / attempted * 100, 1) if attempted else 0.0,
                    "activeMistakes": active,
                    "attemptCount": attempt_count,
                    "attemptAccuracy": (
                        round(attempt_correct / attempt_count * 100, 1) if attempt_count else 0.0
                    ),
                    "avgSeconds": (
                        round(attempt_ms / attempt_count / 1000, 1) if attempt_count else 0.0
                    ),
                    "recommendedSeconds": int(round(rec_avg)) if rec_avg is not None else 0,
                }
            )

        topics_by_subject = self._topics_by_subject()

        heatmap = self._heatmap(now, day_end)
        mock_history = self._mock_history()

        return {
            "todayDone": today_done,
            "todayCorrect": today_correct,
            "todayAccuracy": round(today_correct / today_done * 100, 1) if today_done else 0.0,
            "dailyGoal": prefs["dailyGoal"],
            "totalQuestions": self._total_questions(),
            "totalAttempts": total_attempts,
            "overallAccuracy": (
                round(overall_correct / total_attempts * 100, 1) if total_attempts else 0.0
            ),
            "recent50Accuracy": (
                round(recent_correct / recent_total * 100, 1) if recent_total else 0.0
            ),
            "trueOverallAccuracy": (
                round(distinct_correct / distinct_total * 100, 1) if distinct_total else 0.0
            ),
            "avgSeconds": round(total_ms / total_attempts / 1000, 1) if total_attempts else 0.0,
            "activeMistakes": self._count_mistakes("active"),
            "resolvedMistakes": self._count_mistakes("resolved"),
            "favoriteCount": int(self.db.execute("SELECT COUNT(*) FROM favorites").fetchone()[0]),
            "notedCount": self._count_notes(),
            "bySubject": by_subject,
            "topicsBySubject": topics_by_subject,
            "weakTopics": self._weak_topics(topics_by_subject),
            "heatmap": heatmap,
            "mockHistory": mock_history,
            "prefs": prefs,
        }

    def _topics_by_subject(self):
        qrows = self.db.execute(
            "SELECT subject, topic, COUNT(*) AS total, AVG(recommended_seconds) AS rec "
            "FROM questions GROUP BY subject, topic ORDER BY subject ASC, topic ASC"
        ).fetchall()
        arows = self.db.execute(
            "SELECT q.subject AS subject, q.topic AS topic, COUNT(*) AS cnt, "
            "COALESCE(SUM(a.is_correct), 0) AS correct, COALESCE(SUM(a.elapsed_ms), 0) AS ms "
            "FROM attempts a JOIN questions q ON q.id = a.question_id "
            "GROUP BY q.subject, q.topic"
        ).fetchall()
        drows = self.db.execute(
            "SELECT q.subject AS subject, q.topic AS topic, COUNT(DISTINCT a.question_id) AS attempted, "
            "COUNT(DISTINCT CASE WHEN a.is_correct = 1 THEN a.question_id END) AS correct "
            "FROM attempts a JOIN questions q ON q.id = a.question_id GROUP BY q.subject, q.topic"
        ).fetchall()
        mrows = self.db.execute(
            "SELECT q.subject AS subject, q.topic AS topic, COUNT(*) AS active "
            "FROM mistakes m JOIN questions q ON q.id = m.question_id "
            "WHERE m.mastery_state = 'active' GROUP BY q.subject, q.topic"
        ).fetchall()
        attempts_map = {
            (row["subject"], row["topic"]): row for row in arows
        }
        distinct_map = {
            (row["subject"], row["topic"]): row for row in drows
        }
        mistake_map = {
            (row["subject"], row["topic"]): int(row["active"] or 0) for row in mrows
        }
        grouped = {subject: [] for subject in SUBJECTS}
        for row in qrows:
            subject = row["subject"]
            topic = row["topic"]
            key = (subject, topic)
            attempt_row = attempts_map.get(key)
            distinct_row = distinct_map.get(key)
            attempt_count = int(attempt_row["cnt"] or 0) if attempt_row is not None else 0
            attempt_correct = int(attempt_row["correct"] or 0) if attempt_row is not None else 0
            attempt_ms = int(attempt_row["ms"] or 0) if attempt_row is not None else 0
            attempted = int(distinct_row["attempted"] or 0) if distinct_row is not None else 0
            correct = int(distinct_row["correct"] or 0) if distinct_row is not None else 0
            rec_avg = row["rec"]
            grouped.setdefault(subject, []).append(
                {
                    "subject": subject,
                    "subjectName": SUBJECT_NAMES.get(subject, subject),
                    "topic": topic,
                    "total": int(row["total"] or 0),
                    "attempted": attempted,
                    "correct": correct,
                    "accuracy": round(correct / attempted * 100, 1) if attempted else 0.0,
                    "activeMistakes": int(mistake_map.get(key, 0)),
                    "attemptCount": attempt_count,
                    "correctCount": attempt_correct,
                    "attemptAccuracy": (
                        round(attempt_correct / attempt_count * 100, 1) if attempt_count else 0.0
                    ),
                    "avgSeconds": (
                        round(attempt_ms / attempt_count / 1000, 1) if attempt_count else 0.0
                    ),
                    "recommendedSeconds": int(round(rec_avg)) if rec_avg is not None else 0,
                }
            )
        return grouped

    @staticmethod
    def _weak_topics(topics_by_subject):
        weak = []
        for subject in SUBJECTS:
            for item in topics_by_subject.get(subject, []):
                if item["attemptCount"] <= 0:
                    continue
                if item["attemptAccuracy"] >= 100 and item["activeMistakes"] == 0:
                    continue
                entry = dict(item)
                entry["wrongCount"] = max(0, entry["attemptCount"] - entry["correctCount"])
                entry["accuracy"] = entry["attemptAccuracy"]
                weak.append(entry)
        weak.sort(key=lambda item: (item["attemptAccuracy"], -item["attemptCount"], item["topic"]))
        return weak[:8]

    def _heatmap(self, now, day_end):
        today = datetime.fromtimestamp(now).date()
        start_date = today - timedelta(days=HEATMAP_DAYS - 1)
        start_ts = int(datetime(start_date.year, start_date.month, start_date.day).timestamp())
        rows = self.db.execute(
            "SELECT created_at, is_correct FROM attempts WHERE created_at >= ? AND created_at < ?",
            (start_ts, day_end),
        ).fetchall()
        buckets = {}
        for row in rows:
            day = datetime.fromtimestamp(int(row["created_at"])).date().isoformat()
            bucket = buckets.setdefault(day, [0, 0])
            bucket[0] += 1
            bucket[1] += int(row["is_correct"] or 0)
        heatmap = []
        for offset in range(HEATMAP_DAYS):
            day = (start_date + timedelta(days=offset)).isoformat()
            count, correct = buckets.get(day, (0, 0))
            heatmap.append({"date": day, "count": count, "correct": correct})
        return heatmap

    def _mock_history(self):
        rows = self.db.execute(
            "SELECT * FROM mock_sessions WHERE status = 'finished' "
            "ORDER BY finished_at DESC, created_at DESC LIMIT 20"
        ).fetchall()
        history = []
        for row in rows:
            total = int(row["total_count"] or 0)
            correct = int(row["correct_count"] or 0)
            subject = row["subject"]
            history.append(
                {
                    "id": row["id"],
                    "sessionId": row["id"],
                    "title": row["title"],
                    "preset": row["preset"],
                    "subject": subject,
                    "subjectName": "综合" if subject == "all" else SUBJECT_NAMES.get(subject, subject),
                    "durationSec": int(row["duration_sec"] or 0),
                    "elapsedMs": int(row["elapsed_ms"] or 0),
                    "score": int(row["score"] or 0),
                    "correctCount": correct,
                    "totalCount": total,
                    "accuracy": round(correct / total * 100, 1) if total else 0.0,
                    "status": row["status"],
                    "createdAt": int(row["created_at"] or 0),
                    "finishedAt": int(row["finished_at"] or 0),
                }
            )
        return history

    # -- mistake book ------------------------------------------------------

    def list_mistakes(self, subject="all", state="active", search="", limit=100, offset=0,
                      scope="mistakes"):
        subject = _validate_subject(subject, True)
        state = _validate_state(state, allow_all=True)
        search = _validate_search(search)
        limit = _as_int(limit, "limit", 1, 500)
        offset = _as_int(offset, "offset", 0, 10**7)
        if not isinstance(scope, str) or scope.strip() not in NOTE_SCOPES:
            raise ValueError(f"不支持的列表范围: {scope}")
        scope = scope.strip()

        active_count = self._count_mistakes("active")
        resolved_count = self._count_mistakes("resolved")
        favorite_count = int(self.db.execute("SELECT COUNT(*) FROM favorites").fetchone()[0])
        noted_count = self._count_notes()

        if scope == "mistakes":
            where = ["1 = 1"]
            params = []
            if subject != "all":
                where.append("q.subject = ?")
                params.append(subject)
            if state != "all":
                where.append("m.mastery_state = ?")
                params.append(state)
            if search:
                pattern = _like_pattern(search)
                where.append(
                    "(q.stem LIKE ? ESCAPE '\\' OR q.topic LIKE ? ESCAPE '\\' "
                    "OR q.explanation LIKE ? ESCAPE '\\' OR q.id LIKE ? ESCAPE '\\' "
                    "OR COALESCE(m.note, '') LIKE ? ESCAPE '\\')"
                )
                params.extend([pattern] * 5)
            where_sql = " AND ".join(where)
            total = int(
                self.db.execute(
                    "SELECT COUNT(*) FROM mistakes m JOIN questions q ON q.id = m.question_id "
                    "WHERE " + where_sql,
                    params,
                ).fetchone()[0]
            )
            rows = self.db.execute(
                "SELECT q.*, m.wrong_count, m.streak_correct, m.mastery_state, m.note, "
                "m.last_wrong_at, m.next_review_at, m.updated_at AS mistake_updated_at "
                "FROM mistakes m JOIN questions q ON q.id = m.question_id "
                "WHERE " + where_sql +
                " ORDER BY CASE m.mastery_state WHEN 'active' THEN 0 ELSE 1 END, "
                "m.next_review_at ASC, m.wrong_count DESC, q.id ASC LIMIT ? OFFSET ?",
                [*params, limit, offset],
            ).fetchall()
            items = []
            for row in rows:
                item = self._question_full(row)
                item.update(
                    {
                        "wrongCount": int(row["wrong_count"]),
                        "streakCorrect": int(row["streak_correct"]),
                        "masteryState": row["mastery_state"],
                        "note": self._note_for(row["id"]) or row["note"],
                        "lastWrongAt": int(row["last_wrong_at"]),
                        "nextReviewAt": int(row["next_review_at"]),
                        "updatedAt": int(row["mistake_updated_at"]),
                    }
                )
                items.append(item)
            return {
                "items": items,
                "total": total,
                "activeCount": active_count,
                "resolvedCount": resolved_count,
                "favoriteCount": favorite_count,
                "notedCount": noted_count,
                "scope": scope,
            }

        if scope == "favorites":
            where = ["1 = 1"]
            params = []
            if subject != "all":
                where.append("q.subject = ?")
                params.append(subject)
            if search:
                pattern = _like_pattern(search)
                where.append(
                    "(q.stem LIKE ? ESCAPE '\\' OR q.topic LIKE ? ESCAPE '\\' "
                    "OR q.explanation LIKE ? ESCAPE '\\' OR q.id LIKE ? ESCAPE '\\')"
                )
                params.extend([pattern] * 4)
            where_sql = " AND ".join(where)
            total = int(
                self.db.execute(
                    "SELECT COUNT(*) FROM favorites f JOIN questions q ON q.id = f.question_id "
                    "WHERE " + where_sql,
                    params,
                ).fetchone()[0]
            )
            rows = self.db.execute(
                "SELECT q.*, f.created_at AS favorited_at "
                "FROM favorites f JOIN questions q ON q.id = f.question_id "
                "WHERE " + where_sql +
                " ORDER BY f.created_at DESC, q.id ASC LIMIT ? OFFSET ?",
                [*params, limit, offset],
            ).fetchall()
            items = []
            for row in rows:
                item = self._question_full(row)
                item["isFavorite"] = True
                item["favoritedAt"] = int(row["favorited_at"] or 0)
                items.append(item)
            return {
                "items": items,
                "total": total,
                "activeCount": active_count,
                "resolvedCount": resolved_count,
                "favoriteCount": favorite_count,
                "notedCount": noted_count,
                "scope": scope,
            }

        # scope == "notes"
        where = ["TRIM(n.note) != ''"]
        params = []
        if subject != "all":
            where.append("q.subject = ?")
            params.append(subject)
        if search:
            pattern = _like_pattern(search)
            where.append(
                "(q.stem LIKE ? ESCAPE '\\' OR q.topic LIKE ? ESCAPE '\\' "
                "OR q.explanation LIKE ? ESCAPE '\\' OR q.id LIKE ? ESCAPE '\\' "
                "OR n.note LIKE ? ESCAPE '\\')"
            )
            params.extend([pattern] * 5)
        where_sql = " AND ".join(where)
        total = int(
            self.db.execute(
                "SELECT COUNT(*) FROM question_notes n JOIN questions q ON q.id = n.question_id "
                "WHERE " + where_sql,
                params,
            ).fetchone()[0]
        )
        rows = self.db.execute(
            "SELECT q.*, n.note AS saved_note, n.updated_at AS note_updated_at "
            "FROM question_notes n JOIN questions q ON q.id = n.question_id "
            "WHERE " + where_sql +
            " ORDER BY n.updated_at DESC, q.id ASC LIMIT ? OFFSET ?",
            [*params, limit, offset],
        ).fetchall()
        items = []
        for row in rows:
            item = self._question_full(row)
            item["note"] = row["saved_note"]
            item["noteUpdatedAt"] = int(row["note_updated_at"] or 0)
            items.append(item)
        return {
            "items": items,
            "total": total,
            "activeCount": active_count,
            "resolvedCount": resolved_count,
            "favoriteCount": favorite_count,
            "notedCount": noted_count,
            "scope": scope,
        }

    def update_mistake(self, question_id, note=None, state=None):
        qid = _require_id(question_id)
        existing = self._mistake_row(qid)
        if existing is None:
            raise ValueError("错题记录不存在")
        updates = []
        params = []
        now = int(time.time())
        cleaned_note = None
        if note is not None:
            if not isinstance(note, str):
                raise ValueError("笔记必须是字符串")
            cleaned_note = note.strip()
            if len(cleaned_note) > 2000:
                raise ValueError("笔记过长（最多 2000 字）")
            updates.append("note = ?")
            params.append(cleaned_note)
        if state is not None:
            target = _validate_state(state, allow_all=False)
            updates.append("mastery_state = ?")
            params.append(target)
            if target == "active" and existing["mastery_state"] != "active":
                updates.append("streak_correct = ?")
                params.append(0)
                updates.append("next_review_at = ?")
                params.append(now)
        updates.append("updated_at = ?")
        params.append(now)
        self.db.execute(
            "UPDATE mistakes SET " + ", ".join(updates) + " WHERE question_id = ?",
            [*params, qid],
        )
        if cleaned_note is not None:
            self.db.execute(
                "INSERT INTO question_notes (question_id, note, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(question_id) DO UPDATE SET note = excluded.note, "
                "updated_at = excluded.updated_at",
                (qid, cleaned_note, now),
            )
        self.db.commit()
        return {
            "mistake": self._mistake_dict(self._mistake_row(qid)),
            "activeCount": self._count_mistakes("active"),
            "resolvedCount": self._count_mistakes("resolved"),
        }

    def remove_mistake(self, question_id):
        qid = _require_id(question_id)
        self.db.execute("DELETE FROM mistakes WHERE question_id = ?", (qid,))
        self.db.commit()
        return {
            "ok": True,
            "activeCount": self._count_mistakes("active"),
            "resolvedCount": self._count_mistakes("resolved"),
        }

    # -- question bank -----------------------------------------------------

    def list_questions(
        self, subject="all", search="", source="all", favorite_only=False, limit=100, offset=0,
        topic="all", difficulty=0
    ):
        subject = _validate_subject(subject, True)
        source = _validate_source(source)
        search = _validate_search(search)
        if not isinstance(favorite_only, bool):
            raise ValueError("favorite_only 必须是布尔值")
        limit = _as_int(limit, "limit", 1, 500)
        offset = _as_int(offset, "offset", 0, 10**7)
        topic = _validate_topic_filter(topic)
        difficulty = _validate_difficulty_filter(difficulty)
        where = ["1 = 1"]
        params = []
        if subject != "all":
            where.append("q.subject = ?")
            params.append(subject)
        if source != "all":
            where.append("q.source = ?")
            params.append(source)
        if favorite_only:
            where.append("EXISTS (SELECT 1 FROM favorites f WHERE f.question_id = q.id)")
        if topic is not None:
            where.append("q.topic = ?")
            params.append(topic)
        if difficulty is not None:
            where.append("q.difficulty = ?")
            params.append(difficulty)
        if search:
            pattern = _like_pattern(search)
            where.append(
                "(q.stem LIKE ? ESCAPE '\\' OR q.topic LIKE ? ESCAPE '\\' "
                "OR q.explanation LIKE ? ESCAPE '\\' OR q.id LIKE ? ESCAPE '\\')"
            )
            params.extend([pattern] * 4)
        where_sql = " AND ".join(where)
        total = int(
            self.db.execute(
                "SELECT COUNT(*) FROM questions q WHERE " + where_sql, params
            ).fetchone()[0]
        )
        rows = self.db.execute(
            "SELECT q.* FROM questions q WHERE " + where_sql +
            " ORDER BY CASE q.source WHEN 'custom' THEN 0 ELSE 1 END, q.id ASC "
            "LIMIT ? OFFSET ?",
            [*params, limit, offset],
        ).fetchall()
        items = []
        for row in rows:
            attempt_count = int(
                self.db.execute(
                    "SELECT COUNT(*) FROM attempts WHERE question_id = ?", (row["id"],)
                ).fetchone()[0]
            )
            mistake = self._mistake_row(row["id"])
            item = self._question_full(row)
            item.update(
                {
                    "createdAt": int(row["created_at"]),
                    "updatedAt": int(row["updated_at"]),
                    "attemptCount": attempt_count,
                    "wrongCount": int(mistake["wrong_count"]) if mistake else 0,
                    "mistakeState": mistake["mastery_state"] if mistake else None,
                }
            )
            items.append(item)
        counts = {"all": self._total_questions()}
        for name in SUBJECTS:
            counts[name] = int(
                self.db.execute(
                    "SELECT COUNT(*) FROM questions WHERE subject = ?", (name,)
                ).fetchone()[0]
            )
        if subject == "all":
            topic_rows = self.db.execute(
                "SELECT DISTINCT topic FROM questions ORDER BY topic ASC"
            ).fetchall()
        else:
            topic_rows = self.db.execute(
                "SELECT DISTINCT topic FROM questions WHERE subject = ? ORDER BY topic ASC",
                (subject,),
            ).fetchall()
        topics = [row["topic"] for row in topic_rows]
        return {
            "items": items,
            "total": total,
            "countsBySubject": counts,
            "topics": topics,
        }

    def _new_custom_id(self):
        for _ in range(32):
            candidate = "custom-" + uuid.uuid4().hex[:8]
            exists = self.db.execute(
                "SELECT 1 FROM questions WHERE id = ?", (candidate,)
            ).fetchone()
            if exists is None:
                return candidate
        return "custom-" + uuid.uuid4().hex[:12]

    @staticmethod
    def _validate_topic_input(topic):
        if topic is None or (isinstance(topic, str) and not topic.strip()):
            return "自定义"
        if not isinstance(topic, str):
            raise ValueError("考点必须是字符串")
        topic = topic.strip()
        if len(topic) > 100:
            raise ValueError("考点过长（最多 100 字）")
        return topic

    @staticmethod
    def _validate_explanation_input(explanation):
        if explanation is None:
            return ""
        if not isinstance(explanation, str):
            raise ValueError("解析必须是字符串")
        explanation = explanation.strip()
        if len(explanation) > 20000:
            raise ValueError("解析过长（最多 20000 字）")
        return explanation

    def add_question(
        self, subject, stem, options, answer, explanation="", topic="自定义", difficulty=2,
        key_point="", recommended_seconds=DEFAULT_RECOMMENDED_SECONDS
    ):
        subject = _validate_subject(subject, allow_all=False)
        stem = _require_text(stem, "题干", 12000)
        option_list = _parse_options(options)
        answer = _normalize_choice(answer, "正确答案")
        explanation = self._validate_explanation_input(explanation)
        topic = self._validate_topic_input(topic)
        difficulty = _as_int(difficulty, "难度", 1, 3)
        key_point = _validate_key_point(key_point)
        recommended_seconds = _validate_recommended_seconds(recommended_seconds)
        qid = self._insert_question(
            subject, topic, difficulty, stem, option_list, answer, explanation, "custom",
            key_point=key_point, recommended_seconds=recommended_seconds,
        )
        self.db.commit()
        row = self._require_question(qid)
        return {"question": self._question_full(row), "totalQuestions": self._total_questions()}

    def update_question(
        self, question_id, subject=None, stem=None, options=None, answer=None,
        explanation=None, topic=None, difficulty=None, key_point=None,
        recommended_seconds=None
    ):
        qid = _require_id(question_id)
        row = self._require_question(qid)
        if row["source"] != "custom":
            raise ValueError("内置题目不可修改")
        new_subject = row["subject"] if subject is None else _validate_subject(
            subject, allow_all=False
        )
        new_stem = row["stem"] if stem is None else _require_text(stem, "题干", 12000)
        new_options = _load_options(row["options_json"]) if options is None else _parse_options(
            options
        )
        new_answer = row["answer"] if answer is None else _normalize_choice(answer, "正确答案")
        new_explanation = (
            row["explanation"] if explanation is None
            else self._validate_explanation_input(explanation)
        )
        new_topic = row["topic"] if topic is None else self._validate_topic_input(topic)
        new_difficulty = (
            int(row["difficulty"]) if difficulty is None else _as_int(difficulty, "难度", 1, 3)
        )
        new_key_point = (
            row["key_point"] or "" if key_point is None else _validate_key_point(key_point)
        )
        new_recommended = (
            int(row["recommended_seconds"] or DEFAULT_RECOMMENDED_SECONDS)
            if recommended_seconds is None else _validate_recommended_seconds(recommended_seconds)
        )
        now = int(time.time())
        self.db.execute(
            "UPDATE questions SET subject = ?, topic = ?, difficulty = ?, stem = ?, "
            "options_json = ?, answer = ?, explanation = ?, key_point = ?, "
            "recommended_seconds = ?, updated_at = ? WHERE id = ?",
            (
                new_subject,
                new_topic,
                new_difficulty,
                new_stem,
                json.dumps(new_options, ensure_ascii=False),
                new_answer,
                new_explanation,
                new_key_point,
                new_recommended,
                now,
                qid,
            ),
        )
        self.db.commit()
        return {
            "question": self._question_full(self._require_question(qid)),
            "totalQuestions": self._total_questions(),
        }

    def delete_question(self, question_id):
        qid = _require_id(question_id)
        row = self._require_question(qid)
        if row["source"] != "custom":
            raise ValueError("内置题目不可删除")
        self.db.execute("DELETE FROM attempts WHERE question_id = ?", (qid,))
        self.db.execute("DELETE FROM mistakes WHERE question_id = ?", (qid,))
        self.db.execute("DELETE FROM favorites WHERE question_id = ?", (qid,))
        self.db.execute("DELETE FROM question_notes WHERE question_id = ?", (qid,))
        self.db.execute("DELETE FROM question_fsrs WHERE question_id = ?", (qid,))
        self.db.execute("DELETE FROM questions WHERE id = ?", (qid,))
        self.db.commit()
        return {"ok": True, "totalQuestions": self._total_questions()}

    def import_questions(self, items):
        if isinstance(items, str):
            text = items.strip()
            if not text:
                raise ValueError("导入内容不能为空")
            try:
                parsed = json.loads(text)
            except Exception as error:
                raise ValueError(f"JSON 格式不正确: {error}") from None
            items = parsed
        if isinstance(items, dict) and isinstance(items.get("items"), list):
            items = items["items"]
        if isinstance(items, dict):
            items = [items]
        if not isinstance(items, list):
            raise ValueError("导入内容必须为题目列表")

        imported = 0
        skipped = 0
        errors = []
        for index, item in enumerate(items, 1):
            try:
                if not isinstance(item, dict):
                    raise ValueError("题目必须为 JSON 对象")
                subject = _validate_subject(item.get("subject"), allow_all=False)
                stem = _require_text(item.get("stem"), "题干", 12000)
                option_list = _parse_options(item.get("options"))
                answer = _normalize_choice(item.get("answer"), "正确答案")
                explanation = self._validate_explanation_input(item.get("explanation", ""))
                topic = self._validate_topic_input(item.get("topic", "自定义"))
                difficulty = _as_int(item.get("difficulty", 2), "难度", 1, 3)
                key_point = _validate_key_point(
                    item.get("keyPoint", item.get("key_point", ""))
                )
                recommended_seconds = _validate_recommended_seconds(
                    item.get("recommendedSeconds", item.get("recommended_seconds"))
                )
                material = _build_material(item)
            except ValueError as error:
                skipped += 1
                errors.append(f"第 {index} 条：{error}")
                continue
            self._insert_question(
                subject, topic, difficulty, stem, option_list, answer, explanation, "custom",
                key_point=key_point, recommended_seconds=recommended_seconds,
                material=material,
            )
            imported += 1
        self.db.commit()
        return {
            "imported": imported,
            "skipped": skipped,
            "errors": errors,
            "totalQuestions": self._total_questions(),
        }

    # -- pasted text parser ------------------------------------------------

    _Q_START_RE = re.compile(
        r"^\s*(?:第\s*(\d{1,4})\s*题\s*[:：\.、．]?|(\d{1,4})\s*[\.．、:：\)）]\s*)(.*)$"
    )
    _OPTION_RE = re.compile(r"^([A-Da-d])\s*[\.．、:：\)）]\s*(.+)$")
    _ANSWER_RE = re.compile(
        r"^(?:【?\s*(?:正确|参考)?答案\s*】?)\s*[:：]?\s*([A-Da-d])(?![A-Za-z])\s*(.*)$"
    )
    _EXPLAIN_RE = re.compile(r"^(?:【?\s*(?:解析|详解|解)\s*】?)\s*[:：]?\s*(.*)$")
    _KEYPOINT_RE = re.compile(
        r"^(?:【?\s*(?:技巧|考点|秒杀技巧|秒杀|核心技巧|切入点|技巧/考点)\s*】?)\s*[:：]?\s*(.*)$"
    )

    @staticmethod
    def _clean_parse_line(line):
        text = line.replace("\ufeff", "").strip()
        if not text:
            return ""
        if text.startswith("#"):
            text = text.lstrip("#").strip()
        text = text.replace("**", "")
        text = re.sub(r"^[>*\-•]\s*", "", text).strip()
        return text

    def parse_text_questions(self, raw_text, default_subject="commonsense", default_topic="真题导入"):
        if not isinstance(raw_text, str) or not raw_text.strip():
            raise ValueError("粘贴文本不能为空")
        subject = _validate_subject(default_subject, allow_all=False)
        topic = self._validate_topic_input(default_topic)

        blocks = []
        current = None
        mode = None
        current_option = None
        implicit_number = 0

        def flush():
            if current is not None and (current["stem"].strip() or current["options"]):
                blocks.append(current)

        for raw_line in raw_text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
            line = self._clean_parse_line(raw_line)
            if not line:
                continue

            option_match = self._OPTION_RE.match(line)
            is_structured = (
                option_match is not None
                or self._ANSWER_RE.match(line) is not None
                or self._EXPLAIN_RE.match(line) is not None
                or self._KEYPOINT_RE.match(line) is not None
            )
            start_match = None if is_structured else self._Q_START_RE.match(line)

            if start_match is not None:
                flush()
                implicit_number += 1
                number = start_match.group(1) or start_match.group(2) or str(implicit_number)
                current = {
                    "num": number,
                    "stem": (start_match.group(3) or "").strip(),
                    "options": {},
                    "answer": "",
                    "explanation": "",
                    "key_point": "",
                }
                mode = "stem"
                current_option = None
                continue

            if current is None:
                implicit_number += 1
                current = {
                    "num": str(implicit_number),
                    "stem": line,
                    "options": {},
                    "answer": "",
                    "explanation": "",
                    "key_point": "",
                }
                mode = "stem"
                current_option = None
                continue

            if option_match is not None:
                key = option_match.group(1).upper()
                current["options"][key] = option_match.group(2).strip()
                current_option = key
                mode = "option"
                continue

            answer_match = self._ANSWER_RE.match(line)
            if answer_match is not None:
                current["answer"] = answer_match.group(1).upper()
                remainder = (answer_match.group(2) or "").strip()
                mode = None
                if remainder:
                    exp_match = self._EXPLAIN_RE.match(remainder)
                    if exp_match is not None:
                        current["explanation"] = exp_match.group(1).strip()
                        mode = "explanation"
                    else:
                        kp_match = self._KEYPOINT_RE.match(remainder)
                        if kp_match is not None:
                            current["key_point"] = kp_match.group(1).strip()
                            mode = "keypoint"
                continue

            explain_match = self._EXPLAIN_RE.match(line)
            if explain_match is not None:
                text = explain_match.group(1).strip()
                current["explanation"] = (
                    (current["explanation"] + " " + text).strip() if current["explanation"] else text
                )
                mode = "explanation"
                continue

            keypoint_match = self._KEYPOINT_RE.match(line)
            if keypoint_match is not None:
                text = keypoint_match.group(1).strip()
                current["key_point"] = (
                    (current["key_point"] + " " + text).strip() if current["key_point"] else text
                )
                mode = "keypoint"
                continue

            if mode == "stem":
                current["stem"] = (current["stem"] + " " + line).strip()
            elif mode == "option" and current_option is not None:
                current["options"][current_option] = (
                    current["options"][current_option] + " " + line
                ).strip()
            elif mode == "explanation":
                current["explanation"] = (current["explanation"] + " " + line).strip()
            elif mode == "keypoint":
                current["key_point"] = (current["key_point"] + " " + line).strip()
            else:
                # Text after answer without a marker: keep it as explanation.
                current["explanation"] = (current["explanation"] + " " + line).strip()
                mode = "explanation"
        flush()

        items = []
        errors = []
        for block in blocks:
            number = block["num"]
            stem = block["stem"].strip()
            missing = [key for key in ANSWER_KEYS if not block["options"].get(key, "").strip()]
            if not stem:
                errors.append(f"第 {number} 题：题干为空")
                continue
            if missing:
                errors.append(f"第 {number} 题：缺少选项 {'、'.join(missing)}")
                continue
            if block["answer"] not in ANSWER_KEYS:
                errors.append(f"第 {number} 题：缺少有效答案")
                continue
            items.append(
                {
                    "subject": subject,
                    "topic": topic,
                    "difficulty": 2,
                    "recommendedSeconds": DEFAULT_RECOMMENDED_SECONDS,
                    "stem": stem,
                    "options": [
                        {"key": key, "text": block["options"][key].strip()} for key in ANSWER_KEYS
                    ],
                    "answer": block["answer"],
                    "explanation": block["explanation"].strip(),
                    "keyPoint": block["key_point"].strip(),
                }
            )
        return {"items": items, "count": len(items), "errors": errors}

    # -- mock exam ---------------------------------------------------------

    def _compose_mock_ids(self, preset, subject):
        rows = self.db.execute(
            "SELECT id, subject, topic, material_id, material_order FROM questions ORDER BY id ASC"
        ).fetchall()
        if not rows:
            return []
        spec = MOCK_PRESETS[preset]
        count = int(spec["count"])
        used = set()
        chosen = []
        if preset == "quick10":
            pool = [row["id"] for row in rows if subject == "all" or row["subject"] == subject]
            if len(pool) < count:
                raise ValueError("题库数量不足，无法组卷")
            chosen = random.sample(pool, count)
            random.shuffle(chosen)
            return chosen

        if preset == "module15":
            chosen_subject = subject
            if chosen_subject == "all":
                candidates = [
                    name for name in SUBJECTS
                    if sum(1 for row in rows if row["subject"] == name) >= count
                ] or list(SUBJECTS)
                chosen_subject = random.choice(candidates)
            pool = [row["id"] for row in rows if row["subject"] == chosen_subject]
            if len(pool) < count:
                raise ValueError("题库数量不足，无法组卷")
            chosen = random.sample(pool, count)
            random.shuffle(chosen)
            return chosen

        # mini20: five-module balanced paper, data uses one complete 4-question material group.
        for name in SUBJECTS:
            pool = [row for row in rows if row["subject"] == name and row["id"] not in used]
            if name == "data":
                groups = {}
                for row in pool:
                    material_id = (row["material_id"] or "").strip()
                    if material_id:
                        groups.setdefault(material_id, []).append(row)
                complete = [
                    members for members in groups.values() if len(members) >= 4
                ]
                if complete:
                    members = random.choice(complete)
                    members.sort(key=lambda item: (int(item["material_order"] or 0), item["id"]))
                    picks = [item["id"] for item in members[:4]]
                else:
                    if len(pool) < 4:
                        raise ValueError("题库数量不足，无法组卷")
                    picks = random.sample([item["id"] for item in pool], 4)
            else:
                if len(pool) < 4:
                    raise ValueError("题库数量不足，无法组卷")
                picks = random.sample([item["id"] for item in pool], 4)
            for qid in picks:
                used.add(qid)
                chosen.append(qid)
        if len(chosen) < count:
            remaining = [row["id"] for row in rows if row["id"] not in used]
            random.shuffle(remaining)
            chosen.extend(remaining[: max(0, count - len(chosen))])
        return chosen[:count]

    def _mock_question_view(self, row):
        core = self._question_core(row)
        core.pop("keyPoint", None)
        core["isFavorite"] = self._is_favorite(row["id"])
        core["material"] = self._material_from_row(row)
        core["materialSiblings"] = self._material_siblings(row)
        core["note"] = self._note_for(row["id"])
        return core

    def start_mock(self, preset="mini20", subject="all"):
        if not isinstance(preset, str) or preset.strip() not in MOCK_PRESETS:
            raise ValueError(f"不支持的模考类型: {preset}")
        preset = preset.strip()
        subject = _validate_subject(subject if subject is not None else "all", True)
        spec = MOCK_PRESETS[preset]
        chosen_subject = subject
        if preset == "module15" and subject == "all":
            rows = self.db.execute(
                "SELECT subject, COUNT(*) AS cnt FROM questions GROUP BY subject"
            ).fetchall()
            candidates = [
                row["subject"] for row in rows if int(row["cnt"] or 0) >= spec["count"]
            ] or list(SUBJECTS)
            chosen_subject = random.choice(candidates)
        question_ids = self._compose_mock_ids(preset, chosen_subject)
        if not question_ids:
            raise ValueError("题库数量不足，无法组卷")
        rows = {
            row["id"]: row
            for row in self.db.execute("SELECT * FROM questions")
        }
        questions = [self._mock_question_view(rows[qid]) for qid in question_ids if qid in rows]
        if len(questions) != len(question_ids):
            raise ValueError("组卷时发现题目缺失，请重试")
        now = int(time.time())
        session_id = "mock-" + uuid.uuid4().hex[:12]
        title = spec["title"]
        if preset == "module15":
            title = f"{SUBJECT_NAMES.get(chosen_subject, chosen_subject)}专项 · 15 题"
        duration_sec = int(spec["durationSec"])
        self.db.execute(
            "INSERT INTO mock_sessions (id, title, preset, subject, duration_sec, "
            "question_ids_json, answers_json, flags_json, elapsed_ms, score, correct_count, "
            "total_count, status, report_json, created_at, finished_at) "
            "VALUES (?, ?, ?, ?, ?, ?, '{}', '[]', 0, 0, 0, ?, 'active', '', ?, 0)",
            (
                session_id,
                title,
                preset,
                chosen_subject if preset != "quick10" else (subject if subject != "all" else "all"),
                duration_sec,
                json.dumps(question_ids, ensure_ascii=False),
                len(question_ids),
                now,
            ),
        )
        self.db.commit()
        return {
            "id": session_id,
            "sessionId": session_id,
            "title": title,
            "preset": preset,
            "subject": chosen_subject if preset != "quick10" else subject,
            "subjectName": "综合" if subject == "all" else SUBJECT_NAMES.get(subject, subject),
            "durationSec": duration_sec,
            "totalCount": len(question_ids),
            "questions": questions,
            "createdAt": now,
            "status": "active",
        }

    def submit_mock(self, session_id, answers, elapsed_ms=0, flags=None):
        sid = _require_id(session_id, "session_id")
        row = self.db.execute(
            "SELECT * FROM mock_sessions WHERE id = ?", (sid,)
        ).fetchone()
        if row is None:
            raise ValueError("模考记录不存在")
        if row["status"] != "active":
            raise ValueError("该场模考已提交")
        elapsed = _as_int(0 if elapsed_ms is None else elapsed_ms, "elapsed_ms", 0, 10**9)
        if answers is None:
            answers = {}
        if not isinstance(answers, dict):
            raise ValueError("答案格式不正确")
        try:
            question_ids = json.loads(row["question_ids_json"] or "[]")
        except Exception:
            question_ids = []
        if not isinstance(question_ids, list):
            question_ids = []
        id_set = set(question_ids)

        normalized = {}
        per_question_ms = {}
        for key, value in answers.items():
            if not isinstance(key, str) or key not in id_set:
                continue
            if value is None:
                continue
            if isinstance(value, dict):
                chosen_raw = value.get("chosen", value.get("choice", value.get("answer", "")))
                ms_raw = value.get("elapsedMs", value.get("elapsed_ms"))
            else:
                chosen_raw = value
                ms_raw = None
            if chosen_raw is None or (isinstance(chosen_raw, str) and not chosen_raw.strip()):
                continue
            chosen = _normalize_choice(chosen_raw, "作答选项")
            normalized[key] = chosen
            if ms_raw is not None:
                per_question_ms[key] = _as_int(ms_raw, "elapsed_ms", 0, 10**9)

        flags_list = []
        if flags is not None:
            if isinstance(flags, dict):
                flags_list = [str(key) for key, value in flags.items() if value][:500]
            elif isinstance(flags, (list, tuple)):
                flags_list = [str(item) for item in flags if isinstance(item, str)][:500]
            else:
                raise ValueError("标记格式不正确")

        rows_by_id = {
            item["id"]: item
            for item in self.db.execute(
                "SELECT * FROM questions WHERE id IN (" +
                ",".join("?" for _ in question_ids) + ")" if question_ids else "SELECT * FROM questions WHERE 0",
                question_ids,
            )
        } if question_ids else {}
        ordered_ids = [qid for qid in question_ids if qid in rows_by_id]
        total_count = len(ordered_ids)
        if total_count == 0:
            raise ValueError("模考题目不存在")
        default_ms = int(elapsed / total_count) if total_count else 0
        now = int(time.time())

        subject_stats = {}
        topic_stats = {}
        report_questions = []
        correct_count = 0
        answered_count = len(normalized)

        for qid in ordered_ids:
            qrow = rows_by_id[qid]
            chosen = normalized.get(qid, "")
            answer = str(qrow["answer"]).strip().upper()
            is_correct = bool(chosen) and chosen == answer
            q_elapsed = int(per_question_ms.get(qid, default_ms))
            if chosen:
                self.db.execute(
                    "INSERT INTO attempts (question_id, chosen, is_correct, elapsed_ms, mode, "
                    "created_at) VALUES (?, ?, ?, ?, 'mock', ?)",
                    (qid, chosen, 1 if is_correct else 0, q_elapsed, now),
                )
                self._apply_mistake_result(qid, is_correct, now)
                self._apply_fsrs_result(qid, is_correct, now)
            if is_correct:
                correct_count += 1
            subject = qrow["subject"]
            recommended = int(
                qrow["recommended_seconds"]
                if qrow["recommended_seconds"] is not None
                else DEFAULT_RECOMMENDED_SECONDS
            )
            stat = subject_stats.setdefault(
                subject, {"total": 0, "correct": 0, "ms": 0, "rec_sum": 0}
            )
            stat["total"] += 1
            stat["correct"] += 1 if is_correct else 0
            stat["ms"] += q_elapsed
            stat["rec_sum"] += recommended
            topic_key = (subject, qrow["topic"])
            tstat = topic_stats.setdefault(
                topic_key, {"subject": subject, "topic": qrow["topic"], "total": 0,
                            "correct": 0, "wrong": 0}
            )
            tstat["total"] += 1
            tstat["correct"] += 1 if is_correct else 0
            tstat["wrong"] += 0 if is_correct else 1
            item = self._question_full(qrow)
            item.update(
                {
                    "correctAnswer": answer,
                    "answer": answer,
                    "chosen": chosen,
                    "isCorrect": is_correct,
                    "isUnanswered": not bool(chosen),
                    "elapsedMs": q_elapsed,
                    "mistake": self._mistake_dict(self._mistake_row(qid)),
                }
            )
            report_questions.append(item)

        by_subject = []
        for subject in SUBJECTS:
            stat = subject_stats.get(subject)
            if not stat:
                continue
            total = stat["total"]
            correct = stat["correct"]
            by_subject.append(
                {
                    "subject": subject,
                    "name": SUBJECT_NAMES[subject],
                    "subjectName": SUBJECT_NAMES[subject],
                    "total": total,
                    "correct": correct,
                    "wrongCount": total - correct,
                    "accuracy": round(correct / total * 100, 1) if total else 0.0,
                    "avgSeconds": round(stat["ms"] / total / 1000, 1) if total else 0.0,
                    "recommendedSeconds": (
                        int(round(stat["rec_sum"] / total)) if total else 0
                    ),
                    "elapsedSeconds": round(stat["ms"] / 1000, 1),
                }
            )

        weak_topics = []
        for tstat in topic_stats.values():
            if tstat["total"] <= 0:
                continue
            if tstat["wrong"] <= 0:
                continue
            accuracy = round(tstat["correct"] / tstat["total"] * 100, 1)
            weak_topics.append(
                {
                    "subject": tstat["subject"],
                    "subjectName": SUBJECT_NAMES.get(tstat["subject"], tstat["subject"]),
                    "topic": tstat["topic"],
                    "total": tstat["total"],
                    "correct": tstat["correct"],
                    "wrong": tstat["wrong"],
                    "wrongCount": tstat["wrong"],
                    "accuracy": accuracy,
                }
            )
        weak_topics.sort(key=lambda item: (item["accuracy"], -item["wrong"], item["topic"]))

        score = int(round(correct_count / total_count * 100)) if total_count else 0
        accuracy_overall = round(correct_count / total_count * 100, 1) if total_count else 0.0
        report = {
            "id": sid,
            "sessionId": sid,
            "title": row["title"],
            "preset": row["preset"],
            "subject": row["subject"],
            "subjectName": (
                "综合" if row["subject"] == "all" else SUBJECT_NAMES.get(row["subject"], row["subject"])
            ),
            "durationSec": int(row["duration_sec"] or 0),
            "elapsedMs": elapsed,
            "elapsedSeconds": round(elapsed / 1000, 1),
            "totalCount": total_count,
            "correctCount": correct_count,
            "wrongCount": total_count - correct_count,
            "answeredCount": answered_count,
            "unansweredCount": max(0, total_count - answered_count),
            "score": score,
            "accuracy": accuracy_overall,
            "bySubject": by_subject,
            "weakTopics": weak_topics[:8],
            "questions": report_questions,
            "flags": flags_list,
            "createdAt": int(row["created_at"] or 0),
            "finishedAt": now,
        }
        self.db.execute(
            "UPDATE mock_sessions SET answers_json = ?, flags_json = ?, elapsed_ms = ?, "
            "score = ?, correct_count = ?, total_count = ?, status = 'finished', "
            "report_json = ?, finished_at = ? WHERE id = ?",
            (
                json.dumps(normalized, ensure_ascii=False),
                json.dumps(flags_list, ensure_ascii=False),
                elapsed,
                score,
                correct_count,
                total_count,
                json.dumps(report, ensure_ascii=False),
                now,
                sid,
            ),
        )
        self.db.commit()
        return report

    # -- export ------------------------------------------------------------

    def export_questions(self, subject="all", source="all", mistakes_only=False):
        subject = _validate_subject(subject, True)
        source = _validate_source(source)
        if not isinstance(mistakes_only, bool):
            raise ValueError("mistakes_only 必须是布尔值")
        where = ["1 = 1"]
        params = []
        if subject != "all":
            where.append("q.subject = ?")
            params.append(subject)
        if source != "all":
            where.append("q.source = ?")
            params.append(source)
        if mistakes_only:
            where.append("EXISTS (SELECT 1 FROM mistakes m WHERE m.question_id = q.id)")
        rows = self.db.execute(
            "SELECT q.* FROM questions q WHERE " + " AND ".join(where) + " ORDER BY q.id ASC",
            params,
        ).fetchall()
        items = []
        for row in rows:
            items.append(
                {
                    "id": row["id"],
                    "subject": row["subject"],
                    "topic": row["topic"],
                    "difficulty": int(row["difficulty"]),
                    "stem": row["stem"],
                    "options": _load_options(row["options_json"]),
                    "answer": row["answer"],
                    "explanation": row["explanation"],
                }
            )
        return {"items": items, "count": len(items)}

    def _export_items(self, scope, subject, source):
        where = ["1 = 1"]
        params = []
        if subject != "all":
            where.append("q.subject = ?")
            params.append(subject)
        if source != "all":
            where.append("q.source = ?")
            params.append(source)
        if scope == "mistakes":
            where.append("EXISTS (SELECT 1 FROM mistakes m WHERE m.question_id = q.id)")
        elif scope == "favorites":
            where.append("EXISTS (SELECT 1 FROM favorites f WHERE f.question_id = q.id)")
        elif scope == "notes":
            where.append(
                "EXISTS (SELECT 1 FROM question_notes n WHERE n.question_id = q.id "
                "AND TRIM(n.note) != '')"
            )
        rows = self.db.execute(
            "SELECT q.* FROM questions q WHERE " + " AND ".join(where) + " ORDER BY q.id ASC",
            params,
        ).fetchall()
        items = []
        for row in rows:
            full = self._question_full(row)
            mistake = self._mistake_row(row["id"])
            full.update(
                {
                    "wrongCount": int(mistake["wrong_count"]) if mistake else 0,
                    "masteryState": mistake["mastery_state"] if mistake else None,
                }
            )
            items.append(full)
        return items

    def export_formatted(self, scope="all", fmt="md", subject="all", source="all"):
        if not isinstance(scope, str) or scope.strip() not in EXPORT_SCOPES:
            raise ValueError(f"不支持的导出范围: {scope}")
        if not isinstance(fmt, str) or fmt.strip().lower() not in EXPORT_FORMATS:
            raise ValueError(f"不支持的导出格式: {fmt}")
        scope = scope.strip()
        fmt = fmt.strip().lower()
        subject = _validate_subject(subject, True)
        source = _validate_source(source)
        items = self._export_items(scope, subject, source)

        if fmt == "json":
            payload = {
                "scope": scope,
                "format": "json",
                "count": len(items),
                "items": items,
            }
            body = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
            return body, "application/json", "json"

        if fmt == "csv":
            output = io.StringIO(newline="")

            def clean_cell(value):
                return re.sub(r"\s+", " ", str(value if value is not None else "")).strip()

            writer = csv.writer(output)
            writer.writerow(
                [
                    "id", "subject", "subjectName", "topic", "difficulty", "stem",
                    "optionA", "optionB", "optionC", "optionD", "answer", "explanation",
                    "keyPoint", "recommendedSeconds", "note", "wrongCount",
                ]
            )
            for item in items:
                opt_map = {
                    opt.get("key"): opt.get("text", "")
                    for opt in (item.get("options") or [])
                    if isinstance(opt, dict)
                }
                writer.writerow(
                    [
                        clean_cell(item.get("id")),
                        clean_cell(item.get("subject")),
                        clean_cell(item.get("subjectName")),
                        clean_cell(item.get("topic")),
                        item.get("difficulty", 2),
                        clean_cell(item.get("stem")),
                        clean_cell(opt_map.get("A", "")),
                        clean_cell(opt_map.get("B", "")),
                        clean_cell(opt_map.get("C", "")),
                        clean_cell(opt_map.get("D", "")),
                        clean_cell(item.get("answer")),
                        clean_cell(item.get("explanation")),
                        clean_cell(item.get("keyPoint")),
                        item.get("recommendedSeconds", DEFAULT_RECOMMENDED_SECONDS),
                        clean_cell(item.get("note")),
                        item.get("wrongCount", 0),
                    ]
                )
            body = ("\ufeff" + output.getvalue()).encode("utf-8")
            return body, "text/csv", "csv"

        scope_titles = {
            "all": "考公行测题库讲义",
            "mistakes": "考公行测错题讲义",
            "favorites": "考公行测收藏讲义",
            "notes": "考公行测笔记讲义",
        }
        difficulty_names = {1: "基础", 2: "中等", 3: "进阶"}
        lines = [f"# {scope_titles.get(scope, '考公行测讲义')}", ""]
        if not items:
            lines.append("（暂无符合条件的题目）")
        for index, item in enumerate(items, 1):
            diff = difficulty_names.get(int(item.get("difficulty", 2)), "中等")
            lines.append(
                f"## {index}. {item.get('subjectName', item.get('subject', ''))} · "
                f"{item.get('topic', '')}（{diff}）"
            )
            lines.append("")
            lines.append(str(item.get("stem") or ""))
            lines.append("")
            for opt in item.get("options") or []:
                if isinstance(opt, dict):
                    lines.append(f"- {opt.get('key', '')}. {opt.get('text', '')}")
            lines.append("")
            lines.append(f"**答案：** {item.get('answer', '')}")
            key_point = (item.get("keyPoint") or "").strip()
            if key_point:
                lines.append(f"**技巧：** {key_point}")
            explanation = (item.get("explanation") or "").strip()
            if explanation:
                lines.append(f"**解析：** {explanation}")
            note = (item.get("note") or "").strip()
            if note:
                lines.append(f"**笔记：** {note}")
            lines.append("")
        body = ("\n".join(lines).rstrip() + "\n").encode("utf-8")
        return body, "text/markdown", "md"

    def update_prefs(self, subject=None, practice_mode=None, daily_goal=None):
        if subject is not None:
            self._set_pref("subject", _validate_subject(subject, True))
        if practice_mode is not None:
            self._set_pref("practice_mode", _validate_mode(practice_mode))
        if daily_goal is not None:
            self._set_pref("daily_goal", _as_int(daily_goal, "每日目标", 5, 200))
        self.db.commit()
        return {"prefs": self._prefs_public(), "stats": self.get_stats()}
