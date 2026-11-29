import sqlite3
from datetime import date, timedelta
from functools import wraps
from urllib.parse import urlencode

from apps import ent, models, topics
from apps.forms import QUESTION_LANGUAGES, BannerForm, PasswordForm, QuestionForm, normalize_login
from apps.http import redirect
from apps.translations import t
from apps.views import (attempt_row, error_page, format_datetime, login_required, not_found, render,
                        result_context, stat_card)
from root import settings


PAGE_SIZE = 30
BANNER_BADGES = {"показывается": "badge-ok", "запланирован": "badge-warn", "закончился": "badge",
                 "выключен": "badge-wrong"}
DUPLICATE_ERROR = ("У этого предмета уже есть вопрос с таким текстом (возможно, удалённый). "
                   "Измените формулировку.")
MENU = (("/admin", "Обзор", "home", "📊"), ("/admin/questions", "Вопросы", "questions", "📋"),
        ("/admin/topics", "Темы НЦТ", "topics", "📚"), ("/admin/banners", "Реклама", "banners", "📣"),
        ("/admin/users", "Пользователи", "users", "👥"))


# ── Помощники ──

def admin_required(view):
    @wraps(view)
    def wrapper(request, **kwargs):
        if not request.user.is_admin:
            return error_page(request, 403, t("Эта страница доступна только администраторам."))
        return view(request, **kwargs)
    return login_required(wrapper)


def admin_render(request, template, section, context=None, status=200):
    values = {"menu": [{"href": href, "label": t(label), "active": key == section, "emoji": emoji}
                       for href, label, key, emoji in MENU]}
    values.update(context or {})
    return render(request, template, values, status)


def short(text, limit=140):
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def back_to_list(subject, message):
    return redirect("/admin/questions?" + urlencode({"subject": subject, "msg": message}))


def banner_status(row, today=None):
    today = today or date.today().isoformat()
    if not row["active"]:
        return "выключен"
    if row["starts_on"] > today:
        return "запланирован"
    if row["ends_on"] < today:
        return "закончился"
    return "показывается"


# ── Обзор ──

def bank_rows(counts):
    rows = []
    for subject in settings.SUBJECTS.values():
        quota = dict(subject.quota)
        cells = [{"have": counts.get((subject.code, qtype), 0), "need": quota.get(qtype, 0)}
                 for qtype in settings.QUESTION_TYPES]
        missing = sum(max(0, cell["need"] - cell["have"]) for cell in cells)
        rows.append({"code": subject.code, "name": subject.name, "cells": cells, "missing": missing,
                     "total": sum(cell["have"] for cell in cells), "norm": subject.question_count})
    return rows


@admin_required
def dashboard(request):
    stats = models.site_stats()
    counts = models.question_counts()
    rows = bank_rows(counts)
    average_mock = round(stats["avg_mock_score"]) if stats["avg_mock_score"] is not None else "—"
    average_percent = round(stats["avg_percent"]) if stats["avg_percent"] is not None else "—"
    cards = [
        stat_card(t("Ученики"), stats["users"], "", t("администраторов: {n}", n=stats["admins"]), "👥"),
        stat_card(t("Вопросов"), sum(counts.values()), "", t("в банке, норма ЕНТ — 120 на тест"), "❓"),
        stat_card(t("Пробных ЕНТ"), stats["mocks"], "",
                  t("средний балл: {score} из {n}", score=average_mock, n=settings.MOCK_MAX_SCORE), "📝"),
        stat_card(t("Тренировок"), stats["practices"], "", t("средний результат: {n}%", n=average_percent), "🎯"),
    ]
    return admin_render(request, "admin/dashboard.html", "home", {
        "cards": cards, "rows": rows, "total_questions": sum(counts.values()),
        "below": sum(1 for row in rows if row["missing"]),
        "type_names": [settings.QUESTION_TYPE_NAMES[qtype] for qtype in settings.QUESTION_TYPES],
    })


# ── Вопросы ──

