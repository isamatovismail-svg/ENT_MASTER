import random
import re
from datetime import date, datetime
from functools import wraps
from urllib.parse import quote, urlencode

from apps import auth, ent, models
from apps.forms import DEMO_ADMIN_BLOCKED, LanguageForm, LoginForm, PasswordForm, RegisterForm, normalize_login
from apps.http import Response, html_response, make_cookie, redirect
from apps.template_engine import FILTERS, render_to_string
from apps.translations import LANGUAGE_NAMES, LANGUAGES, SWITCH_LABELS, get_language, t, Translated
from root import settings


THEMES = ("light", "dark", "auto")
THEME_SCHEMES = {"light": "light", "dark": "dark", "auto": "light dark"}
THEME_LINKS = (("light", "☀", "Светлая тема"), ("dark", "☾", "Тёмная тема"), ("auto", "Авто", "Как в системе"))
STRONG_PERCENT = 70
MODE_NAMES = Translated({ent.MOCK: "Пробный ЕНТ", ent.PRACTICE: "Тренировка"})
INVALID_TELEGRAM_LINK = ("Ссылка для входа недействительна: она одноразовая и действует 10 минут. "
                         "Получите новую в боте — команда /start, кнопка «Войти на сайт».")

MESSAGES = {
    "registered": ("success", "Аккаунт создан. Добро пожаловать в ENT MASTER!"),
    "logged_out": ("info", "Вы вышли из аккаунта."),
    "login_required": ("info", "Войдите, чтобы открыть эту страницу."),
    "language_saved": ("success", "Язык сохранён: интерфейс и вопросы теперь на выбранном языке."),
    "password_saved": ("success", "Пароль изменён. Войдите с новым паролем на других устройствах."),
    "saved": ("success", "Ответы сохранены."),
    "resume": ("info", "У вас уже есть незавершённый пробный ЕНТ — продолжайте его."),
    "time_up": ("warning", "Время вышло — тест завершён автоматически. "
                           "Засчитаны ответы, сохранённые до окончания времени."),
    "bad_pair": ("error", "Выберите пару профильных предметов из списка."),
    "bad_subject": ("error", "Выберите предмет из списка."),
    "no_questions": ("error", "В банке нет вопросов для этого теста. Запустите make seed."),
    "tg_linked": ("success", "Готово! Telegram привязан — результаты из бота сохраняются в этот аккаунт."),
    "banner_saved": ("success", "Баннер сохранён."),
    "banner_deleted": ("info", "Баннер удалён."),
    "q_created": ("success", "Вопрос добавлен в банк и уже участвует в случайной выборке тестов."),
    "q_updated": ("success", "Изменения вопроса сохранены."),
    "q_deleted": ("success", "Вопрос удалён из банка."),
    "q_archived": ("success", "Вопрос убран из банка. Он был в попытках учеников, поэтому его разбор в старых "
                              "попытках сохранён."),
    "q_missing": ("error", "Такого вопроса нет — возможно, его уже удалили."),
    "user_password": ("success", "Новый пароль сохранён. Передайте его ученику — все его сессии завершены."),
}
CSRF_ERROR = "Форма устарела. Обновите страницу и попробуйте ещё раз."


# ── Помощники ──

def safe_next(value, default="/dashboard"):
    if value.startswith("/") and not value.startswith("//") and "\\" not in value:
        return value
    return default


def format_datetime(timestamp):
    if timestamp is None:
        return "—"
    return datetime.fromtimestamp(timestamp).strftime("%d.%m.%Y %H:%M")


