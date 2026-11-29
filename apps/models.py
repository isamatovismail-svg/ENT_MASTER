import hashlib
import hmac
import json
import secrets
import sqlite3
import time
from contextlib import contextmanager
from dataclasses import dataclass, field

from root import settings


ROLE_USER = "user"
ROLE_ADMIN = "admin"

database_path = settings.DATABASE_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT NOT NULL,
    login         TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    salt          TEXT NOT NULL,
    created_at    REAL NOT NULL,
    role          TEXT NOT NULL DEFAULT 'user',
    telegram_id   INTEGER,
    phone         TEXT,
    last_login_at REAL,
    language      TEXT NOT NULL DEFAULT 'ru'
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    csrf_token TEXT NOT NULL,
    expires_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS login_failures (
    login     TEXT NOT NULL,
    failed_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS telegram_login_tokens (
    token_hash    TEXT PRIMARY KEY,
    telegram_id   INTEGER NOT NULL,
    telegram_name TEXT NOT NULL,
    expires_at    REAL NOT NULL,
    used_at       REAL
);
CREATE TABLE IF NOT EXISTS questions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    subject         TEXT NOT NULL,
    qtype           TEXT NOT NULL,
    text            TEXT NOT NULL,
    context         TEXT NOT NULL DEFAULT '',
    options_json    TEXT NOT NULL,
    left_json       TEXT NOT NULL DEFAULT '[]',
    correct_json    TEXT NOT NULL,
    explanation     TEXT NOT NULL DEFAULT '',
    deleted         INTEGER NOT NULL DEFAULT 0,
    edited_by_admin INTEGER NOT NULL DEFAULT 0,
    status          TEXT NOT NULL DEFAULT 'approved',
    author_id       INTEGER,
    topic           TEXT NOT NULL DEFAULT '',
    language        TEXT NOT NULL DEFAULT 'ru',
    UNIQUE (subject, text)
);
CREATE TABLE IF NOT EXISTS attempts (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id       INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    mode          TEXT NOT NULL CHECK (mode IN ('mock', 'practice')),
    subjects_json TEXT NOT NULL,
    started_at    REAL NOT NULL,
    deadline      REAL,
    finished_at   REAL,
    status        TEXT NOT NULL DEFAULT 'in_progress' CHECK (status IN ('in_progress', 'finished')),
    score         INTEGER NOT NULL DEFAULT 0,
    max_score     INTEGER NOT NULL DEFAULT 0,
    shortage_json TEXT NOT NULL DEFAULT '[]'
);
CREATE TABLE IF NOT EXISTS attempt_questions (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    attempt_id        INTEGER NOT NULL REFERENCES attempts(id) ON DELETE CASCADE,
    question_id       INTEGER NOT NULL REFERENCES questions(id),
    subject           TEXT NOT NULL,
    position          INTEGER NOT NULL,
    answer_json       TEXT,
    points            INTEGER NOT NULL DEFAULT 0,
    option_order_json TEXT,
    checked           INTEGER NOT NULL DEFAULT 0,
    UNIQUE (attempt_id, question_id)
);
CREATE TABLE IF NOT EXISTS banners (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    title       TEXT NOT NULL,
    link_url    TEXT NOT NULL,
    image       BLOB NOT NULL,
    image_type  TEXT NOT NULL,
    placements  TEXT NOT NULL,
    starts_on   TEXT NOT NULL,
    ends_on     TEXT NOT NULL,
    active      INTEGER NOT NULL DEFAULT 1,
    impressions INTEGER NOT NULL DEFAULT 0,
    clicks      INTEGER NOT NULL DEFAULT 0,
    created_at  REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_login_failures ON login_failures(login, failed_at);
CREATE INDEX IF NOT EXISTS idx_attempts_user ON attempts(user_id, status);
CREATE INDEX IF NOT EXISTS idx_attempt_questions_attempt ON attempt_questions(attempt_id);
CREATE INDEX IF NOT EXISTS idx_attempt_questions_question ON attempt_questions(question_id, attempt_id);
CREATE INDEX IF NOT EXISTS idx_questions_subject ON questions(subject, qtype);
"""

ADDED_COLUMNS = (
    ("users", "role", "TEXT NOT NULL DEFAULT 'user'"),
    ("users", "telegram_id", "INTEGER"),
    ("users", "phone", "TEXT"),
    ("users", "last_login_at", "REAL"),
    ("users", "language", "TEXT NOT NULL DEFAULT 'ru'"),
    ("questions", "explanation", "TEXT NOT NULL DEFAULT ''"),
    ("questions", "deleted", "INTEGER NOT NULL DEFAULT 0"),
    ("questions", "edited_by_admin", "INTEGER NOT NULL DEFAULT 0"),
    ("questions", "status", "TEXT NOT NULL DEFAULT 'approved'"),
    ("questions", "author_id", "INTEGER"),
    ("questions", "topic", "TEXT NOT NULL DEFAULT ''"),
    ("questions", "language", "TEXT NOT NULL DEFAULT 'ru'"),
    ("attempt_questions", "option_order_json", "TEXT"),
    ("attempt_questions", "checked", "INTEGER NOT NULL DEFAULT 0"),
)

EXTRA_INDEXES = (
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_users_telegram ON users(telegram_id) WHERE telegram_id IS NOT NULL",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_users_phone ON users(phone) WHERE phone IS NOT NULL",
    "CREATE INDEX IF NOT EXISTS idx_questions_language ON questions(subject, language, qtype)",
)

BANK = "q.deleted = 0 AND q.status = 'approved'"


# ── Помощники ──

@contextmanager
def connect():
    connection = sqlite3.connect(database_path, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def use_database(path):
    global database_path
    database_path = path


def init_db():
    with connect() as connection:
        connection.executescript(SCHEMA)
        for table, column, definition in ADDED_COLUMNS:
            existing = {row["name"] for row in connection.execute(f"PRAGMA table_info({table})")}
            if column in existing:
                continue
            try:
                connection.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
            except sqlite3.OperationalError as error:
                if "duplicate column name" not in str(error):
                    raise
        for sql in EXTRA_INDEXES:
            connection.execute(sql)
        connection.execute(
            "UPDATE questions SET language = 'kk' "
            "WHERE subject IN ('kazakh_language', 'kazakh_literature') AND language = 'ru'"
        )


def to_json(value):
    return json.dumps(value, ensure_ascii=False)


def hash_password(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), settings.PBKDF2_ITERATIONS)
    return digest.hex(), salt


def check_password(password, salt, expected):
    actual, _ = hash_password(password, salt)
    return hmac.compare_digest(actual, expected)


# ── Пользователи ──

@dataclass
class User:
    id: int
    name: str
    login: str
    role: str = ROLE_USER
    language: str = "ru"
    created_at: float = 0
    phone: str = ""
    password_hash: str = field(default="", repr=False)
    salt: str = field(default="", repr=False)

    @property
    def is_admin(self):
        return self.role == ROLE_ADMIN

    def check_password(self, password):
        return check_password(password, self.salt, self.password_hash)


USER_COLUMNS = "id, name, login, role, language, created_at, phone, password_hash, salt"


def user_from_row(row):
    if row is None:
        return None
    return User(row["id"], row["name"], row["login"], row["role"], row["language"] or "ru",
                row["created_at"], row["phone"] or "", row["password_hash"], row["salt"])


def create_user(name, login, password, language="ru"):
    password_hash, salt = hash_password(password)
    with connect() as connection:
        cursor = connection.execute(
            "INSERT INTO users (name, login, password_hash, salt, created_at, language) VALUES (?, ?, ?, ?, ?, ?)",
            (name, login, password_hash, salt, time.time(), language),
        )
        return cursor.lastrowid


def get_user(user_id):
    with connect() as connection:
        row = connection.execute(f"SELECT {USER_COLUMNS} FROM users WHERE id = ?", (user_id,)).fetchone()
    return user_from_row(row)


def find_user(login):
    with connect() as connection:
        row = connection.execute(
            f"SELECT {USER_COLUMNS} FROM users WHERE login = ? OR phone = ? ORDER BY login = ? DESC LIMIT 1",
            (login, login, login),
        ).fetchone()
    return user_from_row(row)


def login_taken(login):
    with connect() as connection:
        row = connection.execute("SELECT 1 FROM users WHERE login = ? OR phone = ?", (login, login)).fetchone()
    return row is not None


def set_password(user_id, password):
    password_hash, salt = hash_password(password)
    with connect() as connection:
        connection.execute("UPDATE users SET password_hash = ?, salt = ? WHERE id = ?", (password_hash, salt, user_id))
        connection.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))


def set_role(login, role):
    with connect() as connection:
        cursor = connection.execute(
            "UPDATE users SET role = ? WHERE id = "
            "(SELECT id FROM users WHERE login = ? OR phone = ? ORDER BY login = ? DESC LIMIT 1)",
            (role, login, login, login),
        )
        return cursor.rowcount == 1


def set_language(user_id, language):
    with connect() as connection:
        connection.execute("UPDATE users SET language = ? WHERE id = ?", (language, user_id))


def get_language(user_id):
    user = get_user(user_id)
    return user.language if user else "ru"


def admins():
    with connect() as connection:
        rows = connection.execute(f"SELECT {USER_COLUMNS} FROM users WHERE role = ?", (ROLE_ADMIN,)).fetchall()
    return [user_from_row(row) for row in rows]


def list_users_with_stats():
    with connect() as connection:
        return connection.execute(
            "SELECT u.id, u.name, u.login, u.role, u.created_at, u.phone, COUNT(a.id) AS attempts, "
            "SUM(a.mode = 'mock') AS mocks, MAX(CASE WHEN a.mode = 'mock' THEN a.score END) AS best_mock, "
            "MAX(a.finished_at) AS last_finished "
            "FROM users u LEFT JOIN attempts a ON a.user_id = u.id AND a.status = 'finished' "
            "GROUP BY u.id ORDER BY u.id DESC"
        ).fetchall()


def site_stats():
    with connect() as connection:
        return connection.execute(
            "SELECT (SELECT COUNT(*) FROM users) AS users, "
            "(SELECT COUNT(*) FROM users WHERE role = 'admin') AS admins, "
            "COUNT(*) AS attempts, COALESCE(SUM(mode = 'mock'), 0) AS mocks, "
            "COALESCE(SUM(mode = 'practice'), 0) AS practices, "
            "AVG(CASE WHEN mode = 'mock' THEN score END) AS avg_mock_score, "
            "AVG(CASE WHEN max_score > 0 THEN score * 100.0 / max_score END) AS avg_percent "
            "FROM attempts WHERE status = 'finished'"
        ).fetchone()


# ── Telegram ──

def get_user_by_telegram(telegram_id):
    with connect() as connection:
        row = connection.execute(f"SELECT {USER_COLUMNS} FROM users WHERE telegram_id = ?", (telegram_id,)).fetchone()
    return user_from_row(row)


def bind_telegram(user_id, telegram_id):
    with connect() as connection:
        connection.execute("UPDATE users SET telegram_id = NULL WHERE telegram_id = ? AND id != ?", (telegram_id, user_id))
        connection.execute("UPDATE users SET telegram_id = ? WHERE id = ?", (telegram_id, user_id))


def admin_telegram_ids():
    with connect() as connection:
        rows = connection.execute(
            "SELECT telegram_id FROM users WHERE role = ? AND telegram_id IS NOT NULL ORDER BY id", (ROLE_ADMIN,)
        ).fetchall()
    return [row["telegram_id"] for row in rows]


def create_telegram_token(token_hash, telegram_id, telegram_name, expires_at):
    with connect() as connection:
        connection.execute(
            "INSERT INTO telegram_login_tokens (token_hash, telegram_id, telegram_name, expires_at) VALUES (?, ?, ?, ?)",
            (token_hash, telegram_id, telegram_name, expires_at),
        )


def get_telegram_token(token_hash, now):
    with connect() as connection:
        return connection.execute(
            "SELECT telegram_id, telegram_name FROM telegram_login_tokens "
            "WHERE token_hash = ? AND used_at IS NULL AND expires_at > ?",
            (token_hash, now),
        ).fetchone()


def use_telegram_token(token_hash, now):
    with connect() as connection:
        cursor = connection.execute(
            "UPDATE telegram_login_tokens SET used_at = ? WHERE token_hash = ? AND used_at IS NULL AND expires_at > ?",
            (now, token_hash, now),
        )
        connection.execute("DELETE FROM telegram_login_tokens WHERE expires_at < ?", (now - 24 * 60 * 60,))
        return cursor.rowcount == 1


# ── Сессии и неудачные входы ──

def create_session(token_hash, user_id, csrf_token, expires_at):
    with connect() as connection:
        connection.execute(
            "INSERT INTO sessions (token_hash, user_id, csrf_token, expires_at) VALUES (?, ?, ?, ?)",
            (token_hash, user_id, csrf_token, expires_at),
        )
        connection.execute("UPDATE users SET last_login_at = ? WHERE id = ?", (time.time(), user_id))


def get_session(token_hash, now):
    with connect() as connection:
        row = connection.execute(
            f"SELECT {', '.join('u.' + c for c in USER_COLUMNS.split(', '))}, s.csrf_token "
            "FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.token_hash = ? AND s.expires_at > ?",
            (token_hash, now),
        ).fetchone()
    if row is None:
        return None, ""
    return user_from_row(row), row["csrf_token"]


def delete_session(token_hash):
    with connect() as connection:
        connection.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))


def delete_expired_sessions(now):
    with connect() as connection:
        connection.execute("DELETE FROM sessions WHERE expires_at <= ?", (now,))


def record_login_failure(login, now):
    with connect() as connection:
        connection.execute("DELETE FROM login_failures WHERE failed_at < ?", (now - settings.LOGIN_LOCK_SECONDS,))
        connection.execute("INSERT INTO login_failures (login, failed_at) VALUES (?, ?)", (login, now))


def login_failures_since(login, since):
    with connect() as connection:
        rows = connection.execute(
            "SELECT failed_at FROM login_failures WHERE login = ? AND failed_at >= ? ORDER BY failed_at", (login, since)
        ).fetchall()
    return [row["failed_at"] for row in rows]


def clear_login_failures(login):
    with connect() as connection:
        connection.execute("DELETE FROM login_failures WHERE login = ?", (login,))


# ── Вопросы ──

@dataclass
class Question:
    id: int
    subject: str
    qtype: str
    text: str
    context: str
    options: list
    left: list
    correct: list
    explanation: str
    topic: str = ""
    language: str = "ru"
    used: int = 0


QUESTION_COLUMNS = (
    "q.id, q.subject, q.qtype, q.text, q.context, q.options_json, q.left_json, q.correct_json, q.explanation, "
    "q.topic, q.language, (SELECT COUNT(*) FROM attempt_questions aq WHERE aq.question_id = q.id) AS used"
)

UPSERT_SQL = (
    "INSERT INTO questions "
    "(subject, qtype, text, context, options_json, left_json, correct_json, explanation, topic, language) "
    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
    "ON CONFLICT (subject, text) DO UPDATE SET topic = excluded.topic, language = excluded.language, "
    "qtype = excluded.qtype, context = excluded.context, options_json = excluded.options_json, "
    "left_json = excluded.left_json, correct_json = excluded.correct_json, explanation = excluded.explanation, "
    "deleted = 0 WHERE questions.edited_by_admin = 0 AND questions.author_id IS NULL"
)


def question_from_row(row):
    if row is None:
        return None
    return Question(
        row["id"], row["subject"], row["qtype"], row["text"], row["context"],
        json.loads(row["options_json"]), json.loads(row["left_json"]), json.loads(row["correct_json"]),
        row["explanation"], row["topic"], row["language"], row["used"],
    )


def question_values(question):
    return (
        question.subject, question.qtype, question.text, question.context, to_json(question.options),
        to_json(question.left), json.dumps(question.correct), question.explanation, question.topic, question.language,
    )


def language_filter(language):
    if language is None:
        return "", []
    free = settings.SHARED_LANGUAGE_SUBJECTS + tuple(settings.SUBJECT_OWN_LANGUAGE)
    marks = ", ".join("?" * len(free))
    return f"AND (q.language = ? OR q.subject IN ({marks})) ", [language, *free]


def upsert_questions(subject, questions):
    rows = [
        (subject, q["type"], q["text"].strip(), q.get("context", "").strip(), to_json(q["options"]),
         to_json(q.get("left", [])), json.dumps(q["correct"]), q.get("explanation", "").strip(),
         q.get("topic", ""), q.get("language", "ru"))
        for q in questions
    ]
    with connect() as connection:
        connection.executemany(UPSERT_SQL, rows)


def list_questions(subject=None):
    where, params = ("AND q.subject = ?", [subject]) if subject else ("", [])
    with connect() as connection:
        rows = connection.execute(
            f"SELECT {QUESTION_COLUMNS} FROM questions q WHERE {BANK} {where} ORDER BY q.id DESC", params
        ).fetchall()
    return [question_from_row(row) for row in rows]


def get_question(question_id):
    with connect() as connection:
        row = connection.execute(
            f"SELECT {QUESTION_COLUMNS} FROM questions q WHERE q.id = ? AND {BANK}", (question_id,)
        ).fetchone()
    return question_from_row(row)


def insert_question(question):
    with connect() as connection:
        cursor = connection.execute(
            "INSERT INTO questions (subject, qtype, text, context, options_json, left_json, correct_json, "
            "explanation, topic, language, edited_by_admin) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)",
            question_values(question),
        )
        return cursor.lastrowid


def update_question(question):
    with connect() as connection:
        cursor = connection.execute(
            "UPDATE questions SET subject = ?, qtype = ?, text = ?, context = ?, options_json = ?, left_json = ?, "
            "correct_json = ?, explanation = ?, topic = ?, language = ?, edited_by_admin = 1 "
            "WHERE id = ? AND deleted = 0 AND status = 'approved'",
            (*question_values(question), question.id),
        )
        return cursor.rowcount == 1


def delete_question(question_id):
    question = get_question(question_id)
    if question is None:
        return "missing"
    with connect() as connection:
        if question.used:
            connection.execute("UPDATE questions SET deleted = 1 WHERE id = ?", (question_id,))
            return "archived"
        connection.execute("DELETE FROM questions WHERE id = ?", (question_id,))
        return "deleted"


def retire_untagged_questions():
    with connect() as connection:
        cursor = connection.execute(
            "UPDATE questions SET deleted = 1 WHERE topic = '' AND deleted = 0 "
            "AND author_id IS NULL AND edited_by_admin = 0"
        )
        return cursor.rowcount


def question_counts(language=None):
    where, params = language_filter(language)
    with connect() as connection:
        rows = connection.execute(
            f"SELECT subject, qtype, COUNT(*) AS n FROM questions q WHERE {BANK} {where}GROUP BY subject, qtype", params
        ).fetchall()
    return {(row["subject"], row["qtype"]): row["n"] for row in rows}


def topic_counts(language=None):
    where, params = language_filter(language)
    with connect() as connection:
        rows = connection.execute(
            f"SELECT subject, topic, COUNT(*) AS n FROM questions q WHERE {BANK} {where}GROUP BY subject, topic", params
        ).fetchall()
    return {(row["subject"], row["topic"]): row["n"] for row in rows}


def language_counts():
    with connect() as connection:
        rows = connection.execute(
            f"SELECT language, COUNT(*) AS n FROM questions q WHERE {BANK} GROUP BY language"
        ).fetchall()
    return {row["language"]: row["n"] for row in rows}


def random_questions(subject, qtype, limit, user_id=None, language=None):
    where, params = language_filter(language)
    params = [subject] + params
    if qtype is not None:
        where += "AND q.qtype = ? "
        params.append(qtype)
    seen_first = ""
    if user_id is not None:
        seen_first = ("(SELECT COUNT(*) FROM attempt_questions aq JOIN attempts a ON a.id = aq.attempt_id "
                      "WHERE a.user_id = ? AND aq.question_id = q.id), ")
        params.append(user_id)
    params.append(limit)
    with connect() as connection:
        rows = connection.execute(
            f"SELECT q.id, q.qtype, q.options_json FROM questions q WHERE q.subject = ? AND {BANK} {where}"
            f"ORDER BY {seen_first}RANDOM() LIMIT ?",
            params,
        ).fetchall()
    return [(row["id"], row["qtype"], len(json.loads(row["options_json"]))) for row in rows]


# ── Попытки ──

@dataclass
class Attempt:
    id: int
    user_id: int
    mode: str
    subjects: list
    started_at: float
    deadline: float
    finished_at: float
    status: str
    score: int
    max_score: int
    shortage: list

    @property
    def is_finished(self):
        return self.status == "finished"


ATTEMPT_COLUMNS = "id, user_id, mode, subjects_json, started_at, deadline, finished_at, status, score, max_score, shortage_json"


def attempt_from_row(row):
    if row is None:
        return None
    return Attempt(
        row["id"], row["user_id"], row["mode"], json.loads(row["subjects_json"]), row["started_at"], row["deadline"],
        row["finished_at"], row["status"], row["score"], row["max_score"], json.loads(row["shortage_json"]),
    )


def create_attempt(user_id, mode, subjects, started_at, deadline, max_score, shortage, questions):
    with connect() as connection:
        cursor = connection.execute(
            "INSERT INTO attempts (user_id, mode, subjects_json, started_at, deadline, max_score, shortage_json) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (user_id, mode, json.dumps(subjects), started_at, deadline, max_score, to_json(shortage)),
        )
        attempt_id = cursor.lastrowid
        connection.executemany(
            "INSERT INTO attempt_questions (attempt_id, question_id, subject, position, option_order_json) "
            "VALUES (?, ?, ?, ?, ?)",
            [(attempt_id, question_id, subject, position, json.dumps(order))
             for position, (question_id, subject, order) in enumerate(questions, start=1)],
        )
    return attempt_id


def get_attempt(attempt_id, user_id):
    with connect() as connection:
        row = connection.execute(
            f"SELECT {ATTEMPT_COLUMNS} FROM attempts WHERE id = ? AND user_id = ?", (attempt_id, user_id)
        ).fetchone()
    return attempt_from_row(row)


def get_in_progress_attempt(user_id, mode):
    with connect() as connection:
        row = connection.execute(
            f"SELECT {ATTEMPT_COLUMNS} FROM attempts WHERE user_id = ? AND mode = ? AND status = 'in_progress' "
            "ORDER BY id DESC LIMIT 1",
            (user_id, mode),
        ).fetchone()
    return attempt_from_row(row)


def get_expired_attempts(user_id, now):
    with connect() as connection:
        rows = connection.execute(
            f"SELECT {ATTEMPT_COLUMNS} FROM attempts WHERE user_id = ? AND status = 'in_progress' "
            "AND deadline IS NOT NULL AND deadline <= ?",
            (user_id, now),
        ).fetchall()
    return [attempt_from_row(row) for row in rows]


def get_finished_attempts(user_id):
    with connect() as connection:
        rows = connection.execute(
            f"SELECT {ATTEMPT_COLUMNS} FROM attempts WHERE user_id = ? AND status = 'finished' "
            "ORDER BY finished_at DESC, id DESC",
            (user_id,),
        ).fetchall()
    return [attempt_from_row(row) for row in rows]


def complete_attempt(attempt_id, points, score, finished_at):
    with connect() as connection:
        cursor = connection.execute(
            "UPDATE attempts SET status = 'finished', score = ?, finished_at = ? WHERE id = ? AND status = 'in_progress'",
            (score, finished_at, attempt_id),
        )
        if cursor.rowcount == 0:
            return False
        connection.executemany(
            "UPDATE attempt_questions SET points = ? WHERE id = ? AND attempt_id = ?",
            [(value, answer_id, attempt_id) for answer_id, value in points.items()],
        )
    return True


# ── Ответы (задания внутри попытки) ──

@dataclass
class Answer:
    id: int
    attempt_id: int
    question_id: int
    subject: str
    position: int
    qtype: str
    text: str
    context: str
    options: list
    left: list
    correct: list
    chosen: list
    points: int
    explanation: str = ""
    checked: bool = False


def shown_order(options, correct, qtype, order_json):
    order = json.loads(order_json) if order_json else None
    if not isinstance(order, list) or sorted(order) != list(range(len(options))):
        return options, correct
    letters = settings.OPTION_LETTERS
    new_letter = {letters[original]: letters[shown] for shown, original in enumerate(order)}
    shown_options = [options[original] for original in order]
    shown_correct = [new_letter.get(letter, letter) for letter in correct]
    if qtype != settings.MATCHING:
        shown_correct.sort()
    return shown_options, shown_correct


def get_answers(attempt_id):
    with connect() as connection:
        rows = connection.execute(
            "SELECT aq.id, aq.attempt_id, aq.question_id, aq.subject, aq.position, aq.answer_json, aq.points, "
            "aq.option_order_json, aq.checked, q.qtype, q.text, q.context, q.options_json, q.left_json, "
            "q.correct_json, q.explanation "
            "FROM attempt_questions aq JOIN questions q ON q.id = aq.question_id "
            "WHERE aq.attempt_id = ? ORDER BY aq.position",
            (attempt_id,),
        ).fetchall()
    answers = []
    for row in rows:
        options, correct = shown_order(
            json.loads(row["options_json"]), json.loads(row["correct_json"]), row["qtype"], row["option_order_json"]
        )
        answers.append(Answer(
            row["id"], row["attempt_id"], row["question_id"], row["subject"], row["position"], row["qtype"],
            row["text"], row["context"], options, json.loads(row["left_json"]), correct,
            json.loads(row["answer_json"]) if row["answer_json"] else None, row["points"], row["explanation"],
            bool(row["checked"]),
        ))
    return answers


def save_answers(attempt_id, chosen_by_id):
    with connect() as connection:
        connection.executemany(
            "UPDATE attempt_questions SET answer_json = ? WHERE id = ? AND attempt_id = ? "
            "AND attempt_id IN (SELECT id FROM attempts WHERE status = 'in_progress')",
            [(json.dumps(chosen) if chosen is not None else None, answer_id, attempt_id)
             for answer_id, chosen in chosen_by_id.items()],
        )


def check_answer(attempt_id, answer_id, chosen, points):
    with connect() as connection:
        cursor = connection.execute(
            "UPDATE attempt_questions SET answer_json = ?, points = ?, checked = 1 "
            "WHERE id = ? AND attempt_id = ? AND checked = 0 "
            "AND attempt_id IN (SELECT id FROM attempts WHERE status = 'in_progress')",
            (json.dumps(chosen) if chosen is not None else None, points, answer_id, attempt_id),
        )
        return cursor.rowcount == 1


def subject_results(user_id):
    with connect() as connection:
        return connection.execute(
            "SELECT aq.subject, q.qtype, COUNT(*) AS n, SUM(aq.points) AS points FROM attempt_questions aq "
            "JOIN attempts a ON a.id = aq.attempt_id JOIN questions q ON q.id = aq.question_id "
            "WHERE a.user_id = ? AND a.status = 'finished' GROUP BY aq.subject, q.qtype",
            (user_id,),
        ).fetchall()


def topic_results(user_id):
    with connect() as connection:
        return connection.execute(
            "SELECT aq.subject, q.topic, q.qtype, COUNT(*) AS n, SUM(aq.points) AS points FROM attempt_questions aq "
            "JOIN attempts a ON a.id = aq.attempt_id JOIN questions q ON q.id = aq.question_id "
            "WHERE a.user_id = ? AND a.status = 'finished' AND q.topic != '' GROUP BY aq.subject, q.topic, q.qtype",
            (user_id,),
        ).fetchall()


# ── Рекламные баннеры ──

BANNER_COLUMNS = (
    "id, title, link_url, image_type, placements, starts_on, ends_on, active, impressions, clicks, created_at"
)


def create_banner(form):
    with connect() as connection:
        cursor = connection.execute(
            "INSERT INTO banners (title, link_url, image, image_type, placements, starts_on, ends_on, active, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (form.title, form.link_url, form.image, form.image_type, form.placements, form.starts_on, form.ends_on,
             int(form.active), time.time()),
        )
        return cursor.lastrowid


def update_banner(banner_id, form):
    with connect() as connection:
        cursor = connection.execute(
            "UPDATE banners SET title = ?, link_url = ?, placements = ?, starts_on = ?, ends_on = ?, active = ? "
            "WHERE id = ?",
            (form.title, form.link_url, form.placements, form.starts_on, form.ends_on, int(form.active), banner_id),
        )
        if cursor.rowcount and form.image:
            connection.execute("UPDATE banners SET image = ?, image_type = ? WHERE id = ?",
                               (form.image, form.image_type, banner_id))
        return cursor.rowcount == 1


def delete_banner(banner_id):
    with connect() as connection:
        return connection.execute("DELETE FROM banners WHERE id = ?", (banner_id,)).rowcount == 1


def list_banners():
    with connect() as connection:
        return connection.execute(f"SELECT {BANNER_COLUMNS} FROM banners ORDER BY id DESC").fetchall()


def get_banner(banner_id):
    with connect() as connection:
        return connection.execute(f"SELECT {BANNER_COLUMNS} FROM banners WHERE id = ?", (banner_id,)).fetchone()


def get_banner_image(banner_id):
    with connect() as connection:
        row = connection.execute("SELECT image, image_type FROM banners WHERE id = ?", (banner_id,)).fetchone()
    return (bytes(row["image"]), row["image_type"]) if row else None


def active_banners(placement, today):
    with connect() as connection:
        return connection.execute(
            f"SELECT {BANNER_COLUMNS} FROM banners WHERE active = 1 AND starts_on <= ? AND ends_on >= ? "
            "AND (',' || placements || ',') LIKE ('%,' || ? || ',%')",
            (today, today, placement),
        ).fetchall()


def count_banner_impression(banner_id):
    with connect() as connection:
        connection.execute("UPDATE banners SET impressions = impressions + 1 WHERE id = ?", (banner_id,))


def count_banner_click(banner_id):
    with connect() as connection:
        row = connection.execute("SELECT link_url FROM banners WHERE id = ?", (banner_id,)).fetchone()
        if row is None:
            return None
        connection.execute("UPDATE banners SET clicks = clicks + 1 WHERE id = ?", (banner_id,))
        return row["link_url"]