def question_matches(question, needle):
    haystack = " ".join([question.text, question.context, question.explanation, *question.options, *question.left])
    return needle in haystack.casefold()


@admin_required
def questions(request):
    subject = request.get("subject") if request.get("subject") in settings.SUBJECTS else ""
    search = request.get("q").strip()[:200]
    try:
        page = max(1, int(request.get("page", "1")))
    except ValueError:
        page = 1
    found = models.list_questions(subject or None)
    if search:
        found = [question for question in found if question_matches(question, search.casefold())]
    pages = max(1, -(-len(found) // PAGE_SIZE))
    page = min(page, pages)

    def page_url(number):
        query = {key: value for key, value in (("subject", subject), ("q", search), ("page", number)) if value}
        return "/admin/questions?" + urlencode(query)

    shown = [{"question": question, "short": short(question.text),
              "type": settings.QUESTION_TYPE_NAMES.get(question.qtype, question.qtype)}
             for question in found[(page - 1) * PAGE_SIZE: page * PAGE_SIZE]]
    return admin_render(request, "admin/questions.html", "questions", {
        "subjects": settings.SUBJECTS.values(), "subject": subject, "search": search, "count": len(found),
        "shown": shown, "page": page, "pages": pages,
        "previous_url": page_url(page - 1) if page > 1 else "", "next_url": page_url(page + 1) if page < pages else "",
        "new_query": urlencode({"subject": subject}) if subject else "",
    })


def requested_type(request, default):
    qtype = request.get("type")
    return qtype if qtype in settings.QUESTION_TYPES else default


def question_page(request, form, url, title, status=200, used=0):
    hints = {
        settings.SINGLE: t("Заполните от 2 до 8 вариантов и отметьте один верный."),
        settings.CONTEXT: t("Заполните контекст, от 2 до 8 вариантов и отметьте один верный."),
        settings.MULTIPLE: t("Заполните от 2 до 8 вариантов и отметьте все верные."),
        settings.MATCHING: t("Справа — варианты (A, B, C…), слева — строки. Вариантов может быть больше, чем строк."),
    }
    type_links = []
    for qtype in settings.QUESTION_TYPES:
        query = {"type": qtype, "subject": form.subject} if form.subject else {"type": qtype}
        type_links.append({"href": f"{url}?{urlencode(query)}", "name": settings.QUESTION_TYPE_NAMES[qtype],
                           "active": qtype == form.qtype})
    topic_groups = [{"name": info.name, "code": code, "emoji": info.emoji, "topics": topics.topics_for(code)}
                    for code, info in settings.SUBJECTS.items()]
    return admin_render(request, "admin/question_form.html", "questions", {
        "form": form, "url": url, "title": title, "used": used, "type_links": type_links,
        "subjects": settings.SUBJECTS.values(), "topic_groups": topic_groups,
        "languages": QUESTION_LANGUAGES.items(), "hint": hints[form.qtype],
        "is_matching": form.qtype == settings.MATCHING, "is_context": form.qtype == settings.CONTEXT,
        "input_type": "checkbox" if form.qtype == settings.MULTIPLE else "radio",
        "letters": settings.OPTION_LETTERS, "text_max": 4000, "option_max": 500,
    }, status)


@admin_required
def question_new(request):
    url = "/admin/questions/new"
    if request.method == "POST":
        form = QuestionForm.from_request(request)
        if form.is_valid():
            try:
                models.insert_question(form.question)
            except sqlite3.IntegrityError:
                form.errors = [t(DUPLICATE_ERROR)]
            else:
                return back_to_list(form.question.subject, "q_created")
        return question_page(request, form, url, t("Новый вопрос"), 400)
    subject = request.get("subject")
    form = QuestionForm(subject if subject in settings.SUBJECTS else "", requested_type(request, settings.SINGLE))
    return question_page(request, form, url, t("Новый вопрос"))


@admin_required
def question_edit(request, question_id):
    existing = models.get_question(question_id)
    if existing is None:
        return redirect("/admin/questions?msg=q_missing")
    url = f"/admin/questions/{question_id}/edit"
    title = t("Вопрос #{n}", n=question_id)
    if request.method == "POST":
        form = QuestionForm.from_request(request)
        if form.is_valid(question_id):
            try:
                updated = models.update_question(form.question)
            except sqlite3.IntegrityError:
                form.errors = [t(DUPLICATE_ERROR)]
            else:
                if not updated:
                    return redirect("/admin/questions?msg=q_missing")
                return back_to_list(form.question.subject, "q_updated")
        return question_page(request, form, url, title, 400, existing.used)
    form = QuestionForm.from_question(existing, requested_type(request, existing.qtype))
    return question_page(request, form, url, title, used=existing.used)


@admin_required
def question_delete(request, question_id):
    question = models.get_question(question_id)
    if question is None:
        return redirect("/admin/questions?msg=q_missing")
    if request.method == "POST":
        outcome = models.delete_question(question_id)
        return back_to_list(question.subject, {"deleted": "q_deleted", "archived": "q_archived"}.get(outcome, "q_missing"))
    return admin_render(request, "admin/question_delete.html", "questions", {
        "question": question, "type": settings.QUESTION_TYPE_NAMES[question.qtype],
        "cancel": "/admin/questions?" + urlencode({"subject": question.subject}),
    })


# ── Темы НЦТ ──

@admin_required
def topics_report(request):
    by_language = {lang: models.topic_counts(lang) for lang in settings.LANGUAGES}
    subject = request.get("subject") if request.get("subject") in settings.SUBJECTS else ""
    summary = []
    for code, info in settings.SUBJECTS.items():
        items = topics.topics_for(code)
        covered = {lang: sum(1 for item in items if by_language[lang].get((code, item.code), 0))
                   for lang in settings.LANGUAGES}
        untagged = by_language["ru"].get((code, ""), 0)
        if code not in settings.SHARED_LANGUAGE_SUBJECTS:
            untagged += by_language["kk"].get((code, ""), 0)
        summary.append({"code": code, "name": info.name, "ru": covered["ru"], "kk": covered["kk"],
                        "total": len(items), "untagged": untagged or "—"})
    details = []
    if subject:
        items = topics.topics_for(subject)
        totals = {lang: sum(by_language[lang].get((subject, item.code), 0) for item in items) or 1
                  for lang in settings.LANGUAGES}
        section = None
        for item in items:
            cells = []
            for lang in settings.LANGUAGES:
                n = by_language[lang].get((subject, item.code), 0)
                share = f"{round(n * 100 / totals[lang], 1):g}%".replace(".", ",") if n else "—"
                cells.append({"n": n or t("нет"), "share": share})
            details.append({"topic": item, "cells": cells, "new_section": item.section != section,
                            "empty": not all(by_language[lang].get((subject, item.code), 0)
                                             for lang in settings.LANGUAGES)})
            section = item.section
    return admin_render(request, "admin/topics.html", "topics", {
        "summary": summary, "subject": subject, "details": details,
        "year": topics.SPEC_YEAR, "source": topics.SPEC_SOURCE,
    })


# ── Реклама ──

@admin_required
def banners(request):
    rows = []
    for row in models.list_banners():
        status = banner_status(row)
        rows.append({"row": row, "status": t(status), "badge": BANNER_BADGES[status],
                     "places": ", ".join(settings.BANNER_PLACEMENTS.get(p, p) for p in row["placements"].split(",")),
                     "ctr": f"{row['clicks'] * 100 / row['impressions']:.1f}%".replace(".", ",")
                     if row["impressions"] else "—"})
    return admin_render(request, "admin/banners.html", "banners", {"rows": rows})


def banner_page(request, url, title, form, errors, banner_id=0, status=200):
    chosen = form.placements.split(",")
    places = [{"code": code, "name": name, "checked": code in chosen}
              for code, name in settings.BANNER_PLACEMENTS.items()]
    return admin_render(request, "admin/banner_form.html", "banners", {
        "url": url, "title": title, "form": form, "errors": errors, "banner_id": banner_id, "places": places,
        "max_mb": settings.BANNER_MAX_BYTES // 1_000_000,
    }, status)


@admin_required
def banner_new(request):
    url, title = "/admin/banners/new", t("Новый баннер")
    if request.method == "GET":
        today = date.today()
        form = BannerForm(placements="landing,dashboard", starts_on=today.isoformat(),
                          ends_on=(today + timedelta(days=30)).isoformat())
        return banner_page(request, url, title, form, [])
    form = BannerForm.from_request(request)
    errors = form.validate(image_required=True)
    if errors:
        return banner_page(request, url, title, form, errors, status=400)
    models.create_banner(form)
    return redirect("/admin/banners?msg=banner_saved")


@admin_required
def banner_edit(request, banner_id):
    row = models.get_banner(banner_id)
    if row is None:
        return not_found(request)
    url, title = f"/admin/banners/{banner_id}/edit", t("Баннер #{n}", n=banner_id)
    if request.method == "GET":
        form = BannerForm(row["title"], row["link_url"], row["placements"], row["starts_on"], row["ends_on"],
                          bool(row["active"]))
        return banner_page(request, url, title, form, [], banner_id)
    form = BannerForm.from_request(request)
    errors = form.validate(image_required=False)
    if errors:
        return banner_page(request, url, title, form, errors, banner_id, 400)
    models.update_banner(banner_id, form)
    return redirect("/admin/banners?msg=banner_saved")


@admin_required
def banner_delete(request, banner_id):
    if not models.delete_banner(banner_id):
        return not_found(request)
    return redirect("/admin/banners?msg=banner_deleted")


# ── Пользователи ──

@admin_required
def users(request):
    search = request.get("q").strip()[:200]
    rows = models.list_users_with_stats()
    if search:
        login, needle = normalize_login(search), search.casefold()
        rows = [row for row in rows if login in (row["login"], row["phone"]) or needle in row["name"].casefold()
                or needle in row["login"].casefold()]
    return admin_render(request, "admin/users.html", "users", {"rows": rows, "search": search})


def user_page(request, user, password_form, status=200):
    attempts = models.get_finished_attempts(user.id)
    mocks = [attempt for attempt in attempts if attempt.mode == ent.MOCK]
    in_progress = [mode for mode in (ent.MOCK, ent.PRACTICE) if models.get_in_progress_attempt(user.id, mode)]
    return admin_render(request, "admin/user.html", "users", {
        "person": user, "created": format_datetime(user.created_at), "attempts": [attempt_row(a) for a in attempts],
        "in_progress": len(in_progress), "best": max((a.score for a in mocks), default="—"),
        "average": round(sum(a.score for a in mocks) / len(mocks)) if mocks else "—",
        "max_score": settings.MOCK_MAX_SCORE, "strengths": ent.subject_strengths(user.id),
        "strengths_empty": t("Пока нет решённых заданий."),
        "password_form": password_form, "min_length": settings.PASSWORD_MIN_LENGTH,
    }, status)


@admin_required
def user_detail(request, user_id):
    user = models.get_user(user_id)
    if user is None:
        return not_found(request)
    return user_page(request, user, PasswordForm())


@admin_required
def user_password(request, user_id):
    user = models.get_user(user_id)
    if user is None:
        return not_found(request)
    form = PasswordForm(request)
    if not form.is_valid():
        return user_page(request, user, form, 400)
    models.set_password(user.id, form.cleaned_data["password"])
    return redirect(f"/admin/users/{user.id}?msg=user_password")


@admin_required
def user_attempt(request, user_id, attempt_id):
    user = models.get_user(user_id)
    attempt = models.get_attempt(attempt_id, user_id)
    if user is None or attempt is None or not attempt.is_finished:
        return not_found(request)
    context = result_context(attempt)
    context["person"] = user
    return admin_render(request, "admin/attempt.html", "users", context)