def format_duration(seconds):
    hours, minutes = divmod(seconds // 60, 60)
    if hours:
        return t("{hours} ч {minutes} мин", hours=hours, minutes=f"{minutes:02d}")
    if minutes:
        return t("{minutes} мин", minutes=minutes)
    return t("меньше минуты")


def grade_class(value):
    if value >= STRONG_PERCENT:
        return "grade-good"
    if value >= 40:
        return "grade-mid"
    return "grade-low"


def mark_from_name(name):
    words = [word for word in re.findall(r"[^\W\d_]+", name) if len(word) > 2]
    if len(words) == 1:
        return words[0][:2].capitalize()
    return "".join(word[0].upper() for word in words[:2])


def subject_marks():
    marks = {}
    for code, subject in settings.SUBJECTS.items():
        mark = mark_from_name(subject.name)
        if mark in marks.values():
            words = [word for word in re.findall(r"[^\W\d_]+", subject.name) if len(word) > 2]
            mark = words[0][0].upper() + words[-1][:2].capitalize()
        marks[code] = mark
    return marks


def subject_mark(code):
    return subject_marks().get(code, mark_from_name(str(code)))


FILTERS["mark"] = subject_mark
FILTERS["subject"] = lambda code: settings.SUBJECTS[code].name if code in settings.SUBJECTS else code
FILTERS["datetime"] = format_datetime


def current_url(request):
    query = {key: value for key, value in request.query.items() if key != "msg"}
    return request.path + ("?" + urlencode(query, doseq=True) if query else "")


def language_links(request):
    back = quote(current_url(request), safe="")
    return [{"code": code, "label": SWITCH_LABELS[code], "href": f"/lang/{code}?next={back}",
             "active": code == get_language()} for code in LANGUAGES]


def theme_links(request, theme):
    back = quote(current_url(request), safe="")
    return [{"code": code, "mark": t(mark), "label": t(label), "href": f"/theme/{code}?next={back}",
             "active": code == theme} for code, mark, label in THEME_LINKS]


def request_language(request, accept_language=""):
    if request.user is not None:
        return request.user.language if request.user.language in LANGUAGES else "ru"
    chosen = request.cookies.get(settings.LANGUAGE_COOKIE_NAME, "")
    if chosen in LANGUAGES:
        return chosen
    return "kk" if accept_language.lower().startswith("kk") else "ru"


def request_theme(request):
    chosen = request.cookies.get(settings.THEME_COOKIE_NAME, "")
    return chosen if chosen in THEMES else "auto"


def notice_for(request):
    message = MESSAGES.get(request.get("msg")) if request else None
    return {"kind": message[0], "text": t(message[1])} if message else None


def language_choices(selected):
    return [{"code": code, "name": LANGUAGE_NAMES[code], "checked": code == selected} for code in LANGUAGES]


def render(request, template, context=None, status=200):
    theme = request_theme(request)
    values = {
        "user": request.user, "csrf_token": request.csrf_token, "lang": get_language(),
        "lang_links": language_links(request), "theme_links": theme_links(request, theme),
        "theme": theme, "color_scheme": THEME_SCHEMES[theme], "notice": notice_for(request),
    }
    values.update(context or {})
    return html_response(render_to_string(template, values), status)


def error_page(request, status, message):
    return render(request, "error.html", {"code": status, "message": message, "notice": None}, status)


def not_found(request):
    return render(request, "404.html", {"notice": None}, 404)


def method_not_allowed(request):
    return error_page(request, 405, t("Этот адрес не поддерживает такой запрос."))


def server_error(request):
    return error_page(request, 500, t("Что-то пошло не так. Попробуйте обновить страницу чуть позже."))


def login_required(view):
    @wraps(view)
    def wrapper(request, **kwargs):
        if request.user is None:
            return redirect("/login?" + urlencode({"next": request.path, "msg": "login_required"}))
        if request.method == "POST" and not auth.check_csrf(request):
            return error_page(request, 403, t(CSRF_ERROR))
        return view(request, **kwargs)
    return wrapper


def csrf_protected(view):
    @wraps(view)
    def wrapper(request, **kwargs):
        if request.method == "POST" and not auth.check_csrf(request):
            return error_page(request, 403, t(CSRF_ERROR))
        return view(request, **kwargs)
    return wrapper


def banner(placement, user):
    if user is not None and user.is_admin:
        return None
    candidates = models.active_banners(placement, date.today().isoformat())
    if not candidates:
        return None
    chosen = random.choice(candidates)
    models.count_banner_impression(chosen["id"])
    return chosen


def attempt_title(attempt):
    if attempt.mode == ent.MOCK:
        profile = attempt.subjects[len(settings.COMPULSORY_CODES):]
        return t("Пробный ЕНТ: ") + " + ".join(settings.SUBJECTS[code].name for code in profile)
    return t("Тренировка: ") + settings.SUBJECTS[attempt.subjects[0]].name


def attempt_url(attempt):
    if attempt.mode == ent.PRACTICE:
        return f"/practice/{attempt.id}"
    return f"/attempt/{attempt.id}/{attempt.subjects[0]}"


def attempt_row(attempt):
    value = ent.percent(attempt.score, attempt.max_score)
    mark = subject_mark(attempt.subjects[0]) if attempt.mode == ent.PRACTICE else t("ЕНТ")
    return {"id": attempt.id, "title": attempt_title(attempt), "what": attempt_title(attempt).split(": ", 1)[1],
            "mode": MODE_NAMES[attempt.mode], "mark": mark, "date": format_datetime(attempt.finished_at),
            "score": attempt.score, "max": attempt.max_score, "percent": value, "grade": grade_class(value)}


# ── Язык и тема ──

def switch_language(request, code):
    if code not in LANGUAGES:
        return not_found(request)
    if request.user is not None:
        models.set_language(request.user.id, code)
    cookie = make_cookie(settings.LANGUAGE_COOKIE_NAME, code, settings.COOKIE_YEAR_SECONDS, http_only=False)
    return redirect(safe_next(request.get("next"), "/"), cookies=[cookie])


def switch_theme(request, code):
    if code not in THEMES:
        return not_found(request)
    cookie = make_cookie(settings.THEME_COOKIE_NAME, code, settings.COOKIE_YEAR_SECONDS, http_only=False)
    return redirect(safe_next(request.get("next"), "/"), cookies=[cookie])


# ── Главная ──

def home(request):
    language = get_language()
    profile = settings.PROFILE_EXAMPLE
    pairs = [{"first": first, "second": second} for index, (first, second) in enumerate(settings.PROFILE_PAIRS)
             if index in settings.pairs_for(language)]
    return render(request, "home.html", {
        "compulsory": [settings.SUBJECTS[code] for code in settings.COMPULSORY_CODES],
        "profile_mark": mark_from_name(t("Профильный предмет")),
        "profile_numbers": [1, 2],
        "pairs": pairs,
        "profile_questions": profile.question_count,
        "profile_score": profile.max_score,
        "total_questions": settings.MOCK_TOTAL_QUESTIONS,
        "max_score": settings.MOCK_MAX_SCORE,
        "duration_hours": settings.MOCK_DURATION_MINUTES // 60,
        "subjects_count": len(settings.SUBJECTS),
        "practice_count": settings.PRACTICE_QUESTION_COUNT,
        "ad": banner("landing", request.user),
    })


# ── Регистрация и вход ──

@csrf_protected
def register(request):
    if request.user is not None:
        return redirect("dashboard")
    form = RegisterForm(request, language=get_language())
    if request.method == "POST":
        form.data["language"] = request.post("language") or get_language()
        if form.is_valid():
            user_id = form.save()
            return redirect("/dashboard?msg=registered", cookies=[auth.login(request, user_id)])
    return render(request, "register.html", {"form": form, "min_length": settings.PASSWORD_MIN_LENGTH,
                                             "languages": language_choices(form.data.get("language"))},
                  400 if form.errors else 200)


@csrf_protected
def login(request):
    if request.user is not None and request.method == "GET":
        return redirect("dashboard")
    form = LoginForm(request) if request.method == "POST" else LoginForm(login=request.get("login"))
    next_url = safe_next(request.post("next") or request.get("next"))
    if request.method == "POST" and form.is_valid():
        return redirect(next_url, cookies=[auth.login(request, form.user.id)])
    status = 429 if form.locked else 400 if form.errors else 200
    return render(request, "login.html", {"form": form, "next": next_url}, status)


def logout(request):
    if request.user is None:
        return redirect("home")
    if not auth.check_csrf(request):
        return error_page(request, 403, t(CSRF_ERROR))
    return redirect("/?msg=logged_out", cookies=[auth.logout(request)])


@csrf_protected
def telegram_login(request):
    token = request.post("token") or request.get("token")
    info = auth.peek_telegram_token(token)
    if info is None:
        return error_page(request, 400, t(INVALID_TELEGRAM_LINK))
    linked = models.get_user_by_telegram(info["telegram_id"])
    errors = []
    if request.method == "POST":
        action = request.post("action")
        user_id = 0
        if action == "link":
            user = auth.authenticate(normalize_login(request.post("login")), request.post("password"))
            if user is None:
                errors.append(t("Неверный телефон/почта или пароль."))
            else:
                user_id = user.id
        elif action == "current" and request.user is not None:
            user_id = request.user.id
        elif action == "login" and linked is not None:
            user_id = linked.id
        elif action == "new" and linked is None:
            user_id = -1
        if user_id:
            return finish_telegram_login(request, token, info, action, user_id)
    return render(request, "tg_login.html", {
        "token": token, "info": info, "linked": linked, "errors": errors, "login": request.post("login"),
        "can_link_current": request.user is not None and (linked is None or linked.id != request.user.id),
    }, 400 if errors or request.method == "POST" else 200)


def finish_telegram_login(request, token, info, action, user_id):
    target = models.get_user(user_id) if user_id > 0 else None
    if target is not None and auth.is_blocked_demo_admin(target):
        return error_page(request, 403, t(DEMO_ADMIN_BLOCKED))
    if not auth.use_telegram_token(token):
        return error_page(request, 400, t(INVALID_TELEGRAM_LINK))
    if action == "new":
        user_id = auth.create_telegram_user(info["telegram_id"], info["telegram_name"])
    elif action in ("link", "current"):
        models.bind_telegram(user_id, info["telegram_id"])
    return redirect("/dashboard?msg=tg_linked", cookies=[auth.login(request, user_id)])


# ── Кабинет ──

def stat_card(title, value, unit, note):
    return {"title": title, "value": value, "unit": unit, "note": note}


def stat_cards(attempts, mocks, best, last):
    practices = len(attempts) - len(mocks)
    cards = [
        stat_card(t("Лучший балл"), best.score if best else "—", t("из {n}", n=settings.MOCK_MAX_SCORE),
                  t("лучший пробный ЕНТ") if best else t("пройдите пробный ЕНТ")),
        stat_card(t("Последний балл"), last.score if last else "—", t("из {n}", n=last.max_score) if last else "",
                  attempt_title(last) if last else t("здесь появится последний тест")),
        stat_card(t("Всего попыток"), len(attempts), "",
                  t("пробных: {mocks} · тренировок: {practices}", mocks=len(mocks), practices=practices)),
    ]
    if mocks:
        average = round(sum(attempt.score for attempt in mocks) / len(mocks))
        cards.append(stat_card(t("Средний балл"), average, t("из {n}", n=settings.MOCK_MAX_SCORE),
                               t("среднее по пробным ЕНТ")))
    elif attempts:
        average = round(sum(ent.percent(a.score, a.max_score) for a in attempts) / len(attempts))
        cards.append(stat_card(t("Средний балл"), average, "%", t("среднее по тренировкам")))
    else:
        cards.append(stat_card(t("Средний балл"), "—", "", t("пока нет попыток")))
    return cards


def goal_text(best):
    if best is None:
        return t("Пройдите пробный ЕНТ — и здесь будет видно, сколько осталось до 140.")
    left = settings.MOCK_MAX_SCORE - best.score
    text = t("Максимальный балл! Так держать") if left == 0 else t("До максимума осталось {left} баллов.", left=left)
    if best.max_score < settings.MOCK_MAX_SCORE:
        text += " " + t("В вашем лучшем тесте можно было набрать {n}: банк вопросов пока неполный.", n=best.max_score)
    return text


@login_required
def dashboard(request):
    user_id = request.user.id
    ent.finish_expired_attempts(user_id)
    attempts = models.get_finished_attempts(user_id)
    mocks = [attempt for attempt in attempts if attempt.mode == ent.MOCK]
    best = max(mocks, key=lambda attempt: (attempt.score, attempt.id)) if mocks else None
    strengths = ent.subject_strengths(user_id)
    weak = [item for item in reversed(strengths) if item.percent < STRONG_PERCENT][:3]
    mock = models.get_in_progress_attempt(user_id, ent.MOCK)
    practice = models.get_in_progress_attempt(user_id, ent.PRACTICE)
    best_score = best.score if best else 0
    return render(request, "dashboard.html", {
        "cards": stat_cards(attempts, mocks, best, attempts[0] if attempts else None),
        "best_score": best_score,
        "goal_percent": ent.percent(best_score, settings.MOCK_MAX_SCORE),
        "goal_text": goal_text(best),
        "max_score": settings.MOCK_MAX_SCORE,
        "strong": [item for item in strengths if item.percent >= STRONG_PERCENT][:3],
        "weak": weak,
        "weak_topics": ent.weak_topics(user_id, 3),
        "strong_empty": t("Пока нет предметов с результатом от {n}%.", n=STRONG_PERCENT),
        "weak_empty": t("Слабых предметов не найдено — или ещё мало попыток."),
        "topics_empty": t("Слабых тем пока нет — или по темам ещё мало заданий."),
        "recent": [attempt_row(attempt) for attempt in attempts[:5]],
        "mock": mock,
        "mock_left": format_duration(ent.remaining_seconds(mock)) if mock else "",
        "mock_url": attempt_url(mock) if mock else "",
        "practice": practice,
        "practice_url": attempt_url(practice) if practice else "",
        "total_questions": settings.MOCK_TOTAL_QUESTIONS,
        "duration_hours": settings.MOCK_DURATION_MINUTES // 60,
        "plan_text": (t("Тренировка: {subject} · {n} вопросов", subject=weak[0].name, n=settings.PRACTICE_QUESTION_COUNT)
                      if weak else t("Тренировка · {n} вопросов", n=settings.PRACTICE_QUESTION_COUNT)),
        "ad": banner("dashboard", request.user),
    })


@login_required
def history(request):
    ent.finish_expired_attempts(request.user.id)
    attempts = [attempt_row(attempt) for attempt in models.get_finished_attempts(request.user.id)]
    return render(request, "history.html", {"attempts": attempts, "ad": banner("history", request.user)})


@login_required
def profile(request):
    password_form = PasswordForm(request) if request.method == "POST" else PasswordForm()
    if request.method == "POST" and password_form.is_valid():
        models.set_password(request.user.id, password_form.cleaned_data["password"])
        return redirect("/profile?msg=password_saved", cookies=[auth.login(request, request.user.id)])
    return render(request, "profile.html", {
        "languages": language_choices(get_language()), "password_form": password_form,
        "min_length": settings.PASSWORD_MIN_LENGTH,
    }, 400 if password_form.errors else 200)


@login_required
def profile_language(request):
    form = LanguageForm(request)
    if not form.is_valid():
        return error_page(request, 400, form.errors[0])
    code = form.cleaned_data["language"]
    models.set_language(request.user.id, code)
    cookie = make_cookie(settings.LANGUAGE_COOKIE_NAME, code, settings.COOKIE_YEAR_SECONDS, http_only=False)
    return redirect("/profile?msg=language_saved", cookies=[cookie])


# ── Пробный ЕНТ: выбор пары ──

def availability_row(code, counts):
    return {"code": code, "name": settings.SUBJECTS[code].name, "have": ent.available(code, counts),
            "need": settings.SUBJECTS[code].question_count}


@login_required
def choose_pair(request):
    user_id = request.user.id
    ent.finish_expired_attempts(user_id)
    language = models.get_language(user_id)
    counts = models.question_counts(language)
    cards = []
    for index, pair in enumerate(settings.PROFILE_PAIRS):
        if index not in settings.pairs_for(language):
            continue
        total = ent.pair_question_count(index, counts)
        cards.append({"index": index, "pair": pair, "subjects": [availability_row(code, counts) for code in pair],
                      "title": " + ".join(settings.SUBJECTS[code].name for code in pair), "total": total,
                      "time": format_duration(ent.mock_duration_minutes(total) * 60),
                      "complete": total >= settings.MOCK_TOTAL_QUESTIONS})
    in_progress = models.get_in_progress_attempt(user_id, ent.MOCK)
    return render(request, "choose_pair.html", {
        "compulsory": [availability_row(code, counts) for code in settings.COMPULSORY_CODES],
        "cards": cards,
        "any_incomplete": any(not card["complete"] for card in cards),
        "in_progress": in_progress,
        "in_progress_title": attempt_title(in_progress) if in_progress else "",
        "in_progress_url": attempt_url(in_progress) if in_progress else "",
        "total_questions": settings.MOCK_TOTAL_QUESTIONS,
        "max_score": settings.MOCK_MAX_SCORE,
        "duration_hours": settings.MOCK_DURATION_MINUTES // 60,
        "duration_minutes": settings.MOCK_DURATION_MINUTES,
    })


@login_required
def start_mock(request):
    user_id = request.user.id
    ent.finish_expired_attempts(user_id)
    try:
        pair_index = int(request.post("pair", "-1"))
    except ValueError:
        return redirect("/mock?msg=bad_pair")
    existing = models.get_in_progress_attempt(user_id, ent.MOCK)
    if existing is not None:
        return redirect(attempt_url(existing) + "?msg=resume")
    if pair_index not in settings.pairs_for(models.get_language(user_id)):
        return redirect("/mock?msg=bad_pair")
    try:
        attempt_id = ent.build_mock(user_id, pair_index)
    except ent.TestBuildError:
        return redirect("/mock?msg=no_questions")
    return redirect(attempt_url(models.get_attempt(attempt_id, user_id)))


# ── Задание: форма и разбор ──

def question_block(answer, label, allow_skip=True):
    if answer.qtype == settings.MATCHING:
        kind, hint = "matching", t("Сопоставьте каждую строку с вариантом.")
    elif answer.qtype == settings.MULTIPLE:
        kind, hint = "checkbox", t("Выберите все верные варианты.")
    else:
        kind, hint = "radio", t("Выберите один вариант.")
    chosen = answer.chosen or []
    letters = settings.OPTION_LETTERS[: len(answer.options)]
    return {
        "answer": answer, "label": label, "kind": kind, "hint": hint, "name": ent.field_name(answer),
        "type_name": settings.QUESTION_TYPE_NAMES[answer.qtype], "points": ent.max_points(answer.qtype),
        "options": [{"letter": letter, "text": text, "checked": letter in chosen}
                    for letter, text in zip(letters, answer.options)],
        "rows": [{"number": index + 1, "left": left, "name": f"{ent.field_name(answer)}_{index}",
                  "current": chosen[index] if index < len(chosen) else ""} for index, left in enumerate(answer.left)],
        "letters": letters, "allow_skip": allow_skip, "no_answer": not chosen,
    }


def option_label(answer, letter):
    index = settings.OPTION_LETTERS.find(letter)
    if letter and 0 <= index < len(answer.options):
        return f"{letter}) {answer.options[index]}"
    return "—"


def review_block(answer):
    chosen, correct = set(answer.chosen or []), set(answer.correct)
    options = []
    for letter, text in zip(settings.OPTION_LETTERS, answer.options):
        if letter in correct and letter in chosen:
            kind, tag = "ro-correct ro-chosen", t("✓ ваш ответ — верно")
        elif letter in correct:
            kind, tag = "ro-correct", t("✓ правильный ответ")
        elif letter in chosen:
            kind, tag = "ro-wrong ro-chosen", t("✗ ваш ответ")
        else:
            kind, tag = "", ""
        options.append({"letter": letter, "text": text, "kind": kind, "tag": tag})
    rows = []
    mine_all = answer.chosen or []
    for index, left in enumerate(answer.left):
        mine = mine_all[index] if index < len(mine_all) else ""
        right = answer.correct[index] if index < len(answer.correct) else ""
        rows.append({"number": index + 1, "left": left, "ok": mine == right and mine != "",
                     "mine": option_label(answer, mine) if mine else t("нет ответа"),
                     "right": option_label(answer, right)})
    return {"answer": answer, "options": options, "rows": rows, "state": ent.answer_state(answer),
            "max": ent.max_points(answer.qtype), "matching": answer.qtype == settings.MATCHING,
            "letters": list(zip(settings.OPTION_LETTERS, answer.options))}


# ── Тренировка ──

@login_required
def choose_practice(request):
    counts = models.question_counts(models.get_language(request.user.id))
    groups = {True: [], False: []}
    for subject in settings.SUBJECTS.values():
        total = sum(counts.get((subject.code, qtype), 0) for qtype in settings.QUESTION_TYPES)
        groups[subject.compulsory].append({"code": subject.code, "name": subject.name, "total": total})
    practice = models.get_in_progress_attempt(request.user.id, ent.PRACTICE)
    return render(request, "practice.html", {
        "compulsory": groups[True], "profile": groups[False], "count": settings.PRACTICE_QUESTION_COUNT,
        "practice": practice, "practice_url": attempt_url(practice) if practice else "",
    })


@login_required
def start_practice(request):
    subject = request.post("subject")
    if subject not in settings.SUBJECTS:
        return redirect("/practice?msg=bad_subject")
    user_id = request.user.id
    existing = models.get_in_progress_attempt(user_id, ent.PRACTICE)
    if existing is not None and existing.subjects == [subject] and \
            not any(answer.checked for answer in models.get_answers(existing.id)):
        return redirect("practice_question", existing.id)
    try:
        attempt_id = ent.build_practice(user_id, subject)
    except ent.TestBuildError:
        return redirect("/practice?msg=no_questions")
    return redirect("practice_question", attempt_id)


def practice_attempt(request, attempt_id):
    attempt = models.get_attempt(attempt_id, request.user.id)
    return attempt if attempt is not None and attempt.mode == ent.PRACTICE else None


def practice_head(attempt, answers, current):
    steps = []
    for answer in answers:
        if answer.position == current:
            state = "step-current"
        elif answer.checked:
            state = "step-" + ent.answer_state(answer)
        else:
            state = "step-todo"
        steps.append({"number": answer.position, "state": state})
    checked = [answer for answer in answers if answer.checked]
    return {"code": attempt.subjects[0], "current": current, "total": len(answers), "steps": steps,
            "score": sum(answer.points for answer in checked),
            "score_max": sum(ent.max_points(answer.qtype) for answer in checked)}


@login_required
def practice_question(request, attempt_id):
    attempt = practice_attempt(request, attempt_id)
    if attempt is None:
        return not_found(request)
    if attempt.is_finished:
        return redirect("result", attempt.id)
    answers = models.get_answers(attempt.id)
    if request.method == "POST":
        try:
            answer_id = int(request.post("question"))
        except ValueError:
            return redirect("practice_question", attempt.id)
        answer = next((item for item in answers if item.id == answer_id), None)
        if answer is None:
            return redirect("practice_question", attempt.id)
        if not answer.checked:
            ent.check_practice_answer(attempt, answer, {} if request.post("skip") else request.form)
        return redirect("practice_review", attempt.id, answer.position)
    current = next((answer for answer in answers if not answer.checked), None)
    if current is None:
        return redirect("practice_review", attempt.id, answers[-1].position)
    return render(request, "practice_question.html", {
        "attempt": attempt, "head": practice_head(attempt, answers, current.position),
        "question": question_block(current, t("Вопрос {n}", n=current.position), allow_skip=False),
    })


@login_required
def practice_review(request, attempt_id, number):
    attempt = practice_attempt(request, attempt_id)
    if attempt is None:
        return not_found(request)
    answers = models.get_answers(attempt.id)
    answer = next((item for item in answers if item.position == number), None)
    if answer is None:
        return not_found(request)
    if not answer.checked:
        return redirect("result", attempt.id) if attempt.is_finished else redirect("practice_question", attempt.id)
    state = ent.answer_state(answer)
    verdicts = {"ok": ("✓", t("Верно!")), "partial": ("≈", t("Почти! Одна ошибка")),
                "wrong": ("✗", t("Неверно") if answer.chosen else t("Без ответа"))}
    return render(request, "practice_review.html", {
        "attempt": attempt, "head": practice_head(attempt, answers, answer.position),
        "mark": verdicts[state][0], "verdict": verdicts[state][1], "review": review_block(answer),
        "label": t("Вопрос {n}", n=answer.position), "type_name": settings.QUESTION_TYPE_NAMES[answer.qtype],
        "remaining": any(not item.checked for item in answers),
    })


# ── Пробный ЕНТ: разделы ──

def active_attempt(request, attempt_id):
    attempt = models.get_attempt(attempt_id, request.user.id)
    if attempt is None:
        return None, not_found(request)
    if attempt.is_finished:
        return None, redirect("result", attempt.id)
    if ent.is_expired(attempt):
        ent.finish_attempt(attempt)
        return None, redirect(f"/result/{attempt.id}?msg=time_up")
    return attempt, None


def mock_attempt(request, attempt_id):
    attempt, early = active_attempt(request, attempt_id)
    if early is None and attempt.mode == ent.PRACTICE:
        return None, redirect(attempt_url(attempt))
    return attempt, early


def timer(attempt):
    left = ent.remaining_seconds(attempt)
    total = max(ent.total_seconds(attempt), 1)
    return {"left": format_duration(left), "low": left < 15 * 60, "total": total, "used": total - left,
            "end": datetime.fromtimestamp(attempt.deadline).strftime("%H:%M")}


def shortage_text(attempt, subject):
    items = [item for item in attempt.shortage if item["subject"] == subject]
    if not items:
        return ""
    parts = [t("{subject} — «{qtype}»: {have} из {need}", subject=settings.SUBJECTS[item["subject"]].name,
               qtype=settings.QUESTION_TYPE_NAMES[item["type"]], have=item["have"], need=item["need"])
             for item in items]
    return t("Банк вопросов неполный, тест собран из имеющихся заданий. ") + "; ".join(parts) + "."


@login_required
def section(request, attempt_id, subject):
    attempt, early = mock_attempt(request, attempt_id)
    if early is not None:
        return early
    if subject not in attempt.subjects:
        return not_found(request)
    answers = models.get_answers(attempt.id)
    current = [answer for answer in answers if answer.subject == subject]
    if request.method == "POST":
        if request.post("section") == subject:
            models.save_answers(attempt.id, ent.parse_section(current, request.form))
        if request.post("finish"):
            return redirect("finish", attempt.id)
        target = request.post("goto")
        if target in attempt.subjects and target != subject:
            return redirect("section", attempt.id, target)
        return redirect(f"/attempt/{attempt.id}/{subject}?msg=saved")
    index = attempt.subjects.index(subject)
    answered = sum(1 for answer in answers if answer.chosen)
    tabs = [{"code": code, "active": code == subject, "total": len([a for a in answers if a.subject == code]),
             "answered": sum(1 for a in answers if a.subject == code and a.chosen)} for code in attempt.subjects]
    return render(request, "test.html", {
        "attempt": attempt, "subject": subject, "tabs": tabs, "timer": timer(attempt),
        "questions": [question_block(answer, t("Задание {n}", n=answer.position)) for answer in current],
        "answered": answered, "total": max(len(answers), 1),
        "progress": t("Отвечено {answered} из {total}", answered=answered, total=len(answers)),
        "previous": attempt.subjects[index - 1] if index > 0 else "",
        "following": attempt.subjects[index + 1] if index < len(attempt.subjects) - 1 else "",
        "shortage": shortage_text(attempt, subject),
    })


@login_required
def finish(request, attempt_id):
    if request.method == "POST":
        attempt, early = active_attempt(request, attempt_id)
        if early is not None:
            return early
        ent.finish_attempt(attempt)
        return redirect("result", attempt.id)
    attempt, early = mock_attempt(request, attempt_id)
    if early is not None:
        return early
    answers = models.get_answers(attempt.id)
    rows = [{"code": code, "total": len([a for a in answers if a.subject == code]),
             "answered": sum(1 for a in answers if a.subject == code and a.chosen)} for code in attempt.subjects]
    return render(request, "finish_confirm.html", {
        "attempt": attempt, "rows": rows, "timer": timer(attempt), "back_url": attempt_url(attempt),
        "unanswered": sum(row["total"] - row["answered"] for row in rows),
    })


# ── Результат и разбор ──

def cheer(value):
    if value >= 85:
        return t("Отличный результат!")
    if value >= STRONG_PERCENT:
        return t("Хороший результат — ещё немного до максимума")
    if value >= 40:
        return t("Неплохо! Разберите ошибки ниже — это самый быстрый рост")
    return t("Не сдавайтесь: прочитайте объяснения и попробуйте ещё раз")


def result_context(attempt):
    answers = models.get_answers(attempt.id)
    scores = ent.subject_scores(attempt, answers)
    value = ent.percent(attempt.score, attempt.max_score)
    sections = []
    for item in scores:
        items = [answer for answer in answers if answer.subject == item.code]
        sections.append({"score": item, "reviews": [review_block(answer) for answer in items],
                         "mistakes": sum(1 for answer in items if ent.answer_state(answer) != "ok")})
    return {
        "attempt": attempt, "row": attempt_row(attempt), "scores": scores, "sections": sections,
        "is_mock": attempt.mode == ent.MOCK, "percent": value, "ring": f"p-{min(100, max(0, round(value / 5) * 5))}",
        "cheer": cheer(value), "official_max": settings.MOCK_MAX_SCORE,
        "duration": format_duration(int((attempt.finished_at or attempt.started_at) - attempt.started_at)),
    }


@login_required
def result(request, attempt_id):
    attempt = models.get_attempt(attempt_id, request.user.id)
    if attempt is None:
        return not_found(request)
    if not attempt.is_finished:
        if not ent.is_expired(attempt):
            return redirect(attempt_url(attempt))
        ent.finish_attempt(attempt)
        attempt = models.get_attempt(attempt_id, request.user.id)
    context = result_context(attempt)
    context["ad"] = banner("result", request.user)
    return render(request, "result.html", context)


# ── Реклама ──

def ad_click(request, banner_id):
    link = models.count_banner_click(banner_id)
    return redirect(link) if link else not_found(request)


def ad_image(request, banner_id):
    found = models.get_banner_image(banner_id)
    if found is None:
        return not_found(request)
    data, mime = found
    return Response(body=data, content_type=mime, headers=[("Cache-Control", "public, max-age=86400")])
