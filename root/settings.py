import os
from dataclasses import dataclass
from pathlib import Path

from apps.translations import t, Translated


# ── Пути ──

BASE_DIR = Path(__file__).resolve().parent.parent
TEMPLATES_DIR = BASE_DIR / "templates"
STATIC_DIR = BASE_DIR / "static"
QUESTIONS_DIR = BASE_DIR / "data" / "questions"
ENV_PATH = BASE_DIR / ".env"


# ── Файл .env ──

def load_env(path):
    values = {}
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return values
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip().removeprefix("export ").strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[key] = value
    return values


ENV = {**load_env(ENV_PATH), **os.environ}


def env(name, default=""):
    return ENV.get(name, "").strip() or default


# ── Сервер ──

HOST = env("HOST", "127.0.0.1")
PORT = int(env("PORT", "8000"))
DATABASE_PATH = Path(env("DATABASE_PATH", str(BASE_DIR / "ent_master.sqlite3")))
COOKIE_SECURE = env("COOKIE_SECURE") == "1"
BACKUP_DIR = Path(env("BACKUP_DIR", str(Path.home() / "ent_master_backups")))
BACKUP_KEEP = int(env("BACKUP_KEEP", "14"))
LOCAL_HOSTS = ("127.0.0.1", "localhost", "0.0.0.0", "::", "::1")
LOCAL_URL = f"http://localhost:{PORT}" if HOST in LOCAL_HOSTS else f"http://{HOST}:{PORT}"
SITE_URL = env("SITE_URL", f"http://localhost:{PORT}").rstrip("/")
SHARE_MODE = env("SHARE_MODE") == "1"
DEMO_EMAIL_DOMAIN = "entmaster.demo"
MAX_REQUEST_BODY_BYTES = 2_000_000


# ── Безопасность ──

SESSION_COOKIE_NAME = "ent_session"
GUEST_CSRF_COOKIE_NAME = "ent_csrf"
LANGUAGE_COOKIE_NAME = "ent_lang"
THEME_COOKIE_NAME = "ent_theme"
COOKIE_YEAR_SECONDS = 365 * 24 * 60 * 60
SESSION_LIFETIME_SECONDS = 7 * 24 * 60 * 60
LOGIN_MAX_FAILURES = 10
LOGIN_LOCK_SECONDS = 15 * 60
PBKDF2_ITERATIONS = 200_000
PASSWORD_MIN_LENGTH = 6
NAME_MAX_LENGTH = 60


# ── Telegram и оповещения ──

TELEGRAM_BOT_TOKEN = env("TELEGRAM_BOT_TOKEN")
TELEGRAM_LOGIN_TOKEN_MINUTES = 10
TELEGRAM_POLL_TIMEOUT = 30
TELEGRAM_FILE_LIMIT_BYTES = 50 * 1024 * 1024
ADMIN_TELEGRAM_CHAT_IDS = [int(x) for x in env("ADMIN_TELEGRAM_CHAT_ID").replace(" ", "").split(",")
                           if x.lstrip("-").isdigit()]
HEALTHCHECK_URL = env("HEALTHCHECK_URL", f"http://{HOST}:{PORT}/")
ALERT_STATE_PATH = Path(env("ALERT_STATE_PATH", str(BASE_DIR / ".alert_state.json")))
ALERT_COOLDOWN_SECONDS = 10 * 60


# ── Реклама ──

BANNER_MAX_BYTES = 1_000_000
BANNER_PLACEMENTS = Translated({
    "landing": "Главная страница",
    "dashboard": "Личный кабинет",
    "result": "Страница результата теста",
    "history": "История попыток",
})


# ── Формат ЕНТ ──

MOCK_DURATION_MINUTES = 240
PRACTICE_QUESTION_COUNT = 10

SINGLE = "single"
CONTEXT = "context"
MATCHING = "matching"
MULTIPLE = "multiple"
QUESTION_TYPES = (SINGLE, CONTEXT, MATCHING, MULTIPLE)
QUESTION_TYPE_NAMES = Translated({
    SINGLE: "Один ответ",
    CONTEXT: "По контексту",
    MATCHING: "Соответствие",
    MULTIPLE: "Несколько ответов",
})
QUESTION_POINTS = {SINGLE: 1, CONTEXT: 1, MATCHING: 2, MULTIPLE: 2}
OPTION_LETTERS = "ABCDEFGH"


