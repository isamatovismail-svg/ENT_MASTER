import hashlib
import hmac
import math
import re
import secrets
import sqlite3
import time

from apps import models
from apps.http import make_cookie
from apps.translations import get_language
from root import settings


GUEST_TOKEN_RE = re.compile(r"[A-Za-z0-9_-]{43}")
TELEGRAM_NAME_FALLBACK = "Ученик"
WEAK_PASSWORDS = (
    "123456", "1234567", "12345678", "123456789", "1234567890", "87654321", "111111", "000000",
    "password", "password1", "qwerty", "qwerty123", "1q2w3e4r", "iloveyou",
    "admin", "admin123", "admin1234", "admin2026", "administrator", "entmaster",
)


# ── Помощники ──

def token_hash(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def is_demo_login(login):
    return login.lower().endswith("@" + settings.DEMO_EMAIL_DOMAIN)


def is_blocked_demo_admin(user):
    return settings.SHARE_MODE and user.is_admin and is_demo_login(user.login)


# ── Пароль и вход ──

def authenticate(login, password):
    user = models.find_user(login)
    if user is None:
        models.check_password(password, "00" * 16, "0" * 64)
        return None
    return user if user.check_password(password) else None


def login_wait_minutes(login, now=None):
    now = time.time() if now is None else now
    failures = models.login_failures_since(login, now - settings.LOGIN_LOCK_SECONDS)
    if len(failures) < settings.LOGIN_MAX_FAILURES:
        return 0
    unlock_at = failures[-settings.LOGIN_MAX_FAILURES] + settings.LOGIN_LOCK_SECONDS
    return max(1, math.ceil((unlock_at - now) / 60))


def note_login(login, success):
    if success:
        models.clear_login_failures(login)
    else:
        models.record_login_failure(login, time.time())


def weak_admin_logins(skip_demo=True):
    weak = []
    for admin in models.admins():
        if skip_demo and is_demo_login(admin.login):
            continue
        candidates = (*WEAK_PASSWORDS, admin.login, admin.login.split("@")[0])
        if any(admin.check_password(candidate) for candidate in candidates):
            weak.append(admin.login)
    return weak


# ── Сессии ──

def login(request, user_id):
    if request.session_key:
        models.delete_session(request.session_key)
    now = time.time()
    models.delete_expired_sessions(now)
    token = secrets.token_urlsafe(32)
    models.create_session(token_hash(token), user_id, secrets.token_urlsafe(32),
                          now + settings.SESSION_LIFETIME_SECONDS)
    return make_cookie(settings.SESSION_COOKIE_NAME, token, settings.SESSION_LIFETIME_SECONDS)


def logout(request):
    if request.session_key:
        models.delete_session(request.session_key)
    return make_cookie(settings.SESSION_COOKIE_NAME, "", 0)


def attach_user(request):
    token = request.cookies.get(settings.SESSION_COOKIE_NAME, "")
    if token:
        key = token_hash(token)
        user, csrf_token = models.get_session(key, time.time())
        if user is not None and not is_blocked_demo_admin(user):
            request.user, request.csrf_token, request.session_key = user, csrf_token, key
            return
    guest_token = request.cookies.get(settings.GUEST_CSRF_COOKIE_NAME, "")
    if not GUEST_TOKEN_RE.fullmatch(guest_token):
        guest_token = secrets.token_urlsafe(32)
        request.new_guest_csrf = guest_token
    request.csrf_token = guest_token


def guest_csrf_cookie(token):
    return make_cookie(settings.GUEST_CSRF_COOKIE_NAME, token, settings.SESSION_LIFETIME_SECONDS)


def check_csrf(request):
    sent = request.post("csrf_token")
    return bool(request.csrf_token) and hmac.compare_digest(sent, request.csrf_token)


# ── Вход из Telegram ──

def telegram_login_url(telegram_id, telegram_name):
    token = secrets.token_urlsafe(32)
    name = " ".join(telegram_name.split())[: settings.NAME_MAX_LENGTH] or TELEGRAM_NAME_FALLBACK
    models.create_telegram_token(token_hash(token), telegram_id, name,
                                 time.time() + settings.TELEGRAM_LOGIN_TOKEN_MINUTES * 60)
    return f"{settings.SITE_URL}/tg/login?token={token}"


def peek_telegram_token(token):
    if not token or len(token) > 200:
        return None
    return models.get_telegram_token(token_hash(token), time.time())


def use_telegram_token(token):
    if not token or len(token) > 200:
        return False
    return models.use_telegram_token(token_hash(token), time.time())


def create_telegram_user(telegram_id, name):
    login_name = f"tg{telegram_id}"
    clean_name = " ".join(name.split())[: settings.NAME_MAX_LENGTH] or TELEGRAM_NAME_FALLBACK
    try:
        user_id = models.create_user(clean_name, login_name, secrets.token_urlsafe(32), get_language())
    except sqlite3.IntegrityError:
        user_id = models.find_user(login_name).id
    models.bind_telegram(user_id, telegram_id)
    return user_id