@dataclass(frozen=True)
class SubjectInfo:
    code: str
    title: str
    emoji: str
    compulsory: bool
    quota: tuple

    @property
    def name(self):
        return t(self.title)

    @property
    def question_count(self):
        return sum(count for _, count in self.quota)

    @property
    def max_score(self):
        return sum(count * QUESTION_POINTS[qtype] for qtype, count in self.quota)


PROFILE_QUOTA = ((SINGLE, 25), (CONTEXT, 5), (MATCHING, 5), (MULTIPLE, 5))


def profile_subject(code, title, emoji):
    return SubjectInfo(code, title, emoji, False, PROFILE_QUOTA)


ALL_SUBJECTS = (
    SubjectInfo("kz_history", "История Казахстана", "🏛️", True, ((SINGLE, 20),)),
    SubjectInfo("math_literacy", "Математическая грамотность", "🧮", True, ((SINGLE, 10),)),
    SubjectInfo("reading_literacy", "Грамотность чтения", "📖", True, ((CONTEXT, 10),)),
    profile_subject("math", "Математика", "📐"),
    profile_subject("physics", "Физика", "⚛️"),
    profile_subject("informatics", "Информатика", "💻"),
    profile_subject("geography", "География", "🌍"),
    profile_subject("biology", "Биология", "🧬"),
    profile_subject("chemistry", "Химия", "🧪"),
    profile_subject("world_history", "Всемирная история", "🗺️"),
    profile_subject("law", "Основы права", "⚖️"),
    profile_subject("kazakh_language", "Казахский язык", "🔤"),
    profile_subject("kazakh_literature", "Казахская литература", "📜"),
    profile_subject("russian_language", "Русский язык", "✍️"),
    profile_subject("russian_literature", "Русская литература", "📚"),
    profile_subject("foreign_language", "Иностранный язык", "🌐"),
)
SUBJECTS = {subject.code: subject for subject in ALL_SUBJECTS}
COMPULSORY_CODES = tuple(subject.code for subject in ALL_SUBJECTS if subject.compulsory)

PROFILE_PAIRS = (
    ("math", "physics"),
    ("math", "informatics"),
    ("math", "geography"),
    ("biology", "chemistry"),
    ("biology", "geography"),
    ("chemistry", "physics"),
    ("world_history", "geography"),
    ("world_history", "law"),
    ("kazakh_language", "kazakh_literature"),
    ("russian_language", "russian_literature"),
    ("foreign_language", "world_history"),
)

PROFILE_EXAMPLE = SUBJECTS[PROFILE_PAIRS[0][0]]
MOCK_TOTAL_QUESTIONS = sum(SUBJECTS[code].question_count for code in COMPULSORY_CODES) \
    + 2 * PROFILE_EXAMPLE.question_count
MOCK_MAX_SCORE = sum(SUBJECTS[code].max_score for code in COMPULSORY_CODES) + 2 * PROFILE_EXAMPLE.max_score


# ── Языки ──

LANGUAGES = ("ru", "kk")
SHARED_LANGUAGE_SUBJECTS = ("foreign_language",)
SUBJECT_OWN_LANGUAGE = {
    "kazakh_language": "kk", "kazakh_literature": "kk",
    "russian_language": "ru", "russian_literature": "ru",
}
LANGUAGE_ONLY_PAIRS = {
    ("kazakh_language", "kazakh_literature"): "kk",
    ("russian_language", "russian_literature"): "ru",
}


def pairs_for(language):
    return [index for index, pair in enumerate(PROFILE_PAIRS)
            if LANGUAGE_ONLY_PAIRS.get(pair, language) == language]


def question_language(subject, language):
    if subject in SHARED_LANGUAGE_SUBJECTS:
        return "en"
    return SUBJECT_OWN_LANGUAGE.get(subject, language)
