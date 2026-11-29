import ast
import contextlib
import gzip
import http.cookiejar
import io
import json
import os
import random
import re
import socket
import sqlite3
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections import Counter
from contextlib import closing
from datetime import date, timedelta
from fractions import Fraction
from html import escape as html_escape, unescape
from pathlib import Path
from unittest import mock

import run
from apps import admin, auth, ent, generators, models, seed, topics, translations, views
from apps.forms import BannerForm, RegisterForm, image_type, normalize_login, normalize_phone, validate_question
from apps.forms import ValidationError
from apps.generators.common import num, plural, space_thousands
from apps.generators.facts import _century
from apps.http import Request, UploadedFile, resolve, reverse
from apps.telegram_bot import Bot, TelegramAPI, TelegramError, run_polling
from apps.template_engine import SafeString, Template, render_to_string
from apps.translations import t
from apps.urls import urlpatterns
from root import server, settings
from server import alerts, backup, launcher, notify


PASSWORD = "secret1"
CSRF_RE = re.compile(r'name="csrf_token" value="([^"]+)"')
PNG = b"\x89PNG\r\n\x1a\n" + bytes(range(256)) * 4
JPEG = b"\xff\xd8\xff\xe0" + b"\x00\xff" * 100
SVG = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
UNITS_DIR = settings.BASE_DIR / "server" / "systemd"
TG_ID = 777000111
DEMO_ADMIN = "admin@" + settings.DEMO_EMAIL_DOMAIN


# ── Помощники ──

def csrf(html):
    match = CSRF_RE.search(html)
    assert match is not None, "csrf-токен не найден"
    return match.group(1)


def create_user(name, login, password=PASSWORD, role=models.ROLE_USER, language="ru"):
    user_id = models.create_user(name, login, password, language)
    if role != models.ROLE_USER:
        models.set_role(login, role)
    return user_id


def add_question(subject, qtype, text, options, correct, explanation="x", topic="", language="ru",
                 context="", left=None):
    models.upsert_questions(subject, [{"type": qtype, "text": text, "options": options, "correct": correct,
                                       "explanation": explanation, "topic": topic, "language": language,
                                       "context": context, "left": left or []}])


def add_questions(subject, qtype, count):
    for number in range(count):
        options, left, correct, context = ["верно", "неверно 1", "неверно 2", "неверно 3"], [], ["A"], ""
        if qtype == settings.MATCHING:
            left, correct = ["строка 1", "строка 2"], ["A", "B"]
        elif qtype == settings.MULTIPLE:
            options, correct = ["да 1", "нет 1", "да 2", "нет 2", "да 3", "нет 3"], ["A", "C", "E"]
        elif qtype == settings.CONTEXT:
            context = "Небольшой текст для задания."
        add_question(subject, qtype, f"{subject} {qtype} №{number}", options, correct,
                     f"Объяснение к заданию №{number}.", context=context, left=left)


def fill_full_bank(subjects):
    for code in subjects:
        for qtype, need in settings.SUBJECTS[code].quota:
            add_questions(code, qtype, need)


def correct_form(attempt_id, subject):
    form = {}
    for answer in models.get_answers(attempt_id):
        if answer.subject != subject:
            continue
        if answer.qtype == settings.MATCHING:
            for index, letter in enumerate(answer.correct):
                form[f"q{answer.id}_{index}"] = [letter]
        else:
            form[f"q{answer.id}"] = list(answer.correct)
    return form


def answer_form(answer, right):
    letters = settings.OPTION_LETTERS[: len(answer.options)]
    if answer.qtype == settings.MATCHING:
        return {f"q{answer.id}_{index}": [letter if right else next(x for x in letters if x != letter)]
                for index, letter in enumerate(answer.correct)}
    if right:
        return {f"q{answer.id}": list(answer.correct)}
    return {f"q{answer.id}": [next(x for x in letters if x not in answer.correct)]}


def multipart(fields, files):
    boundary = uuid.uuid4().hex
    chunks = []
    for name, value in fields.items():
        for item in value if isinstance(value, list) else [value]:
            chunks.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{item}\r\n'.encode())
    for name, (filename, mime, data) in files.items():
        chunks.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; filename="{filename}"\r\n'
                      f"Content-Type: {mime}\r\n\r\n".encode() + data + b"\r\n")
    chunks.append(f"--{boundary}--\r\n".encode())
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


def call(path, query="", cookies=None):
    params = dict(item.split("=", 1) for item in query.split("&")) if query else {}
    request = Request("GET", path, query={key: [value] for key, value in params.items()}, cookies=cookies or {})
    with translations.use(views.request_language(request)):
        response = server.dispatch(request)
    return response, response.body.decode("utf-8", errors="replace")


def header(response, name):
    return next((value for key, value in response.headers if key == name), "")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class Browser:
    def __init__(self, base_url, follow_redirects=True):
        self.base_url = base_url
        self.cookies = http.cookiejar.CookieJar()
        handlers = [urllib.request.HTTPCookieProcessor(self.cookies)]
        if not follow_redirects:
            handlers.append(NoRedirect())
        self.opener = urllib.request.build_opener(*handlers)

    def request(self, path, data=None):
        body = urllib.parse.urlencode(data, doseq=True).encode() if data is not None else None
        try:
            with self.opener.open(self.base_url + path, data=body, timeout=10) as response:
                return (response.status, response.geturl().removeprefix(self.base_url),
                        response.read().decode("utf-8"), dict(response.headers))
        except urllib.error.HTTPError as error:
            with error:
                return error.code, path, error.read().decode("utf-8"), dict(error.headers)

    def get(self, path):
        return self.request(path)

    def post(self, path, data):
        if isinstance(data, dict) and "csrf_token" not in data and not self.cookie(settings.SESSION_COOKIE_NAME):
            if not self.cookie(settings.GUEST_CSRF_COOKIE_NAME):
                self.get(path)
            data = {**data, "csrf_token": self.cookie(settings.GUEST_CSRF_COOKIE_NAME)}
        return self.request(path, data)

    def post_multipart(self, path, fields, files):
        body, content_type = multipart(fields, files)
        request = urllib.request.Request(self.base_url + path, data=body, headers={"Content-Type": content_type})
        try:
            with self.opener.open(request, timeout=10) as response:
                return response.status, response.geturl().removeprefix(self.base_url), response.read().decode()
        except urllib.error.HTTPError as error:
            with error:
                return error.code, path, error.read().decode()

    def cookie(self, name):
        return next((item.value for item in self.cookies if item.name == name), "")


class DatabaseTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        models.use_database(Path(self.tmp.name) / "test.sqlite3")
        models.init_db()
        patcher = mock.patch.object(settings, "PBKDF2_ITERATIONS", 1_000)
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        models.use_database(settings.DATABASE_PATH)
        self.tmp.cleanup()


class ServerTestCase(DatabaseTestCase):
    seed_bank = False

    def setUp(self):
        super().setUp()
        if self.seed_bank:
            _, errors = seed.seed(with_generated=False)
            self.assertEqual(errors, [])
        self.server = server.create_server("127.0.0.1", 0)
        self.base_url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        super().tearDown()

    def browser(self, follow_redirects=True):
        return Browser(self.base_url, follow_redirects)

    def register(self, browser, login, name="Айгерим", language="ru"):
        status, path, html, _ = browser.post("/register", {
            "name": name, "login": login, "password": PASSWORD, "password2": PASSWORD, "language": language,
        })
        self.assertEqual((status, path), (200, "/dashboard?msg=registered"), html[-1500:])
        self.assertIn("notice-success", html)
        return html

    def student(self, login="student@mail.kz", name="Айгерим"):
        browser = self.browser()
        self.register(browser, login, name)
        return browser

    def login(self, login, password=PASSWORD):
        browser = self.browser()
        _, path, _, _ = browser.post("/login", {"login": login, "password": password})
        self.assertEqual(path, "/dashboard")
        return browser

    @staticmethod
    def user_id(browser):
        user, _ = models.get_session(auth.token_hash(browser.cookie(settings.SESSION_COOKIE_NAME)), time.time())
        return user.id


# ── Шаблонизатор и адреса ──

class TemplateEngineTests(unittest.TestCase):
    def render(self, source, **values):
        return Template(source).render(values)

    def test_variables_are_escaped(self):
        self.assertEqual(self.render("<b>{{ name }}</b>", name="<script>"), "<b>&lt;script&gt;</b>")
        self.assertEqual(self.render("{{ name|safe }}", name="<i>x</i>"), "<i>x</i>")
        self.assertEqual(self.render("{{ html }}", html=SafeString("<i>x</i>")), "<i>x</i>")
        self.assertEqual(self.render('<a title="{{ q }}">', q='"><img>'), '<a title="&quot;&gt;&lt;img&gt;">')
        self.assertEqual(self.render("{{ missing }}|{{ none }}", none=None), "|")

    def test_lookups_and_filters(self):
        row = sqlite3.connect(":memory:")
        row.row_factory = sqlite3.Row
        db_row = row.execute("SELECT 5 AS id, 'Баннер' AS title").fetchone()
        text = self.render("{{ user.name }} {{ items.1 }} {{ data.key }} {{ row.title }} {{ items|length }} "
                           "{{ empty|default:'—' }} {{ items|join:', ' }}",
                           user=models.User(1, "Ару", "a@b.kz"), items=["a", "b"], data={"key": "v"},
                           row=db_row, empty="")
        self.assertEqual(text, "Ару b v Баннер 2 — a, b")

    def test_if_and_for(self):
        source = ("{% for n in numbers %}{% if n > 2 and n != 5 %}big{% elif n == 1 %}one"
                  "{% else %}small{% endif %}{% if not forloop.last %},{% endif %}{% empty %}пусто{% endfor %}")
        self.assertEqual(self.render(source, numbers=[1, 2, 3, 5]), "one,small,big,small")
        self.assertEqual(self.render(source, numbers=[]), "пусто")
        self.assertEqual(self.render("{% for a, b in pairs %}{{ a }}={{ b }};{% endfor %}", pairs=[(1, 2), (3, 4)]),
                         "1=2;3=4;")
        self.assertEqual(self.render("{% if 'x' in word %}да{% endif %}{% if 'z' not in word %}нет{% endif %}",
                                     word="xy"), "данет")

    def test_csrf_and_url_tags(self):
        html = self.render("{% csrf_token %}{% url 'result' attempt.id %}", csrf_token='a"b',
                           attempt=models.Attempt(7, 1, "mock", [], 0, None, None, "finished", 0, 0, []))
        self.assertEqual(html, '<input type="hidden" name="csrf_token" value="a&quot;b">/result/7')

    def test_extends_blocks_and_include(self):
        with translations.use("ru"):
            html = render_to_string("404.html", {"user": None, "lang": "ru", "theme": "auto", "lang_links": [],
                                                  "theme_links": [], "color_scheme": "light dark"})
        self.assertIn("<title>Страница не найдена — ENT MASTER</title>", html)
        self.assertIn("Возможно, ссылка устарела", html)
        self.assertIn('href="/register"', html)

    def test_unknown_tag_is_an_error(self):
        from apps.template_engine import TemplateError
        with self.assertRaises(TemplateError):
            Template("{% while x %}")
        with self.assertRaises(TemplateError):
            Template("{% if x %}без конца")
        with self.assertRaises(TemplateError):
            Template("{{ x|nope }}")

    def test_reverse_and_resolve(self):
        self.assertEqual(reverse("result", 5), "/result/5")
        self.assertEqual(reverse("section", 3, "math"), "/attempt/3/math")
        self.assertEqual(resolve("GET", "/result/5"), (views.result, {"attempt_id": 5}))
        self.assertEqual(resolve("GET", "/logout"), (None, True))
        self.assertEqual(resolve("GET", "/nope"), (None, False))
        with self.assertRaises(KeyError):
            reverse("no_such_page")
        names = [route.name for route in urlpatterns]
        self.assertEqual(len(names), len(set(names)))


# ── Баллы и разбор ответов ──

def make_answer(qtype, correct, options=4, left=0):
    return models.Answer(7, 1, 1, "math", 1, qtype, "?", "", [f"вариант {i}" for i in range(options)],
                         [f"строка {i}" for i in range(left)], correct, None, 0)


class ScoreTests(unittest.TestCase):
    def test_single_and_context(self):
        for qtype in (settings.SINGLE, settings.CONTEXT):
            self.assertEqual(ent.score_answer(qtype, ["B"], ["B"]), 1)
            self.assertEqual(ent.score_answer(qtype, ["B"], ["A"]), 0)
            self.assertEqual(ent.score_answer(qtype, ["B"], None), 0)

    def test_multiple(self):
        correct = ["A", "C", "E"]
        for chosen, points in ((["A", "C", "E"], 2), (["A", "C"], 1), (["A", "C", "E", "F"], 1),
                               (["A", "B"], 0), (["A"], 0), (None, 0)):
            self.assertEqual(ent.score_answer(settings.MULTIPLE, correct, chosen), points, chosen)
        self.assertEqual(ent.score_answer(settings.MULTIPLE, ["A"], []), 0)

    def test_matching(self):
        for chosen, points in ((["B", "D"], 2), (["B", "A"], 1), (["B", ""], 1), (["A", "A"], 0)):
            self.assertEqual(ent.score_answer(settings.MATCHING, ["B", "D"], chosen), points)

    def test_full_mock_max_is_140(self):
        self.assertEqual(settings.MOCK_TOTAL_QUESTIONS, 120)
        self.assertEqual(settings.MOCK_MAX_SCORE, 140)
        self.assertEqual(settings.SUBJECTS["math"].max_score, 50)
        self.assertEqual(settings.SUBJECTS["kz_history"].max_score, 20)

    def test_parse_answers(self):
        single = make_answer(settings.SINGLE, ["A"])
        self.assertEqual(ent.parse_answer(single, {"q7": ["C"]}), ["C"])
        for form in ({"q7": [""]}, {"q7": ["Z"]}, {}):
            self.assertIsNone(ent.parse_answer(single, form))
        multiple = make_answer(settings.MULTIPLE, ["A"], options=6)
        self.assertEqual(ent.parse_answer(multiple, {"q7": ["E", "A", "A", "X", "<b>"]}), ["A", "E"])
        matching = make_answer(settings.MATCHING, ["B", "D"], left=2)
        self.assertEqual(ent.parse_answer(matching, {"q7_0": ["B"], "q7_1": ["D"]}), ["B", "D"])
        self.assertEqual(ent.parse_answer(matching, {"q7_0": ["B"], "q7_1": [""]}), ["B", ""])
        self.assertIsNone(ent.parse_answer(matching, {"q7_0": [""], "q7_1": ["Q"]}))

    def test_answer_state(self):
        answer = make_answer(settings.MULTIPLE, ["A", "C"], options=6)
        for points, state in ((2, "ok"), (1, "partial"), (0, "wrong")):
            answer.points = points
            self.assertEqual(ent.answer_state(answer), state)


class OptionOrderTests(unittest.TestCase):
    def test_single_correct_follows_its_text(self):
        options, correct = models.shown_order(["a", "b", "c", "d"], ["B"], settings.SINGLE, "[3, 1, 0, 2]")
        self.assertEqual((options, correct), (["d", "b", "a", "c"], ["B"]))
        options, correct = models.shown_order(["a", "b", "c", "d"], ["B"], settings.SINGLE, "[1, 0, 2, 3]")
        self.assertEqual((options[0], correct), ("b", ["A"]))

    def test_multiple_and_matching(self):
        options, correct = models.shown_order(["a", "b", "c", "d"], ["A", "C"], settings.MULTIPLE, "[2, 3, 0, 1]")
        self.assertEqual(sorted(options[ord(x) - 65] for x in correct), ["a", "c"])
        self.assertEqual(correct, sorted(correct))
        options, correct = models.shown_order(["a", "b", "c", "d"], ["B", "A"], settings.MATCHING, "[2, 3, 0, 1]")
        self.assertEqual([options[ord(x) - 65] for x in correct], ["b", "a"])

    def test_bad_order_is_ignored(self):
        for order in (None, "[0, 0, 1, 2]", "[0, 1]", "{}"):
            self.assertEqual(models.shown_order(["a", "b", "c", "d"], ["B"], settings.SINGLE, order),
                             (["a", "b", "c", "d"], ["B"]))


# ── Сборка теста ──

class BuildTests(DatabaseTestCase):
    def setUp(self):
        super().setUp()
        self.user_id = create_user("Ерлан", "erlan@mail.kz")

    def test_full_mock_has_120_questions_and_140_points(self):
        fill_full_bank(ent.mock_subjects(0))
        attempt = models.get_attempt(ent.build_mock(self.user_id, 0), self.user_id)
        answers = models.get_answers(attempt.id)
        self.assertEqual(len(answers), 120)
        self.assertEqual((attempt.max_score, attempt.shortage), (140, []))
        self.assertEqual(attempt.subjects, ["kz_history", "math_literacy", "reading_literacy", "math", "physics"])
        self.assertAlmostEqual(attempt.deadline - attempt.started_at, settings.MOCK_DURATION_MINUTES * 60)
        self.assertEqual([answer.subject for answer in answers[:20]], ["kz_history"] * 20)
        self.assertEqual(len({answer.question_id for answer in answers}), 120)

    def test_questions_and_options_are_shuffled(self):
        fill_full_bank(ent.mock_subjects(0))
        orders = []
        for _ in range(3):
            answers = models.get_answers(ent.build_mock(self.user_id, 0))
            orders.append([answer.question_id for answer in answers])
            for answer in answers:
                if answer.qtype == settings.SINGLE:
                    self.assertEqual(answer.options[settings.OPTION_LETTERS.index(answer.correct[0])], "верно")
                if answer.qtype == settings.MULTIPLE:
                    chosen = {answer.options[settings.OPTION_LETTERS.index(x)] for x in answer.correct}
                    self.assertEqual(chosen, {"да 1", "да 2", "да 3"})
            with models.connect() as connection:
                connection.execute("UPDATE attempts SET status = 'finished'")
        self.assertGreater(len({tuple(order) for order in orders}), 1)
        math_types = [answer.qtype for answer in answers if answer.subject == "math"]
        self.assertNotEqual(math_types, sorted(math_types, key=settings.QUESTION_TYPES.index))

    def test_mock_duration_is_proportional(self):
        for count, minutes in ((120, 240), (66, 132), (7, 14), (1, 2)):
            self.assertEqual(ent.mock_duration_minutes(count), minutes)
        with mock.patch.object(settings, "MOCK_DURATION_MINUTES", 100):
            self.assertEqual(ent.mock_duration_minutes(7), 6)

    def test_partial_bank_reports_shortage(self):
        add_questions("kz_history", settings.SINGLE, 5)
        add_questions("math", settings.MATCHING, 1)
        attempt = models.get_attempt(ent.build_mock(self.user_id, 0), self.user_id)
        self.assertEqual(len(models.get_answers(attempt.id)), 6)
        self.assertEqual(attempt.max_score, 5 * 1 + 1 * 2)
        self.assertAlmostEqual(attempt.deadline - attempt.started_at, 12 * 60)
        history = next(item for item in attempt.shortage if item["subject"] == "kz_history")
        self.assertEqual((history["have"], history["need"]), (5, 20))
        counts = models.question_counts()
        self.assertEqual(ent.available("kz_history", counts), 5)
        self.assertLess(ent.available("math", counts), settings.SUBJECTS["math"].question_count)

    def test_empty_bank_and_bad_pair(self):
        for build in (lambda: ent.build_mock(self.user_id, 0), lambda: ent.build_mock(self.user_id, 99),
                      lambda: ent.build_practice(self.user_id, "no_such_subject")):
            with self.assertRaises(ent.TestBuildError):
                build()

    def test_practice_has_ten_questions_of_one_subject(self):
        add_questions("physics", settings.SINGLE, 12)
        add_questions("physics", settings.MULTIPLE, 3)
        attempt = models.get_attempt(ent.build_practice(self.user_id, "physics"), self.user_id)
        answers = models.get_answers(attempt.id)
        self.assertEqual(len(answers), settings.PRACTICE_QUESTION_COUNT)
        self.assertTrue(all(answer.subject == "physics" for answer in answers))
        self.assertIsNone(attempt.deadline)
        self.assertEqual(attempt.max_score, sum(ent.max_points(answer.qtype) for answer in answers))

    def test_practice_check_answer_once(self):
        add_questions("physics", settings.MULTIPLE, 2)
        attempt = models.get_attempt(ent.build_practice(self.user_id, "physics"), self.user_id)
        answer = models.get_answers(attempt.id)[0]
        self.assertTrue(ent.check_practice_answer(attempt, answer, {f"q{answer.id}": answer.correct}))
        answer = models.get_answers(attempt.id)[0]
        self.assertTrue(answer.checked)
        self.assertEqual((answer.points, answer.chosen), (2, answer.correct))
        self.assertTrue(answer.explanation.startswith("Объяснение к заданию"))
        self.assertFalse(ent.check_practice_answer(attempt, answer, {}))
        self.assertEqual(models.get_answers(attempt.id)[0].points, 2)
        ent.finish_attempt(attempt)
        self.assertEqual(models.get_attempt(attempt.id, self.user_id).score, 2)
        strengths = ent.subject_strengths(self.user_id)
        self.assertEqual([(s.subject, s.percent, s.questions) for s in strengths], [("physics", 50, 2)])

    def test_unseen_questions_come_first(self):
        add_questions("physics", settings.SINGLE, 30)
        seen = set()
        for _ in range(3):
            ids = {answer.question_id for answer in models.get_answers(ent.build_practice(self.user_id, "physics"))}
            self.assertEqual(len(ids), settings.PRACTICE_QUESTION_COUNT)
            self.assertFalse(ids & seen, "вопрос повторился, хотя есть невиденные")
            seen |= ids
        self.assertEqual(len(seen), 30)

    def test_other_users_history_does_not_matter(self):
        add_questions("physics", settings.SINGLE, 10)
        second = create_user("Жанна", "zhanna@mail.kz")
        ent.build_practice(self.user_id, "physics")
        self.assertEqual(len(models.get_answers(ent.build_practice(second, "physics"))), 10)


class FinishTests(DatabaseTestCase):
    def setUp(self):
        super().setUp()
        self.user_id = create_user("Асель", "asel@mail.kz")
        add_questions("kz_history", settings.SINGLE, 3)
        add_questions("math", settings.MULTIPLE, 1)
        self.attempt_id = ent.build_mock(self.user_id, 0, now=1_000.0)

    def load(self):
        return models.get_attempt(self.attempt_id, self.user_id)

    def test_finish_scores_saved_answers(self):
        answers = models.get_answers(self.attempt_id)
        chosen = {}
        for answer in answers:
            if answer.qtype == settings.SINGLE:
                wrong = next(x for x in "ABCD" if x != answer.correct[0])
                chosen[answer.id] = answer.correct if len(chosen) < 2 else [wrong]
            else:
                chosen[answer.id] = answer.correct[:2]
        models.save_answers(self.attempt_id, chosen)
        ent.finish_attempt(self.load(), now=1_100.0)
        attempt = self.load()
        self.assertTrue(attempt.is_finished)
        self.assertEqual((attempt.score, attempt.finished_at), (2 + 1, 1_100.0))
        models.save_answers(self.attempt_id, {answer.id: None for answer in answers})
        self.assertTrue(all(answer.chosen for answer in models.get_answers(self.attempt_id)))

    def test_expired_attempt_finishes_at_deadline(self):
        attempt = self.load()
        self.assertFalse(ent.is_expired(attempt, now=attempt.deadline - 1))
        self.assertTrue(ent.is_expired(attempt, now=attempt.deadline + 1))
        self.assertEqual(ent.remaining_seconds(attempt, now=attempt.deadline - 90), 90)
        ent.finish_expired_attempts(self.user_id, now=attempt.deadline + 500)
        finished = self.load()
        self.assertTrue(finished.is_finished)
        self.assertEqual(finished.finished_at, attempt.deadline)


# ── База данных и миграции ──

class MigrationTests(DatabaseTestCase):
    def test_old_database_gets_new_columns_and_keeps_teacher_data(self):
        path = Path(self.tmp.name) / "old.sqlite3"
        with closing(sqlite3.connect(path)) as old:
            old.executescript(
                "CREATE TABLE questions (id INTEGER PRIMARY KEY AUTOINCREMENT, subject TEXT NOT NULL,"
                " qtype TEXT NOT NULL, text TEXT NOT NULL, context TEXT NOT NULL DEFAULT '',"
                " options_json TEXT NOT NULL, left_json TEXT NOT NULL DEFAULT '[]',"
                " correct_json TEXT NOT NULL, UNIQUE (subject, text));"
                "CREATE TABLE attempt_questions (id INTEGER PRIMARY KEY AUTOINCREMENT,"
                " attempt_id INTEGER NOT NULL, question_id INTEGER NOT NULL, subject TEXT NOT NULL,"
                " position INTEGER NOT NULL, answer_json TEXT, points INTEGER NOT NULL DEFAULT 0,"
                " UNIQUE (attempt_id, question_id));"
                "INSERT INTO questions (subject, qtype, text, options_json, correct_json)"
                " VALUES ('math', 'single', 'старый вопрос', '[\"1\", \"2\"]', '[\"A\"]');"
                "CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,"
                " login TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL, salt TEXT NOT NULL,"
                " created_at REAL NOT NULL, school_id INTEGER, school_status TEXT, email_verified INTEGER);"
                "CREATE TABLE schools (id INTEGER PRIMARY KEY, city TEXT, name TEXT, key TEXT, created_at REAL);"
                "INSERT INTO schools VALUES (1, 'Алматы', '12', 'алматы 12', 0);"
                "INSERT INTO users (name, login, password_hash, salt, created_at, school_id, school_status)"
                " VALUES ('Старый', 'old@mail.kz', 'h', 's', 0, 1, 'approved');"
            )
        models.use_database(path)
        models.init_db()
        models.init_db()
        with models.connect() as connection:
            for table, column in (("users", "role"), ("users", "phone"), ("users", "language"),
                                  ("questions", "status"), ("questions", "author_id"), ("questions", "topic"),
                                  ("questions", "explanation"), ("questions", "edited_by_admin"),
                                  ("attempt_questions", "option_order_json"), ("attempt_questions", "checked")):
                columns = {row["name"] for row in connection.execute(f"PRAGMA table_info({table})")}
                self.assertIn(column, columns)
            row = connection.execute("SELECT text, explanation, status FROM questions").fetchone()
            school = connection.execute("SELECT city FROM schools").fetchone()
        self.assertEqual(tuple(row), ("старый вопрос", "", "approved"))
        self.assertEqual(school["city"], "Алматы")
        self.assertEqual(models.find_user("old@mail.kz").role, "user")

    def test_column_added_by_other_process_is_not_an_error(self):
        real_connect = models.connect

        class Racing:
            def __init__(self, connection):
                self.connection = connection

            def execute(self, sql, *args):
                cursor = self.connection.execute(sql, *args)
                if sql.startswith("PRAGMA table_info(users)"):
                    return [row for row in cursor.fetchall() if row["name"] != "phone"]
                return cursor

            def __getattr__(self, name):
                return getattr(self.connection, name)

        @contextlib.contextmanager
        def racing_connect():
            with real_connect() as connection:
                yield Racing(connection)

        with mock.patch.object(models, "connect", racing_connect):
            models.init_db()

    def test_unique_telegram_id(self):
        first = create_user("Асан", "a@mail.kz")
        second = create_user("Берик", "b@mail.kz")
        models.bind_telegram(first, 1)
        with self.assertRaises(sqlite3.IntegrityError), models.connect() as connection:
            connection.execute("UPDATE users SET telegram_id = 1 WHERE id = ?", (second,))

    def test_teacher_questions_stay_out_of_the_bank(self):
        add_question("math", "single", "Вопрос из файла", ["1", "2"], ["A"], topic="05")
        with models.connect() as connection:
            connection.execute(
                "INSERT INTO questions (subject, qtype, text, options_json, correct_json, status, author_id) "
                "VALUES ('math', 'single', 'Вопрос учителя', '[\"1\", \"2\"]', '[\"A\"]', 'pending', 5)")
        self.assertEqual([q.text for q in models.list_questions("math")], ["Вопрос из файла"])
        self.assertEqual(models.retire_untagged_questions(), 0)
        add_question("math", "single", "Вопрос учителя", ["3", "4"], ["B"], topic="05")
        with models.connect() as connection:
            row = connection.execute("SELECT options_json FROM questions WHERE text = 'Вопрос учителя'").fetchone()
        self.assertEqual(row["options_json"], '["1", "2"]')


# ── Регистрация, вход, пароли ──

class PasswordTests(DatabaseTestCase):
    def test_hashes_are_salted(self):
        hash1, salt1 = models.hash_password("secret-pass")
        hash2, salt2 = models.hash_password("secret-pass")
        self.assertNotEqual((hash1, salt1), (hash2, salt2))
        self.assertNotIn("secret-pass", hash1)
        self.assertTrue(models.check_password("secret-pass", salt1, hash1))
        self.assertFalse(models.check_password("Secret-pass", salt1, hash1))

    def test_authenticate(self):
        user_id = create_user("Мария", "maria@mail.kz")
        self.assertEqual(auth.authenticate("maria@mail.kz", PASSWORD).id, user_id)
        self.assertIsNone(auth.authenticate("maria@mail.kz", "wrong-password"))
        self.assertIsNone(auth.authenticate("nobody@mail.kz", PASSWORD))

    def test_set_password_ends_sessions(self):
        user_id = create_user("Мария", "maria@mail.kz")
        token = auth.login(Request("GET", "/"), user_id).split(";")[0].split("=", 1)[1]
        models.set_password(user_id, "new-secret")
        request = Request("GET", "/", cookies={settings.SESSION_COOKIE_NAME: token})
        auth.attach_user(request)
        self.assertIsNone(request.user)
        self.assertIsNotNone(auth.authenticate("maria@mail.kz", "new-secret"))


class PhoneTests(unittest.TestCase):
    def test_normalize_phone(self):
        for raw in ("8 705 967 84 20", "+7 (705) 967-84-20", "87059678420", "77059678420", "7059678420",
                    " +77059678420 ", "8(705)967-84-20"):
            self.assertEqual(normalize_phone(raw), "+77059678420", raw)
        for raw in ("", "705967842", "870596784201", "+8 705 967 84 20", "97059678420", "+7 705 abc 84 20",
                    "7+7059678420", "+"):
            with self.assertRaises(ValidationError, msg=raw) as context:
                normalize_phone(raw)
            self.assertIn("10 цифр", str(context.exception))

    def test_normalize_login(self):
        self.assertEqual(normalize_login(" Aru@Mail.KZ "), "aru@mail.kz")
        self.assertEqual(normalize_login("8 (705) 967-84-20"), "+77059678420")
        self.assertEqual(normalize_login("8 705 96"), "870596")
        self.assertEqual(normalize_login("tg12345"), "tg12345")


class RegisterFormTests(DatabaseTestCase):
    def form(self, **changes):
        data = {"name": "Али", "login": "ali@mail.kz", "password": PASSWORD, "password2": PASSWORD,
                "language": "ru", **changes}
        form = RegisterForm(**data)
        form.is_valid()
        return form

    def test_phone_or_email(self):
        form = self.form(login="8 701 123 45 67")
        self.assertEqual(form.errors, [])
        user = models.get_user(form.save())
        self.assertEqual((user.login, user.name, user.language), ("+77011234567", "Али", "ru"))
        form = self.form(login=" Aru@Mail.KZ ", name="  Айгерим   Касымова ", language="kk")
        user = models.get_user(form.save())
        self.assertEqual((user.login, user.name, user.language), ("aru@mail.kz", "Айгерим Касымова", "kk"))

    def test_errors(self):
        cases = (({"name": "А"}, "не короче 2"), ({"name": "Я" * 61}, "слишком длинное"),
                 ({"login": ""}, "Введите телефон или почту"), ({"login": "ali@mail"}, "Почта указана неверно"),
                 ({"login": "8701"}, "10 цифр"), ({"password": "12345", "password2": "12345"}, "не короче 6"),
                 ({"password2": "другой"}, "не совпадают"))
        for changes, text in cases:
            self.assertIn(text, " ".join(self.form(**changes).errors), changes)

    def test_duplicates(self):
        self.form(login="87011234567").save()
        create_user("Старый", "old@mail.kz")
        with models.connect() as connection:
            connection.execute("UPDATE users SET phone = '+77050000000' WHERE login = 'old@mail.kz'")
        for login in ("+7 701 123 45 67", "OLD@mail.kz", "8 705 000 00 00"):
            self.assertIn("уже зарегистрированы", " ".join(self.form(login=login).errors), login)

    def test_login_with_any_phone_format(self):
        user_id = self.form(login="8 705 967 84 20").save()
        for raw in ("+7 (705) 967-84-20", "87059678420", "77059678420", "7059678420"):
            self.assertEqual(auth.authenticate(normalize_login(raw), PASSWORD).id, user_id, raw)


class SessionTests(DatabaseTestCase):
    def setUp(self):
        super().setUp()
        self.user_id = create_user("Мария", "maria@mail.kz")

    def test_session_cookie_flags_and_lifecycle(self):
        cookie = auth.login(Request("GET", "/"), self.user_id)
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Lax", cookie)
        self.assertNotIn("Secure", cookie)
        token = cookie.split(";", 1)[0].split("=", 1)[1]
        request = Request("GET", "/", cookies={settings.SESSION_COOKIE_NAME: token})
        auth.attach_user(request)
        self.assertEqual(request.user.id, self.user_id)
        request.form = {"csrf_token": [request.csrf_token]}
        self.assertTrue(auth.check_csrf(request))
        request.form = {"csrf_token": ["forged"]}
        self.assertFalse(auth.check_csrf(request))
        auth.logout(request)
        fresh = Request("GET", "/", cookies={settings.SESSION_COOKIE_NAME: token})
        auth.attach_user(fresh)
        self.assertIsNone(fresh.user)
        self.assertTrue(fresh.new_guest_csrf)

    def test_secure_cookies(self):
        with mock.patch.object(settings, "COOKIE_SECURE", True):
            self.assertIn("Secure", auth.login(Request("GET", "/"), self.user_id))

    def test_unknown_token_gives_anonymous_user(self):
        request = Request("GET", "/", cookies={settings.SESSION_COOKIE_NAME: "made-up-token"})
        auth.attach_user(request)
        self.assertIsNone(request.user)


class AccountPagesTests(ServerTestCase):
    def test_register_logs_in_at_once(self):
        browser = self.browser()
        html = self.register(browser, "8 705 967 84 20", name="Данияр")
        self.assertIn("Привет, Данияр!", html)
        self.assertEqual(models.find_user("+77059678420").name, "Данияр")
        _, path, _, _ = browser.get("/register")
        self.assertEqual(path, "/dashboard")

    def test_registration_errors_are_shown(self):
        browser = self.browser()
        status, _, html, _ = browser.post("/register", {
            "name": "<b>Али</b>", "login": "8701", "password": "123", "password2": "456",
        })
        self.assertEqual(status, 400)
        self.assertIn("должно быть 10 цифр", html)
        self.assertIn('value="&lt;b&gt;Али&lt;/b&gt;"', html)
        self.assertIn('value="8701"', html)
        status, _, html, _ = browser.post("/register", {"name": "Али", "login": "a@b.kz", "password": "123",
                                                        "password2": "456"})
        self.assertIn("не короче 6", html)
        status, _, html, _ = browser.post("/login", {"login": "x@y.kz", "password": "wrong-pass"})
        self.assertEqual(status, 400)
        self.assertIn("Неверный телефон/почта или пароль", html)

    def test_no_forgot_password_and_no_google(self):
        _, _, html, _ = self.browser().get("/login")
        self.assertNotIn('href="/forgot"', html)
        self.assertIn("Напишите администратору", html)
        self.assertNotIn("Google", self.browser().get("/register")[2])
        for path in ("/forgot", "/reset", "/verify", "/auth/google", "/teacher", "/notifications"):
            self.assertEqual(self.browser().get(path)[0], 404, path)

    def test_profile_password_change(self):
        browser = self.student("pass@mail.kz")
        _, _, html, _ = browser.get("/profile")
        status, _, html, _ = browser.post("/profile", {"csrf_token": csrf(html), "password": "abc",
                                                        "password2": "abc"})
        self.assertEqual(status, 400)
        self.assertIn("не короче 6", html)
        _, path, html, _ = browser.post("/profile", {"csrf_token": csrf(html), "password": "new-secret",
                                                      "password2": "new-secret"})
        self.assertEqual(path, "/profile?msg=password_saved")
        self.assertIn("Пароль изменён", html)
        self.assertIn("Выйти", html)
        self.assertIsNone(auth.authenticate("pass@mail.kz", PASSWORD))
        self.assertIsNotNone(auth.authenticate("pass@mail.kz", "new-secret"))

    def test_old_teacher_account_works_as_student(self):
        create_user("Учитель", "teacher@mail.kz")
        with models.connect() as connection:
            connection.execute("UPDATE users SET role = 'teacher' WHERE login = 'teacher@mail.kz'")
        browser = self.login("teacher@mail.kz")
        status, _, html, _ = browser.get("/dashboard")
        self.assertEqual(status, 200)
        self.assertIn("Привет, Учитель!", html)
        self.assertEqual(browser.get("/admin")[0], 403)


# ── Страницы ученика ──

class PagesTests(ServerTestCase):
    seed_bank = True

    def test_public_pages_static_and_404(self):
        browser = self.browser()
        status, _, html, headers = browser.get("/")
        self.assertEqual(status, 200)
        for text in ("Попробовать бесплатно", "Как устроен ЕНТ", "Что такое профильная пара?",
                     "Математика</span><b>+</b>"):
            self.assertIn(text, html)
        self.assertNotIn("Учителям", html)
        self.assertNotIn(' style="', html)
        self.assertNotIn("<script", html.lower())
        self.assertIn("default-src 'none'", headers["Content-Security-Policy"])
        self.assertEqual(browser.get("/register")[0], 200)
        self.assertEqual(browser.get("/login")[0], 200)
        status, _, css, headers = browser.get("/static/style.css")
        self.assertEqual(status, 200)
        self.assertIn("text/css", headers["Content-Type"])
        for path in ("/static/../root/settings.py", "/static/%2e%2e/root/settings.py", "/attempt/abc/math"):
            self.assertEqual(browser.get(path)[0], 404, path)
        status, _, html, _ = browser.get("/no-such-page")
        self.assertEqual(status, 404)
        self.assertIn("Страница не найдена", html)
        self.assertEqual(browser.get("/logout")[0], 405)

    def test_private_pages_redirect_to_login(self):
        browser = self.browser(follow_redirects=False)
        for path in ("/dashboard", "/mock", "/practice", "/history", "/profile", "/result/1", "/attempt/1/math"):
            status, _, _, headers = browser.get(path)
            self.assertEqual(status, 303, path)
            self.assertTrue(headers["Location"].startswith("/login?"), path)
            self.assertIn(urllib.parse.quote(path, safe=""), headers["Location"])

    def test_full_user_journey(self):
        browser = self.student("8 701 123 45 67", name="Данияр")
        user_id = self.user_id(browser)
        status, _, html, _ = browser.get("/mock")
        self.assertEqual(status, 200)
        for text in ("Математика + Физика", "тест будет собран из имеющихся", "<b>66</b> заданий", "2 ч 12 мин",
                     "Как считается время"):
            self.assertIn(text, html)

        status, path, html, _ = browser.post("/mock/start", {"pair": "0", "csrf_token": csrf(html)})
        match = re.fullmatch(r"/attempt/(\d+)/kz_history", path)
        self.assertIsNotNone(match, path)
        attempt_id = int(match.group(1))
        self.assertIn("Осталось времени", html)
        self.assertIn("Банк вопросов неполный", html)
        self.assertNotIn("Почему так", html)
        self.assertNotIn("ro-correct", html)
        self.assertNotIn("ad-banner", html)
        attempt = models.get_attempt(attempt_id, user_id)
        self.assertAlmostEqual(attempt.deadline - attempt.started_at, 132 * 60)

        form = correct_form(attempt_id, "kz_history")
        form.update({"csrf_token": [csrf(html)], "section": ["kz_history"], "goto": ["math"]})
        status, path, html, _ = browser.post(f"/attempt/{attempt_id}/kz_history", form)
        self.assertEqual((status, path), (200, f"/attempt/{attempt_id}/math"))
        self.assertIn("16/16", html)

        form = correct_form(attempt_id, "math")
        form.update({"csrf_token": [csrf(html)], "section": ["math"], "finish": ["1"]})
        status, path, html, _ = browser.post(f"/attempt/{attempt_id}/math", form)
        self.assertEqual((status, path), (200, f"/attempt/{attempt_id}/finish"))
        self.assertIn("Завершить тест?", html)
        self.assertIn("Без ответа осталось заданий", html)
        section_html = browser.get(f"/attempt/{attempt_id}/math")[2]
        self.assertIn("checked", section_html)
        self.assertIn("selected", section_html)

        status, path, html, _ = browser.post(f"/attempt/{attempt_id}/finish", {"csrf_token": csrf(html)})
        self.assertEqual((status, path), (200, f"/result/{attempt_id}"))
        for text in ("Итоговый балл", "Разбор ответов", "✓ ваш ответ — верно", "Почему так",
                     "Вы не ответили на это задание", 'id="only-mistakes"', "Официальный максимум ЕНТ — 140 баллов"):
            self.assertIn(text, html)
        score_re = r"<span>{}</span><span class=\"subject-score\"><strong>{}</strong> из {}"
        self.assertRegex(html, score_re.format("История Казахстана", 16, 16))
        self.assertRegex(html, score_re.format("Математика", 19, 19))
        self.assertEqual(browser.get(f"/attempt/{attempt_id}/math")[1], f"/result/{attempt_id}")

        _, _, html, _ = browser.get("/history")
        self.assertIn("Математика + Физика", html)
        self.assertIn("<strong>35</strong> /", html)
        _, _, html, _ = browser.get("/dashboard")
        for text in ("Лучший балл", "35 <span>из 140</span>", "пробных: 1 · тренировок: 0",
                     "До максимума осталось 105 баллов", "Последние попытки"):
            self.assertIn(text, html)
        strong = html.split("Сильные предметы", 1)[1].split("Что подтянуть", 1)[0]
        self.assertIn("История Казахстана", strong)
        self.assertIn("<b>100%</b>", strong)

        _, path, html, _ = browser.post("/logout", {"csrf_token": csrf(html)})
        self.assertEqual(path, "/?msg=logged_out")
        self.assertIn("Вы вышли из аккаунта", html)
        self.assertTrue(browser.get("/dashboard")[1].startswith("/login"))

    def test_practice_one_question_at_a_time(self):
        browser = self.student("practice@mail.kz")
        user_id = self.user_id(browser)
        _, _, html, _ = browser.get("/practice")
        self.assertIn("Химия", html)
        _, path, html, _ = browser.post("/practice/start", {"subject": "chemistry", "csrf_token": csrf(html)})
        attempt_id = int(re.fullmatch(r"/practice/(\d+)", path).group(1))
        self.assertEqual(html.count('class="card question"'), 1)
        self.assertIn("Вопрос <b>1</b> из 10", html)
        self.assertIn("Проверить ответ", html)
        self.assertNotIn("Почему так", html)
        answers = models.get_answers(attempt_id)
        self.assertEqual(len(answers), settings.PRACTICE_QUESTION_COUNT)

        form = answer_form(answers[0], right=True)
        form.update({"csrf_token": [csrf(html)], "question": [str(answers[0].id)]})
        _, path, html, _ = browser.post(f"/practice/{attempt_id}", form)
        self.assertEqual(path, f"/practice/{attempt_id}/review/1")
        for text in ("Верно!", "Почему так", html_escape(answers[0].explanation), "Следующий вопрос"):
            self.assertIn(text, html)
        bad = answer_form(answers[0], right=False)
        bad.update({"csrf_token": [csrf(html)], "question": [str(answers[0].id)]})
        browser.post(f"/practice/{attempt_id}", bad)
        self.assertEqual(models.get_answers(attempt_id)[0].points, ent.max_points(answers[0].qtype))

        _, _, html, _ = browser.get(f"/practice/{attempt_id}")
        self.assertIn("Вопрос <b>2</b> из 10", html)
        self.assertIn("step-ok", html)
        form = answer_form(answers[1], right=False)
        form.update({"csrf_token": [csrf(html)], "question": [str(answers[1].id)]})
        _, path, html, _ = browser.post(f"/practice/{attempt_id}", form)
        self.assertEqual(path, f"/practice/{attempt_id}/review/2")
        self.assertIn("Неверно", html)
        self.assertRegex(html, r"ro-wrong|mr-wrong")

        for number in range(3, settings.PRACTICE_QUESTION_COUNT + 1):
            _, _, html, _ = browser.get(f"/practice/{attempt_id}")
            self.assertIn(f"Вопрос <b>{number}</b>", html)
            _, path, html, _ = browser.post(f"/practice/{attempt_id}", {
                "csrf_token": csrf(html), "question": str(answers[number - 1].id), "skip": "1"})
            self.assertEqual(path, f"/practice/{attempt_id}/review/{number}")
            self.assertIn("Без ответа", html)
        self.assertIn("Посмотреть итог", html)
        self.assertNotIn("Следующий вопрос", html)
        self.assertTrue(browser.get(f"/attempt/{attempt_id}/chemistry")[1].startswith(f"/practice/{attempt_id}"))

        _, path, html, _ = browser.post(f"/attempt/{attempt_id}/finish", {"csrf_token": csrf(html)})
        self.assertEqual(path, f"/result/{attempt_id}")
        self.assertEqual(models.get_attempt(attempt_id, user_id).score, ent.max_points(answers[0].qtype))
        for text in ("Итоговый балл", "Почему так", "Ещё 10 вопросов"):
            self.assertIn(text, html)
        self.assertEqual(browser.get(f"/practice/{attempt_id}")[1], f"/result/{attempt_id}")

    def test_expired_test_finishes_on_next_request(self):
        browser = self.student("late@mail.kz")
        _, _, html, _ = browser.get("/mock")
        _, path, html, _ = browser.post("/mock/start", {"pair": "3", "csrf_token": csrf(html)})
        attempt_id = int(path.split("/")[2])
        with models.connect() as connection:
            connection.execute("UPDATE attempts SET deadline = 1 WHERE id = ?", (attempt_id,))
        _, path, html, _ = browser.post(f"/attempt/{attempt_id}/kz_history", {
            "csrf_token": csrf(html), "section": "kz_history", "goto": "math_literacy"})
        self.assertEqual(path, f"/result/{attempt_id}?msg=time_up")
        self.assertIn("Время вышло", html)

    def test_security_checks(self):
        alice = self.student("alice@mail.kz", name="<script>alert(1)</script>")
        html = alice.get("/dashboard")[2]
        self.assertNotIn("<script>alert(1)</script>", html)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html)
        status, _, html, _ = alice.post("/mock/start", {"pair": "0"})
        self.assertEqual(status, 403)
        self.assertIn("Форма устарела", html)
        _, path, _, _ = alice.post("/mock/start", {"pair": "0", "csrf_token": csrf(alice.get("/mock")[2])})
        attempt_id = int(path.split("/")[2])
        bob = self.student("bob@mail.kz", name="Bob")
        self.assertEqual(bob.get(f"/attempt/{attempt_id}/kz_history")[0], 404)
        self.assertEqual(bob.get(f"/result/{attempt_id}")[0], 404)
        html = alice.get("/mock")[2]
        self.assertIn("Незавершённый пробный ЕНТ", html)
        _, path, _, _ = alice.post("/mock/start", {"pair": "5", "csrf_token": csrf(html)})
        self.assertEqual(path, f"/attempt/{attempt_id}/kz_history?msg=resume")
        evil = self.browser(follow_redirects=False)
        status, _, _, headers = evil.post("/login", {"login": "bob@mail.kz", "password": PASSWORD,
                                                     "next": "//evil.example"})
        self.assertEqual((status, headers["Location"]), (303, "/dashboard"))


class AuditTests(ServerTestCase):
    seed_bank = True

    def test_guest_forms_require_csrf(self):
        browser = self.browser()
        for path in ("/login", "/register", "/tg/login"):
            status, _, html, _ = browser.request(path, {"login": "a@b.kz", "name": "Али", "password": "x"})
            self.assertEqual(status, 403, path)
            self.assertIn("Форма устарела", html)
        self.assertIsNone(models.find_user("a@b.kz"))
        _, _, html, headers = self.browser().get("/login")
        cookie = headers["Set-Cookie"]
        self.assertIn("ent_csrf=", cookie)
        self.assertIn("HttpOnly", cookie)
        self.assertEqual(csrf(html), re.search(r"ent_csrf=([\w-]+)", cookie).group(1))

    def test_login_is_locked_after_many_failures(self):
        self.student()
        browser = self.browser()
        for _ in range(settings.LOGIN_MAX_FAILURES):
            self.assertEqual(browser.post("/login", {"login": "student@mail.kz", "password": "wrong-pass"})[0], 400)
        status, _, html, _ = browser.post("/login", {"login": " Student@Mail.kz ", "password": PASSWORD})
        self.assertEqual(status, 429)
        self.assertIn("Слишком много неудачных попыток входа", html)
        with models.connect() as connection:
            connection.execute("UPDATE login_failures SET failed_at = failed_at - ?", (settings.LOGIN_LOCK_SECONDS + 1,))
        self.assertEqual(browser.post("/login", {"login": "student@mail.kz", "password": PASSWORD})[:2],
                         (200, "/dashboard"))
        self.assertEqual(models.login_failures_since("student@mail.kz", 0), [])

    def test_every_post_route_checks_csrf(self):
        browser = self.student("admin@mail.kz")
        models.set_role("admin@mail.kz", models.ROLE_ADMIN)
        for route in urlpatterns:
            if "POST" not in route.methods:
                continue
            path = re.sub(r"<int:\w+>", "1", re.sub(r"<(?!int:)\w+>", "math", route.pattern))
            self.assertEqual(browser.request(path, {"x": "1"})[0], 403, path)

    def test_access_rules_for_every_route(self):
        public = {"/", "/register", "/login", "/tg/login", "/lang/<code>", "/theme/<code>", "/ad/<int:banner_id>",
                  "/ad/<int:banner_id>/image"}
        guest = self.browser(follow_redirects=False)
        student = self.student()
        for route in urlpatterns:
            if "GET" not in route.methods or route.pattern in public:
                continue
            path = re.sub(r"<int:\w+>", "1", re.sub(r"<(?!int:)\w+>", "math", route.pattern))
            status, _, _, headers = guest.get(path)
            self.assertEqual(status, 303, path)
            self.assertTrue(headers["Location"].startswith("/login?next="), path)
            if route.pattern.startswith("/admin"):
                self.assertEqual(student.get(path)[0], 403, path)

    def test_hostile_and_long_input(self):
        status, _, _, _ = self.browser().post("/register", {"name": "Я" * 5000, "login": "long@mail.kz",
                                                            "password": PASSWORD, "password2": PASSWORD})
        self.assertEqual(status, 400)
        self.assertIsNone(models.find_user("long@mail.kz"))
        student = self.student()
        for path in ("/result/99999999999999999999", "/practice/-1", "/attempt/1/%00",
                     "/admin/users/18446744073709551616"):
            self.assertIn(student.get(path)[0], (403, 404), path)
        status, _, html, _ = student.post("/profile/language", {"csrf_token": csrf(student.get("/profile")[2]),
                                                                "language": '"><img src=x>'})
        self.assertEqual(status, 400)
        self.assertNotIn("<img src=x>", html)

    def test_answers_after_deadline_are_ignored(self):
        browser = self.student()
        _, path, html, _ = browser.post("/mock/start", {"pair": "0", "csrf_token": csrf(browser.get("/mock")[2])})
        attempt_id = int(path.split("/")[2])
        with models.connect() as connection:
            connection.execute("UPDATE attempts SET deadline = ? WHERE id = ?", (time.time() - 1, attempt_id))
        form = correct_form(attempt_id, "kz_history")
        form.update({"csrf_token": [csrf(html)], "section": ["kz_history"], "finish": ["1"]})
        self.assertEqual(browser.post(f"/attempt/{attempt_id}/kz_history", form)[1],
                         f"/result/{attempt_id}?msg=time_up")
        self.assertTrue(all(answer.chosen is None for answer in models.get_answers(attempt_id)))
        self.assertEqual(models.get_attempt(attempt_id, self.user_id(browser)).score, 0)

    def test_repeated_submissions(self):
        browser = self.student()
        token = csrf(browser.get("/practice")[2])
        _, path, _, _ = browser.post("/practice/start", {"subject": "kz_history", "csrf_token": token})
        attempt_id = int(path.split("/")[2])
        answer = models.get_answers(attempt_id)[0]
        right = {"question": str(answer.id), "csrf_token": token, **answer_form(answer, True)}
        browser.post(f"/practice/{attempt_id}", right)
        browser.post(f"/practice/{attempt_id}", {**right, **answer_form(answer, False)})
        self.assertEqual(models.get_answers(attempt_id)[0].chosen, list(answer.correct))
        for _ in range(2):
            self.assertTrue(browser.post(f"/attempt/{attempt_id}/finish", {"csrf_token": token})[1]
                            .startswith(f"/result/{attempt_id}"))
        user_id = self.user_id(browser)
        self.assertEqual(len(models.get_finished_attempts(user_id)), 1)
        self.assertEqual(models.get_attempt(attempt_id, user_id).score, 1)

    def test_double_click_starts_one_practice(self):
        browser = self.student()
        token = csrf(browser.get("/practice")[2])
        paths = [browser.post("/practice/start", {"subject": "math", "csrf_token": token})[1] for _ in range(2)]
        self.assertEqual(paths[0], paths[1])
        self.assertNotEqual(browser.post("/practice/start", {"subject": "physics", "csrf_token": token})[1],
                            paths[0])

    def test_other_users_data_is_hidden(self):
        alice = self.student("alice@mail.kz")
        _, path, _, _ = alice.post("/practice/start", {"subject": "kz_history",
                                                       "csrf_token": csrf(alice.get("/practice")[2])})
        attempt_id = int(path.split("/")[2])
        bob = self.student("bob@mail.kz")
        for url in (f"/practice/{attempt_id}", f"/practice/{attempt_id}/review/1", f"/attempt/{attempt_id}/finish",
                    f"/result/{attempt_id}"):
            self.assertEqual(bob.get(url)[0], 404, url)
        status, _, _, _ = bob.post(f"/practice/{attempt_id}", {"csrf_token": csrf(bob.get("/profile")[2]),
                                                               "question": "1"})
        self.assertEqual(status, 404)
        self.assertEqual(bob.get("/admin")[0], 403)


class EmptyBankTests(ServerTestCase):
    def test_empty_bank_pages(self):
        browser = self.student()
        for path in ("/dashboard", "/mock", "/practice", "/history", "/profile"):
            self.assertEqual(browser.get(path)[0], 200, path)
        token = csrf(browser.get("/mock")[2])
        self.assertEqual(browser.post("/mock/start", {"pair": "0", "csrf_token": token})[1], "/mock?msg=no_questions")
        self.assertEqual(browser.post("/practice/start", {"subject": "math", "csrf_token": token})[1],
                         "/practice?msg=no_questions")


# ── Админка ──

class MakeAdminCommandTests(DatabaseTestCase):
    def command(self, *args):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            try:
                code = run.main(list(args))
            except SystemExit as error:
                code = error.code
        return code, output.getvalue()

    def test_grant_and_revoke(self):
        create_user("Админ", "+77011234567")
        code, text = self.command("admin", "8 701 123 45 67")
        self.assertEqual(code, 0, text)
        self.assertEqual(models.find_user("+77011234567").role, "admin")
        self.assertEqual(self.command("admin", "+77011234567", "--revoke")[0], 0)
        self.assertEqual(models.find_user("+77011234567").role, "user")

    def test_unknown_login_and_usage(self):
        code, text = self.command("admin", "nobody@mail.kz")
        self.assertEqual(code, 1)
        self.assertIn("не найден", text)
        code, text = self.command("admin")
        self.assertEqual(code, 2)
        self.assertIn("укажите логин", text)


class AdminPagesTests(ServerTestCase):
    def setUp(self):
        super().setUp()
        self.admin = self.student("admin@mail.kz", name="Админ")
        models.set_role("admin@mail.kz", models.ROLE_ADMIN)
        self.pupil = self.student("student@mail.kz", name="Ученик")

    def post_question(self, url, fields, browser=None):
        browser = browser or self.admin
        return browser.post(url, {"csrf_token": csrf(browser.get(url)[2]), **fields})

    def test_access_only_for_admin(self):
        guest = self.browser(follow_redirects=False)
        for path in ("/admin", "/admin/questions", "/admin/questions/new", "/admin/users", "/admin/topics",
                     "/admin/banners"):
            status, _, _, headers = guest.get(path)
            self.assertEqual(status, 303, path)
            self.assertTrue(headers["Location"].startswith("/login?"), path)
            status, _, html, _ = self.pupil.get(path)
            self.assertEqual(status, 403, path)
            self.assertIn("только администраторам", html)
            self.assertEqual(self.admin.get(path)[0], 200, path)
        self.assertNotIn('href="/admin"', self.pupil.get("/dashboard")[2])
        self.assertIn('href="/admin"', self.admin.get("/dashboard")[2])
        status, _, _, _ = self.pupil.post("/admin/questions/new", {
            "csrf_token": csrf(self.pupil.get("/dashboard")[2]), "type": "single", "subject": "math",
            "topic": "05", "text": "x", "opt_A": "1", "opt_B": "2", "correct": "A", "explanation": "y"})
        self.assertEqual(status, 403)
        self.assertEqual(models.list_questions(), [])

    def test_create_all_types_and_use_in_tests(self):
        cases = {
            settings.SINGLE: {"opt_A": "4", "opt_B": "5", "opt_C": "6", "correct": "B"},
            settings.CONTEXT: {"context": "Цена 100 тг, скидка 10%.", "opt_A": "90 тг", "opt_B": "110 тг",
                               "correct": "A"},
            settings.MULTIPLE: {"opt_A": "2", "opt_B": "4", "opt_C": "5", "opt_D": "7", "correct": ["A", "C", "D"]},
            settings.MATCHING: {"left_0": "x²", "left_1": "sin x", "match_0": "B", "match_1": "A",
                                "opt_A": "cos x", "opt_B": "2x", "opt_C": "−sin x"},
        }
        for qtype, fields in cases.items():
            html = self.admin.get(f"/admin/questions/new?type={qtype}")[2]
            if qtype == settings.CONTEXT:
                self.assertIn('name="context"', html)
            if qtype == settings.MATCHING:
                self.assertIn('name="left_0"', html)
                self.assertNotIn('name="correct"', html)
            if qtype == settings.MULTIPLE:
                self.assertIn('type="checkbox" name="correct"', html)
            status, path, html, _ = self.post_question("/admin/questions/new", {
                "type": qtype, "subject": "law", "topic": "01", "text": f"Вопрос типа {qtype}",
                "explanation": f"Объяснение для {qtype}.", **fields})
            self.assertEqual((status, path), (200, "/admin/questions?subject=law&msg=q_created"), html[-2000:])
            self.assertIn("Вопрос добавлен", html)
            self.assertIn(f"Вопрос типа {qtype}", html)
        saved = {question.qtype: question for question in models.list_questions("law")}
        self.assertEqual((saved[settings.SINGLE].correct, saved[settings.SINGLE].options), (["B"], ["4", "5", "6"]))
        self.assertEqual(saved[settings.CONTEXT].context, "Цена 100 тг, скидка 10%.")
        self.assertEqual(saved[settings.MULTIPLE].correct, ["A", "C", "D"])
        self.assertEqual((saved[settings.MATCHING].left, saved[settings.MATCHING].correct), (["x²", "sin x"], ["B", "A"]))
        attempt_id = ent.build_practice(self.user_id(self.pupil), "law")
        self.assertEqual({answer.text for answer in models.get_answers(attempt_id)},
                         {f"Вопрос типа {qtype}" for qtype in cases})

    def test_form_errors_keep_values(self):
        status, _, html, _ = self.post_question("/admin/questions/new", {
            "type": "single", "subject": "math", "topic": "05", "text": "Сколько будет 2 + 2?", "opt_A": "3",
            "opt_C": "4", "explanation": ""})
        self.assertEqual(status, 400)
        for text in ("заполняйте подряд", "Отметьте правильный ответ", "Сколько будет 2 + 2?", 'value="4"'):
            self.assertIn(text, html)
        status, _, html, _ = self.post_question("/admin/questions/new", {
            "type": "matching", "subject": "math", "topic": "05", "text": "Сопоставьте", "left_0": "a",
            "left_1": "b", "match_0": "A", "opt_A": "1", "opt_B": "2", "explanation": "Потому что."})
        self.assertIn("выберите правильную букву", html)
        status, _, html, _ = self.post_question("/admin/questions/new", {
            "type": "single", "subject": "math", "topic": "05", "text": "Без объяснения", "opt_A": "1",
            "opt_B": "2", "correct": "A", "explanation": "  "})
        self.assertIn("Нет объяснения", html)
        status, _, html, _ = self.post_question("/admin/questions/new", {
            "type": "single", "subject": "nope", "text": "x", "opt_A": "1", "opt_B": "2", "correct": "Z",
            "explanation": "y"})
        self.assertIn("Выберите предмет", html)
        fields = {"type": "single", "subject": "math", "text": "Новый вопрос", "opt_A": "1", "opt_B": "2",
                  "correct": "A", "explanation": "Потому что."}
        for topic in ("", "77"):
            status, _, html, _ = self.post_question("/admin/questions/new", {**fields, "topic": topic})
            self.assertEqual(status, 400)
            self.assertIn("Выберите тему спецификации НЦТ", html)
        self.assertEqual(models.list_questions(), [])
        self.assertIn('<optgroup label="📐 Математика">', html)
        self.assertIn('📐 Математика</option>', html)

    def test_edit_search_and_duplicates(self):
        add_questions("math", settings.SINGLE, 2)
        add_questions("physics", settings.SINGLE, 1)
        first = next(q for q in models.list_questions("math") if q.text.endswith("№0"))
        html = self.admin.get(f"/admin/questions/{first.id}/edit")[2]
        self.assertIn(first.text, html)
        self.assertRegex(html, r'value="A" checked')
        html = self.admin.get(f"/admin/questions/{first.id}/edit?type=multiple")[2]
        self.assertIn('type="checkbox" name="correct" value="A" checked', html)
        _, path, _, _ = self.post_question(f"/admin/questions/{first.id}/edit", {
            "type": "multiple", "subject": "math", "topic": "05", "text": "Обновлённый вопрос про корни",
            "opt_A": "верно", "opt_B": "тоже верно", "opt_C": "нет", "correct": ["A", "B"],
            "explanation": "Новое объяснение."})
        self.assertEqual(path, "/admin/questions?subject=math&msg=q_updated")
        updated = models.get_question(first.id)
        self.assertEqual((updated.qtype, updated.correct, updated.explanation),
                         ("multiple", ["A", "B"], "Новое объяснение."))
        other = next(q for q in models.list_questions("math") if q.id != first.id)
        status, _, html, _ = self.post_question(f"/admin/questions/{other.id}/edit", {
            "type": "single", "subject": "math", "topic": "05", "text": "Обновлённый вопрос про корни",
            "opt_A": "1", "opt_B": "2", "correct": "A", "explanation": "x"})
        self.assertEqual(status, 400)
        self.assertIn("уже есть вопрос с таким текстом", html)
        self.assertIn("Найдено: 1", self.admin.get("/admin/questions?" + urllib.parse.urlencode({"q": "КОРНИ"}))[2])
        html = self.admin.get("/admin/questions?subject=physics")[2]
        self.assertIn("Найдено: 1", html)
        self.assertIn("physics single №0", html)
        self.assertIn("Ничего не найдено", self.admin.get("/admin/questions?subject=physics&q=x1")[2])
        self.post_question("/admin/questions/new", {
            "type": "single", "subject": "math", "topic": "05", "text": "<script>alert(1)</script>", "opt_A": "1",
            "opt_B": "2", "correct": "A", "explanation": "x"})
        html = self.admin.get("/admin/questions")[2]
        self.assertNotIn("<script>alert(1)</script>", html)
        self.assertIn("&lt;script&gt;", html)

    def test_seed_keeps_admin_edits(self):
        original = {"type": "single", "text": "Сколько будет 2 + 2?", "options": ["4", "5"], "correct": ["A"],
                    "explanation": "Из файла."}
        other = {**original, "text": "Сколько будет 3 + 3?", "options": ["6", "7"]}
        models.upsert_questions("math", [original, other])
        edited = next(q for q in models.list_questions("math") if q.text == original["text"])
        self.post_question(f"/admin/questions/{edited.id}/edit", {
            "type": "single", "subject": "math", "topic": "05", "text": original["text"], "opt_A": "4",
            "opt_B": "22", "correct": "A", "explanation": "Правка админа."})
        self.post_question("/admin/questions/new", {
            "type": "single", "subject": "math", "topic": "05", "text": "Новый вопрос админа", "opt_A": "1",
            "opt_B": "2", "correct": "B", "explanation": "Своё."})
        models.upsert_questions("math", [{**original, "explanation": "Новая версия файла."},
                                         {**other, "explanation": "Новая версия файла."},
                                         {**original, "text": "Новый вопрос админа", "explanation": "Из файла."}])
        by_text = {q.text: q for q in models.list_questions("math")}
        self.assertEqual((by_text[original["text"]].explanation, by_text[original["text"]].options),
                         ("Правка админа.", ["4", "22"]))
        self.assertEqual(by_text["Новый вопрос админа"].explanation, "Своё.")
        self.assertEqual(by_text[other["text"]].explanation, "Новая версия файла.")

    def test_delete_unused_and_used(self):
        add_questions("chemistry", settings.SINGLE, 2)
        unused, used = models.list_questions("chemistry")
        pupil_id = self.user_id(self.pupil)
        attempt_id = models.create_attempt(pupil_id, "practice", ["chemistry"], 0.0, None, 1, [],
                                           [(used.id, "chemistry", [0, 1, 2, 3])])
        ent.finish_attempt(models.get_attempt(attempt_id, pupil_id))
        html = self.admin.get(f"/admin/questions/{unused.id}/delete")[2]
        self.assertIn("будет удалён полностью", html)
        self.assertIn("msg=q_deleted", self.admin.post(f"/admin/questions/{unused.id}/delete",
                                                       {"csrf_token": csrf(html)})[1])
        html = self.admin.get(f"/admin/questions/{used.id}/delete")[2]
        self.assertIn("разбор старых попыток сохранится", html)
        self.assertIn("msg=q_archived", self.admin.post(f"/admin/questions/{used.id}/delete",
                                                        {"csrf_token": csrf(html)})[1])
        self.assertEqual(models.list_questions("chemistry"), [])
        with self.assertRaises(ent.TestBuildError):
            ent.build_practice(pupil_id, "chemistry")
        self.assertEqual(len(models.get_answers(attempt_id)), 1)
        status, _, html, _ = self.admin.get(f"/admin/users/{pupil_id}/attempts/{attempt_id}")
        self.assertEqual(status, 200)
        self.assertIn(used.text, html)
        self.assertIn("msg=q_missing", self.admin.get(f"/admin/questions/{used.id}/edit")[1])

    def test_dashboard_users_and_password_reset(self):
        add_questions("kz_history", settings.SINGLE, 20)
        add_questions("math", settings.SINGLE, 3)
        pupil_id = self.user_id(self.pupil)
        attempt_id = ent.build_practice(pupil_id, "math")
        models.save_answers(attempt_id, {answer.id: answer.correct for answer in models.get_answers(attempt_id)})
        ent.finish_attempt(models.get_attempt(attempt_id, pupil_id))
        html = self.admin.get("/admin")[2]
        for text in ("Ученики", "администраторов: 1", "Тренировок", "средний результат: 100%", "❓", "👥"):
            self.assertIn(text, html)
        self.assertIn("норма ЕНТ", html.split("История Казахстана", 1)[1].split("</tr>", 1)[0])
        math_row = html.split("Математика</a>", 1)[1].split("</tr>", 1)[0]
        self.assertIn("меньше нормы", math_row)
        self.assertIn("не хватает 37", math_row)

        self.student("8 705 967 84 20", name="Телефон")
        html = self.admin.get("/admin/users")[2]
        self.assertIn("Пользователи: 3", html)
        self.assertIn(">админ<", html)
        html = self.admin.get("/admin/users?" + urllib.parse.urlencode({"q": "STUDENT"}))[2]
        self.assertIn("Пользователи: 1", html)
        html = self.admin.get("/admin/users?" + urllib.parse.urlencode({"q": "+7 (705) 967-84-20"}))[2]
        self.assertIn("Пользователи: 1", html)
        self.assertIn("+77059678420", html)
        status, _, html, _ = self.admin.get(f"/admin/users/{pupil_id}")
        self.assertEqual(status, 200)
        self.assertIn(f"/admin/users/{pupil_id}/attempts/{attempt_id}", html)
        html = self.admin.get(f"/admin/users/{pupil_id}/attempts/{attempt_id}")[2]
        self.assertIn("Итоговый балл", html)
        self.assertIn("К пользователю Ученик", html)
        self.assertEqual(self.admin.get(f"/admin/users/1/attempts/{attempt_id}")[0], 404)
        self.assertEqual(self.admin.get("/admin/users/999")[0], 404)

        html = self.admin.get(f"/admin/users/{pupil_id}")[2]
        status, _, html, _ = self.admin.post(f"/admin/users/{pupil_id}/password",
                                             {"csrf_token": csrf(html), "password": "abc", "password2": "abc"})
        self.assertEqual(status, 400)
        self.assertIn("не короче 6", html)
        _, path, html, _ = self.admin.post(f"/admin/users/{pupil_id}/password", {
            "csrf_token": csrf(html), "password": "fresh-pass", "password2": "fresh-pass"})
        self.assertEqual(path, f"/admin/users/{pupil_id}?msg=user_password")
        self.assertIn("Новый пароль сохранён", html)
        self.assertTrue(self.pupil.get("/dashboard")[1].startswith("/login"))
        self.login("student@mail.kz", "fresh-pass")

    def test_topics_report(self):
        add_question("math", "single", "Прогрессия", ["1", "2"], ["A"], topic="12")
        html = self.admin.get("/admin/topics")[2]
        self.assertIn("Темы ЕНТ и покрытие банка", html)
        self.assertIn("1 из 18", html)
        html = self.admin.get("/admin/topics?subject=math")[2]
        self.assertIn("Арифметическая и геометрическая прогрессии", html)
        self.assertIn("<td>1 · 100%</td>", html)
        self.assertIn('class="topic-empty"', html)
        self.assertIn("Казахский: вопросов", html)
        self.assertIn('class="section-row"', html)


# ── Реклама ──

def banner_request(**changes):
    today = date.today()
    values = {"title": "Курсы английского", "link_url": "https://example.kz", "placements": ["landing"],
              "starts_on": today.isoformat(), "ends_on": (today + timedelta(days=7)).isoformat(), "active": "1",
              **changes}
    image = values.pop("image", PNG)
    form = {key: value if isinstance(value, list) else [value] for key, value in values.items()}
    files = {"image": UploadedFile("a.png", "image/png", image)} if image else {}
    return BannerForm.from_request(Request("POST", "/", form=form, files=files))


class BannerLogicTests(DatabaseTestCase):
    def test_image_types(self):
        self.assertEqual(image_type(PNG), "image/png")
        self.assertEqual(image_type(JPEG), "image/jpeg")
        self.assertEqual(image_type(b"GIF89a..."), "image/gif")
        self.assertEqual(image_type(b"RIFF\x00\x00\x00\x00WEBPVP8 "), "image/webp")
        self.assertIsNone(image_type(SVG))

    def test_form_errors(self):
        cases = (({"title": " "}, "название"), ({"link_url": "javascript:alert(1)"}, "https://"),
                 ({"link_url": "ftp://x"}, "https://"), ({"placements": ["exam"]}, "место показа"),
                 ({"ends_on": "2000-01-01"}, "раньше даты начала"), ({"starts_on": "вчера"}, "даты"),
                 ({"image": SVG}, "PNG, JPEG"), ({"image": b""}, "Загрузите картинку"),
                 ({"image": PNG + b"0" * settings.BANNER_MAX_BYTES}, "больше 1 МБ"))
        for changes, text in cases:
            self.assertIn(text, " ".join(banner_request(**changes).validate(image_required=True)), changes)
        form = banner_request(placements=["dashboard", "landing", "exam"])
        self.assertEqual(form.validate(True), [])
        self.assertEqual((form.placements, form.image_type), ("landing,dashboard", "image/png"))
        self.assertEqual(banner_request(image=b"").validate(image_required=False), [])

    def test_only_active_banners_in_their_dates_and_places(self):
        today, day = date.today(), timedelta(days=1)
        rows = [("сейчас", "landing,result", today - day, today + day, True),
                ("будущий", "landing", today + day, today + 5 * day, True),
                ("прошедший", "landing", today - 5 * day, today - day, True),
                ("выключен", "landing", today - day, today + day, False),
                ("последний день", "dashboard", today - day, today, True)]
        ids = {title: models.create_banner(BannerForm(title, "https://e.kz", places, start.isoformat(),
                                                      end.isoformat(), active, PNG, "image/png"))
               for title, places, start, end, active in rows}
        iso = today.isoformat()
        self.assertEqual([r["title"] for r in models.active_banners("landing", iso)], ["сейчас"])
        self.assertEqual([r["title"] for r in models.active_banners("dashboard", iso)], ["последний день"])
        self.assertEqual(models.active_banners("history", iso), [])
        self.assertEqual({admin.banner_status(models.get_banner(i)) for i in ids.values()},
                         {"показывается", "запланирован", "закончился", "выключен"})
        self.assertEqual(views.banner("result", None)["id"], ids["сейчас"])
        self.assertEqual(models.get_banner(ids["сейчас"])["impressions"], 1)
        self.assertIsNone(views.banner("history", None))
        self.assertIsNone(views.banner("result", models.User(1, "А", "a", models.ROLE_ADMIN)))


class BannerPagesTests(ServerTestCase):
    def setUp(self):
        super().setUp()
        create_user("Админ", "admin@mail.kz", role=models.ROLE_ADMIN)
        self.student_id = create_user("Ученик", "student@mail.kz")

    def fields(self, html, **changes):
        today = date.today()
        return {"csrf_token": csrf(html), "title": "Курсы английского", "link_url": "https://example.kz/ent",
                "placements": ["landing", "dashboard"], "starts_on": today.isoformat(),
                "ends_on": (today + timedelta(days=10)).isoformat(), "active": "1", **changes}

    def test_admin_creates_banner_and_it_is_shown_and_counted(self):
        admin_browser = self.login("admin@mail.kz")
        html = admin_browser.get("/admin/banners/new")[2]
        self.assertIn('enctype="multipart/form-data"', html)
        fields = self.fields(html)
        png = {"image": ("a.png", "image/png", PNG)}
        self.assertEqual(admin_browser.post_multipart("/admin/banners/new", {**fields, "csrf_token": "x"}, png)[0], 403)
        status, _, page = admin_browser.post_multipart("/admin/banners/new", fields,
                                                       {"image": ("a.svg", "image/svg+xml", SVG)})
        self.assertEqual(status, 400)
        self.assertIn("PNG, JPEG, GIF или WebP", page)
        self.assertIn('value="Курсы английского"', page)
        _, path, page = admin_browser.post_multipart("/admin/banners/new", fields, png)
        self.assertEqual(path, "/admin/banners?msg=banner_saved")
        self.assertIn("показывается", page)
        banner_id = models.list_banners()[0]["id"]
        html = self.browser().get("/")[2]
        self.assertIn(f'src="/ad/{banner_id}/image"', html)
        self.assertIn("Реклама", html)
        with urllib.request.urlopen(f"{self.base_url}/ad/{banner_id}/image", timeout=10) as response:
            self.assertEqual(response.headers["Content-Type"], "image/png")
            self.assertIn("max-age", response.headers["Cache-Control"])
            self.assertEqual(response.read(), PNG)
        status, _, _, headers = self.browser(follow_redirects=False).get(f"/ad/{banner_id}")
        self.assertEqual((status, headers["Location"]), (303, "https://example.kz/ent"))
        row = models.get_banner(banner_id)
        self.assertEqual((row["impressions"], row["clicks"]), (1, 1))
        self.assertEqual(self.browser().get("/ad/999")[0], 404)
        student = self.login("student@mail.kz")
        self.assertIn(f"/ad/{banner_id}/image", student.get("/dashboard")[2])
        self.assertNotIn("ad-banner", student.get("/history")[2])

        html = admin_browser.get(f"/admin/banners/{banner_id}/edit")[2]
        self.assertIn("Загрузите новый файл, только если", html)
        fields = self.fields(html, title="Новое название")
        fields.pop("active")
        _, _, page = admin_browser.post_multipart(f"/admin/banners/{banner_id}/edit", fields, {})
        self.assertIn("выключен", page)
        self.assertEqual(models.get_banner_image(banner_id), (PNG, "image/png"))
        self.assertNotIn("ad-banner", self.browser().get("/")[2])
        html = admin_browser.get(f"/admin/banners/{banner_id}/edit")[2]
        self.assertEqual(admin_browser.post(f"/admin/banners/{banner_id}/delete", {"csrf_token": csrf(html)})[1],
                         "/admin/banners?msg=banner_deleted")
        self.assertEqual(models.list_banners(), [])

    def test_no_ads_during_test(self):
        today = date.today().isoformat()
        models.create_banner(BannerForm("Баннер", "https://e.kz", ",".join(settings.BANNER_PLACEMENTS), today, today,
                                        True, PNG, "image/png"))
        add_questions("kz_history", settings.SINGLE, 3)
        student = self.login("student@mail.kz")
        attempt_id = ent.build_mock(self.student_id, 0)
        status, _, html, _ = student.get(f"/attempt/{attempt_id}/kz_history")
        self.assertEqual(status, 200)
        self.assertNotIn("ad-banner", html)


# ── Казахский язык ──

PLACEHOLDER = re.compile(r"\{\{\s*[^}]+?\s*\}\}|\{\w*\}")
KAZAKH_LETTERS = re.compile("[ӘәҒғҚқҢңӨөҰұҮүҺһІі]")
RUSSIAN_WORDS = {
    "и", "в", "во", "на", "для", "или", "что", "это", "вы", "ваш", "ваши", "вам", "по", "из", "от", "до", "как",
    "все", "всё", "нет", "есть", "если", "при", "без", "чтобы", "уже", "только", "ещё", "после", "можно", "нужно",
    "вопрос", "вопросы", "задание", "заданий", "баллов", "тест", "пока", "войти", "выйти", "ученик", "пробный",
    "тренировка", "история",
}
UI_MODULES = ("root/settings.py", "root/server.py", "apps/views.py", "apps/admin.py", "apps/forms.py",
              "apps/ent.py", "apps/telegram_bot.py", "apps/auth.py")
IGNORED_KEYS = {"Ученик", "РУС", "ҚАЗ", "Русский", "Қазақ тілі", "Тіл / Язык"}
CYRILLIC_RU = re.compile("[А-Яа-яЁё]")
SKIP_TAGS = re.compile(r"<(script|style)[^>]*>.*?</\1>", re.S)
TEXT_NODE = re.compile(r">([^<>]+)<")
ATTRIBUTE_TEXT = re.compile(r'\b(?:placeholder|title|aria-label|alt)="([^"]*)"')
QUESTION_CONTENT = re.compile(
    r'<(p|span|div|td|li|strong|label)[^>]*class="(?:q-text|option-text|context|q-context)[^"]*"[^>]*>.*?</\1>',
    re.S)


def is_log_call(node):
    if not isinstance(node, ast.Call):
        return False
    function = node.func
    if isinstance(function, ast.Name):
        return function.id == "print"
    return isinstance(function, ast.Attribute) and isinstance(function.value, ast.Name) \
        and function.value.id in ("logger", "logging")


def python_keys(path):
    tree = ast.parse((settings.BASE_DIR / path).read_text(encoding="utf-8"))
    parents = {id(child): node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    keys = set()
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Constant) and isinstance(node.value, str) and CYRILLIC_RU.search(node.value)):
            continue
        chain, current = [], parents.get(id(node))
        if isinstance(current, ast.JoinedStr):
            continue
        while current is not None and len(chain) < 5:
            chain.append(current)
            current = parents.get(id(current))
        if not any(is_log_call(item) for item in chain):
            keys.add(translations.clean_key(node.value))
    return keys


def interface_keys():
    keys = {"Без темы"}
    for path in settings.TEMPLATES_DIR.rglob("*.html"):
        keys.update(translations.markup_keys(path.read_text(encoding="utf-8")))
    for subject, items in topics.TOPICS.items():
        if subject not in ("kazakh_language", "kazakh_literature"):
            for item in items:
                keys.update((translations.clean_key(item.section_ru), translations.clean_key(item.name_ru)))
    for path in UI_MODULES:
        keys |= python_keys(path)
    return {key for key in keys if key and key not in IGNORED_KEYS and CYRILLIC_RU.search(key)}


def russian_strings(html):
    html = QUESTION_CONTENT.sub("", SKIP_TAGS.sub("", html))
    found = []
    for raw in [*TEXT_NODE.findall(html), *ATTRIBUTE_TEXT.findall(html)]:
        text = " ".join(unescape(raw).split())
        if not CYRILLIC_RU.search(text) or text in translations.LANGUAGE_NAMES.values():
            continue
        translated = translations.KK_DICT.get(text)
        words = set(re.findall(r"[а-яё]+", text.lower()))
        if (translated is not None and translated != text) or (not KAZAKH_LETTERS.search(text) and words & RUSSIAN_WORDS):
            found.append(text)
    return found


class DictionaryTests(unittest.TestCase):
    def test_every_ui_string_has_kazakh_translation(self):
        self.assertEqual(sorted(key for key in interface_keys() if key not in translations.KK_DICT), [])

    def test_no_unused_translations(self):
        self.assertEqual(sorted(set(translations.KK_DICT) - interface_keys()), [])

    def test_placeholders_are_kept(self):
        for source, translated in translations.KK_DICT.items():
            self.assertEqual(sorted(PLACEHOLDER.findall(source)), sorted(PLACEHOLDER.findall(translated)), source)

    def test_t_markup_and_lazy_names(self):
        with translations.use("kk"):
            self.assertEqual(t("Пробный ЕНТ"), "Сынақ ҰБТ")
            self.assertEqual(settings.SUBJECTS["kz_history"].name, "Қазақстан тарихы")
            self.assertEqual(settings.QUESTION_TYPE_NAMES[settings.SINGLE], "Бір жауап")
            template = Template(translations.translate_markup("<b>Войти</b> {{ name }}", "kk"))
            self.assertEqual(template.render({"name": "Войти"}), "<b>Кіру</b> Войти")
            self.assertIn("Тіркелу", render_to_string("register.html", {
                "form": RegisterForm(), "languages": [], "min_length": 6, "lang": "kk", "theme": "auto",
                "lang_links": [], "theme_links": []}))
        self.assertEqual(settings.SUBJECTS["kz_history"].name, "История Казахстана")

    def test_split_ignores_comparisons_inside_tags(self):
        source = '<span class="b-{% if a >= b %}ok{% endif %}">{{ a }} из {{ b }}</span>{% if x < y %}<p>Текст</p>{% endif %}'
        self.assertEqual(translations.markup_keys(source), ["{{ a }} из {{ b }}", "Текст"])


class KazakhPagesTests(ServerTestCase):
    def setUp(self):
        super().setUp()
        for number in range(12):
            add_question("math", settings.SINGLE, f"{number + 2} + 2 = ?",
                         [str(number + 4), str(number + 5), str(number + 6), str(number + 7)], ["A"],
                         f"{number + 2} + 2 = {number + 4}.", topic="01", language="kk")
        self.student_id = create_user("Айгерім Нұрланқызы", "student@mail.kz", language="kk")
        self.admin_id = create_user("Бас әкімші", "admin@mail.kz", role=models.ROLE_ADMIN, language="kk")
        self.attempt_id = ent.build_practice(self.student_id, "math")
        ent.finish_attempt(models.get_attempt(self.attempt_id, self.student_id))

    def assert_kazakh(self, browser, path):
        status, final, html, _ = browser.get(path)
        self.assertLess(status, 500, path)
        self.assertIn('<html lang="kk">', html, path)
        self.assertEqual(russian_strings(html), [], f"{path} → {final}")
        return html

    def test_guest_pages(self):
        guest = self.browser()
        self.assertEqual(guest.get("/lang/kk?next=/register")[1], "/register")
        for page in ("/", "/login", "/register", "/no-such-page"):
            self.assert_kazakh(guest, page)
        status, _, html, _ = guest.post("/register", {"name": "А", "login": "x", "password": "1", "password2": "2"})
        self.assertEqual(russian_strings(html), [])
        html = guest.get("/lang/ru?next=/")[2]
        self.assertIn('<html lang="ru">', html)
        self.assertIn("Регистрация", html)

    def test_student_pages(self):
        student = self.login("student@mail.kz")
        for page in ("/dashboard", "/profile", "/mock", "/history", f"/result/{self.attempt_id}"):
            self.assert_kazakh(student, page)
        html = self.assert_kazakh(student, "/practice")
        _, path, html, _ = student.post("/practice/start", {"subject": "math", "csrf_token": csrf(html)})
        self.assert_kazakh(student, path)
        _, path, _, _ = student.post("/mock/start", {"pair": "0", "csrf_token": csrf(html)})
        self.assert_kazakh(student, path)
        self.assert_kazakh(student, path.rsplit("/", 1)[0] + "/finish")

    def test_admin_pages(self):
        browser = self.login("admin@mail.kz")
        for page in ("/admin", "/admin/topics", "/admin/topics?subject=math", "/admin/banners",
                     "/admin/banners/new", "/admin/users", f"/admin/users/{self.student_id}", "/admin/questions",
                     "/admin/questions/new", "/admin/questions/new?type=matching",
                     f"/admin/users/{self.student_id}/attempts/{self.attempt_id}"):
            self.assert_kazakh(browser, page)

    def test_language_saved_in_profile_and_registration(self):
        student = self.login("student@mail.kz")
        student.post("/profile/language", {"csrf_token": csrf(student.get("/profile")[2]), "language": "ru"})
        self.assertEqual(models.get_language(self.student_id), "ru")
        self.assertIn('<html lang="ru">', student.get("/dashboard")[2])
        self.register(self.browser(), "dana@mail.kz", name="Дана", language="kk")
        self.assertEqual(models.find_user("dana@mail.kz").language, "kk")


class KazakhQuestionFilesTests(unittest.TestCase):
    NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
    FORMULA = re.compile(r"[A-Za-z][A-Za-z0-9²³⁴⁵⁶⁷⁸⁹⁰¹ⁿ₀₁₂₃₄₅₆₇₈₉′()^]*")
    KK_DIR = settings.QUESTIONS_DIR / "kk"

    def numbers(self, *parts):
        return Counter(n.replace(",", ".") for part in parts for n in self.NUMBER.findall(part))

    def formulas(self, *parts):
        found = Counter()
        for part in parts:
            for token in self.FORMULA.findall(part):
                while token.endswith(")") and token.count("(") < token.count(")"):
                    token = token[:-1]
                found[token] += 1
        return found

    def test_files_translated(self):
        names = {p.name for p in self.KK_DIR.glob("*.json")}
        for subject in settings.SUBJECTS:
            own = subject in settings.SUBJECT_OWN_LANGUAGE or subject in settings.SHARED_LANGUAGE_SUBJECTS
            self.assertEqual(f"{subject}.json" in names, not own, subject)

    def test_same_answers_numbers_and_formulas(self):
        for path in sorted(self.KK_DIR.glob("*.json")):
            ru_data = json.loads((settings.QUESTIONS_DIR / path.name).read_text(encoding="utf-8"))
            kk_data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(ru_data["subject"], kk_data["subject"])
            self.assertEqual(len(ru_data["questions"]), len(kk_data["questions"]), path.name)
            for ru, kk in zip(ru_data["questions"], kk_data["questions"]):
                with self.subTest(f"{path.name}: {ru['text'][:50]}"):
                    self.assertEqual(validate_question(kk, kk_data["subject"]), [])
                    for key in ("type", "topic", "correct"):
                        self.assertEqual(ru.get(key), kk.get(key), key)
                    self.assertEqual(len(ru["options"]), len(kk["options"]))
                    self.assertEqual(len(ru.get("left", [])), len(kk.get("left", [])))
                    self.assertTrue(translations.CYRILLIC.search(kk["text"]))
                    self.assertNotEqual(ru["text"], kk["text"])
                    for ru_option, kk_option in zip(ru["options"], kk["options"]):
                        if not translations.CYRILLIC.search(ru_option):
                            self.assertEqual(ru_option, kk_option)
                    ru_parts = [ru["text"], ru.get("context", ""), *ru["options"], *ru.get("left", [])]
                    kk_parts = [kk["text"], kk.get("context", ""), *kk["options"], *kk.get("left", [])]
                    self.assertEqual(self.numbers(*ru_parts), self.numbers(*kk_parts))
                    self.assertEqual(self.formulas(*ru_parts), self.formulas(*kk_parts))
                    self.assertEqual(set(self.numbers(ru["explanation"])), set(self.numbers(kk["explanation"])))


class LanguageSelectionTests(DatabaseTestCase):
    def setUp(self):
        super().setUp()
        for language in ("ru", "kk"):
            for number in range(12):
                add_question("math", settings.SINGLE, f"{language} вопрос {number}", ["1", "2", "3", "4"], ["A"],
                             "Объяснение.", "01", language)
        for number in range(12):
            add_question("foreign_language", settings.SINGLE, f"Question {number}", ["a", "b", "c", "d"], ["A"],
                         "Because.", "01", "en")

    def test_practice_uses_student_language(self):
        for language in ("ru", "kk"):
            user_id = create_user("Ученик", f"{language}@mail.kz", language=language)
            texts = {answer.text for answer in models.get_answers(ent.build_practice(user_id, "math"))}
            self.assertTrue(texts)
            self.assertTrue(all(text.startswith(language) for text in texts), texts)
            self.assertTrue(models.get_answers(ent.build_practice(user_id, "foreign_language")))

    def test_counts_by_language(self):
        self.assertEqual(models.question_counts("kk")[("math", settings.SINGLE)], 12)
        self.assertEqual(models.question_counts("ru")[("math", settings.SINGLE)], 12)
        self.assertEqual(models.question_counts()[("math", settings.SINGLE)], 24)
        self.assertEqual(models.question_counts("kk")[("foreign_language", settings.SINGLE)], 12)
        self.assertEqual(models.language_counts(), {"ru": 12, "kk": 12, "en": 12})

    def test_language_pairs(self):
        kazakh = settings.PROFILE_PAIRS.index(("kazakh_language", "kazakh_literature"))
        russian = settings.PROFILE_PAIRS.index(("russian_language", "russian_literature"))
        self.assertIn(kazakh, settings.pairs_for("kk"))
        self.assertNotIn(russian, settings.pairs_for("kk"))
        self.assertIn(russian, settings.pairs_for("ru"))
        self.assertNotIn(kazakh, settings.pairs_for("ru"))
        self.assertEqual(len(settings.pairs_for("kk")), len(settings.PROFILE_PAIRS) - 1)
        with self.assertRaises(ent.TestBuildError):
            ent.build_mock(create_user("Ученик", "ru@mail.kz"), kazakh)

    def test_existing_kazakh_subjects_marked_kk_on_migration(self):
        add_question("kazakh_language", settings.SINGLE, "Сөз табы?", ["a", "b", "c", "d"], ["A"], "Түсіндірме.",
                     "01", "ru")
        models.init_db()
        self.assertEqual([q.language for q in models.list_questions("kazakh_language")], ["kk"])


# ── Стикеры ──

class StickerTests(ServerTestCase):
    seed_bank = True

    def test_every_subject_has_emoji(self):
        expected = {"kz_history": "🏛️", "math_literacy": "🧮", "reading_literacy": "📖", "math": "📐",
                    "physics": "⚛️", "informatics": "💻", "geography": "🌍", "biology": "🧬", "chemistry": "🧪",
                    "world_history": "🗺️", "law": "⚖️", "kazakh_language": "🔤", "kazakh_literature": "📜",
                    "russian_language": "✍️", "russian_literature": "📚", "foreign_language": "🌐"}
        self.assertEqual({code: subject.emoji for code, subject in settings.SUBJECTS.items()}, expected)

    def test_practice_and_mock_show_stickers(self):
        browser = self.student()
        for path in ("/practice", "/mock"):
            html = browser.get(path)[2]
            self.assertIn("📐", html, path)
            self.assertIn("💻", html, path)
            self.assertIn('class="sticker sticker-sm sticker-yellow"' if path == "/mock" else
                          'class="sticker sticker-yellow"', html, path)
        html = browser.get("/mock")[2]
        self.assertIn('<span class="pair-plus" aria-hidden="true">+</span>', html)
        for emoji in ("📋", "⏱️", "🚀", "⭐", "🎓", "🏠", "📝", "🎯", "📈", "👤", "🚪"):
            self.assertIn(emoji, html)
        self.assertIn("<b>2 ч 12 мин</b>", html)
        self.assertEqual(views.format_duration(settings.MOCK_DURATION_MINUTES * 60), "4 ч 00 мин")
        html = browser.get("/lang/kk?next=/practice")[2]
        self.assertIn("📐", html)
        self.assertIn("⭐", html)

    def test_letter_marks_are_gone(self):
        browser = self.student()
        for path in ("/", "/dashboard", "/mock", "/practice", "/history", "/profile"):
            html = browser.get(path)[2]
            self.assertNotIn("subj-icon", html, path)
            self.assertNotIn("data-mark", html, path)
        for path in [*settings.TEMPLATES_DIR.rglob("*.html"), settings.BASE_DIR / "apps" / "views.py"]:
            text = path.read_text(encoding="utf-8")
            for word in ("subj-icon", "data-mark", "|mark", "subject_mark"):
                self.assertNotIn(word, text, path.name)
        css = (settings.STATIC_DIR / "style.css").read_text(encoding="utf-8")
        self.assertNotIn(".subj-icon", css)
        for text in (".sticker {", ".sticker-sm", ".sticker-yellow", "#fff4b8", "#eef0ff",
                     "--sticker-yellow: rgb(255 214 10 / 0.2)"):
            self.assertIn(text, css)
        dark = css[css.index(':root[data-theme="dark"]'):]
        self.assertIn("--sticker-blue: #1c2350", dark[: dark.index("}")])


# ── Тема оформления и дизайн ──

class ThemeTests(DatabaseTestCase):
    def test_switch_sets_cookie_and_returns_back(self):
        for code in ("light", "dark", "auto"):
            response, _ = call(f"/theme/{code}", "next=/login")
            self.assertEqual((response.status, header(response, "Location")), (303, "/login"))
            cookie = header(response, "Set-Cookie")
            self.assertTrue(cookie.startswith(f"ent_theme={code};"), cookie)
            self.assertIn("SameSite=Lax", cookie)

    def test_unknown_theme_and_foreign_next(self):
        self.assertEqual(call("/theme/pink")[0].status, 404)
        self.assertEqual(header(call("/theme/dark", "next=//evil.example")[0], "Location"), "/")

    def test_page_marks_chosen_theme(self):
        _, html = call("/login", cookies={"ent_theme": "dark"})
        self.assertIn('<html lang="ru" data-theme="dark">', html)
        self.assertIn('<meta name="color-scheme" content="dark">', html)
        self.assertRegex(html, r'class="pill-item pill-active" href="/theme/dark\?next=%2Flogin"')
        _, html = call("/login", cookies={"ent_theme": "light"})
        self.assertIn('data-theme="light"', html)

    def test_auto_by_default_and_for_garbage(self):
        for cookies in ({}, {"ent_theme": "auto"}, {"ent_theme": '"><script>'}):
            _, html = call("/", cookies=cookies)
            self.assertIn('<html lang="ru">', html)
            self.assertNotIn("data-theme", html)
            self.assertIn('<meta name="color-scheme" content="light dark">', html)
            self.assertIn('class="pill-item pill-active" href="/theme/auto', html)
            self.assertNotIn("<script", html)

    def test_switch_is_translated(self):
        _, html = call("/", cookies={"ent_lang": "kk"})
        self.assertIn('aria-label="Қараңғы тақырып"', html)
        self.assertIn('aria-label="Безендіру тақырыбы"', html)

    def test_fonts_with_licenses_and_csp(self):
        fonts = settings.STATIC_DIR / "fonts"
        for family in ("montserrat", "inter"):
            for subset in ("latin", "cyrillic", "cyrillic-ext"):
                self.assertEqual((fonts / f"{family}-{subset}-wght-normal.woff2").read_bytes()[:4], b"wOF2")
        for name in ("OFL-Montserrat.txt", "OFL-Inter.txt"):
            self.assertIn("SIL Open Font License", (fonts / name).read_text(encoding="utf-8"))
        self.assertEqual(server.serve_static("fonts/inter-cyrillic-wght-normal.woff2").content_type, "font/woff2")
        csp = dict(server.SECURITY_HEADERS)["Content-Security-Policy"]
        self.assertIn("font-src 'self'", csp)
        self.assertIn("default-src 'none'", csp)

    def test_css_has_both_themes_and_no_teacher_styles(self):
        css = (settings.STATIC_DIR / "style.css").read_text(encoding="utf-8")
        for text in (':root[data-theme="dark"]', ':root:not([data-theme="light"])', "prefers-color-scheme: dark",
                     "#f6f7fb", "#2b3cff", "#ffd60a", "#0a0d24", "#8d97ff"):
            self.assertIn(text, css)
        self.assertEqual(css.count("font-display: swap"), 6)
        self.assertNotIn("http", css)
        self.assertNotIn("linear-gradient", css)
        for selector in (".students-table", ".task-list", ".notification", ".school-card", ".bell", ".btn-google"):
            self.assertNotIn(selector, css)

    def test_hero_and_ads_note(self):
        _, html = call("/")
        self.assertIn('class="hero"', html)
        self.assertIn("Без рекламы во время теста", html)
        self.assertIn('id="bot"', html)
        _, html = call("/", cookies={"ent_lang": "kk"})
        self.assertIn("Тест кезінде жарнамасыз", html)


# ── Темы спецификации НЦТ ──

SPEC_TOPIC_COUNTS = {
    "kz_history": 55, "math_literacy": 10, "reading_literacy": 14, "math": 18, "physics": 25, "informatics": 13,
    "geography": 21, "biology": 12, "chemistry": 19, "world_history": 41, "law": 19, "kazakh_language": 4,
    "kazakh_literature": 31, "russian_language": 30, "russian_literature": 29, "foreign_language": 7,
}
KNOWN_GAPS = {"kz_history": {"53", "54", "55"}, "world_history": {"41"},
              "russian_language": {"26", "27", "28", "29", "30"}}


def all_generated():
    return {subject: [q for qtype in templates for q in generators.generate(subject, qtype,
                                                                             generators.DEFAULT_COUNTS[qtype])]
            for subject, templates in generators.SUBJECT_TEMPLATES.items()}


def all_json():
    result = {}
    for path in sorted(settings.QUESTIONS_DIR.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        result.setdefault(data["subject"], []).extend(data["questions"])
    return result


class TopicTests(DatabaseTestCase):
    def test_catalog_matches_specifications(self):
        self.assertEqual(set(topics.TOPICS), set(settings.SUBJECTS))
        for subject, count in SPEC_TOPIC_COUNTS.items():
            items = topics.topics_for(subject)
            self.assertEqual([item.code for item in items], [f"{n:02d}" for n in range(1, count + 1)], subject)
            self.assertTrue(all(item.section and item.name for item in items))
        self.assertEqual(topics.topic_label("math", "12"), "12. Арифметическая и геометрическая прогрессии")
        self.assertEqual(topics.topic_label("math", "99"), "Без темы")

    def test_every_question_has_a_valid_topic_and_gaps_only_shrink(self):
        covered = {}
        for source in (all_generated(), all_json()):
            for subject, questions in source.items():
                for question in questions:
                    code = question.get("topic", "")
                    self.assertIsNotNone(topics.get_topic(subject, code), f"{subject}: {question['text'][:60]}")
                    covered.setdefault(subject, set()).add(code)
        for subject in settings.SUBJECTS:
            empty = {item.code for item in topics.topics_for(subject)} - covered.get(subject, set())
            self.assertLessEqual(empty, KNOWN_GAPS.get(subject, set()), subject)

    def test_literature_only_program_works(self):
        text = " ".join(q["text"] + " " + " ".join(q["options"]) for q in all_generated()["russian_literature"])
        for work in ("Отцы и дети", "Мастер и Маргарита", "Анна Каренина", "Вишнёвый сад", "Тихий Дон"):
            self.assertNotIn(work, text)

    def test_validate_question_checks_topic(self):
        question = {"type": "single", "text": "?", "options": ["1", "2"], "correct": ["A"], "explanation": "x",
                    "topic": "05"}
        self.assertEqual(validate_question(question, "math"), [])
        self.assertTrue(validate_question({**question, "topic": "77"}, "math"))
        self.assertTrue(validate_question({**question, "topic": 5}, "math"))
        self.assertEqual(validate_question({**question, "topic": ""}, "math"), [])

    def test_retire_untagged(self):
        add_question("math", "single", "Старый вопрос без темы", ["1", "2"], ["A"])
        add_question("math", "single", "Вопрос с темой", ["1", "2"], ["A"], topic="05")
        models.insert_question(models.Question(0, "math", "single", "Вопрос админа", "", ["1", "2"], [], ["A"], "x"))
        self.assertEqual(models.retire_untagged_questions(), 1)
        self.assertEqual({q.text for q in models.list_questions("math")}, {"Вопрос с темой", "Вопрос админа"})
        self.assertEqual(models.topic_counts(), {("math", "05"): 1, ("math", ""): 1})

    def test_json_seed_sets_topics(self):
        seed.seed(with_generated=False)
        counts = models.topic_counts()
        self.assertGreater(counts.get(("math", "05"), 0), 0)
        self.assertNotIn(("math", ""), counts)

    def test_weak_topics(self):
        for number in range(6):
            add_question("math", "single", f"Прогрессия {number}", ["1", "2"], ["A"], topic="12")
            add_question("math", "single", f"Уравнение {number}", ["1", "2"], ["A"], topic="05")
        user_id = create_user("Ученик", "s@mail.kz")
        attempt_id = ent.build_practice(user_id, "math")
        chosen = {}
        for answer in models.get_answers(attempt_id):
            right = models.get_question(answer.question_id).topic == "05"
            chosen[answer.id] = answer.correct if right else [x for x in "AB" if x not in answer.correct][:1]
        models.save_answers(attempt_id, chosen)
        ent.finish_attempt(models.get_attempt(attempt_id, user_id))
        strengths = {(item.subject, item.topic): item for item in ent.topic_strengths(user_id)}
        self.assertEqual(strengths[("math", "12")].percent, 0)
        self.assertEqual(strengths[("math", "05")].percent, 100)
        weak = ent.weak_topics(user_id)
        self.assertEqual([(w.subject, w.topic) for w in weak], [("math", "12")])
        self.assertEqual(weak[0].name, "12. Арифметическая и геометрическая прогрессии")


class WeakTopicsPageTests(ServerTestCase):
    def test_weak_topics_on_dashboard(self):
        for number in range(10):
            add_question("math", "single", f"Прогрессия {number}", ["1", "2"], ["A"], topic="12")
        browser = self.student()
        user_id = self.user_id(browser)
        attempt_id = ent.build_practice(user_id, "math")
        models.save_answers(attempt_id, {answer.id: [x for x in "AB" if x not in answer.correct][:1]
                                         for answer in models.get_answers(attempt_id)})
        ent.finish_attempt(models.get_attempt(attempt_id, user_id))
        html = browser.get("/dashboard")[2]
        self.assertIn("Слабые темы ЕНТ", html)
        self.assertIn("12. Арифметическая и геометрическая прогрессии", html)


# ── Генераторы и загрузка вопросов ──

def correct_values(question):
    return [question["options"][settings.OPTION_LETTERS.index(letter)] for letter in question["correct"]]


class FormatTests(unittest.TestCase):
    def test_num_plural_and_spaces(self):
        self.assertEqual([num(1234.5), num(-3), num(2.0), num(Fraction(-1, 2)), num(0.0625, 4)],
                         ["1 234,5", "−3", "2", "−1/2", "0,0625"])
        self.assertEqual([plural(n, "место", "места", "мест") for n in (1, 3, 5, 11, 21, 24)],
                         ["место", "места", "мест", "мест", "место", "места"])
        self.assertEqual(space_thousands("F = 3122 Н, x²=10000"), "F = 3 122 Н, x²=10 000")
        self.assertEqual(space_thousands("0,0625 и 1 234"), "0,0625 и 1 234")

    def test_century_boundaries(self):
        cases = {800: "VIII", 801: "IX", 1800: "XVIII", 1801: "XIX", 1900: "XIX", 1901: "XX", 2001: "XXI"}
        for year, expected in cases.items():
            self.assertEqual(_century((year - 1) // 100 * 100), expected, year)


class GeneratorTests(unittest.TestCase):
    def test_every_profile_subject_fills_its_quota(self):
        for subject in generators.SUBJECT_TEMPLATES:
            for qtype, need in settings.SUBJECTS[subject].quota:
                with self.subTest(subject=subject, qtype=qtype):
                    self.assertGreaterEqual(len(generators.generate(subject, qtype, need * 4)), need * 4)

    def test_every_template_makes_valid_questions(self):
        rng = random.Random(1)
        for subject, templates in generators.SUBJECT_TEMPLATES.items():
            for qtype, functions in templates.items():
                for function in functions:
                    made = 0
                    for _ in range(300):
                        try:
                            question = function(rng)
                        except generators.SkipQuestion:
                            continue
                        made += 1
                        with self.subTest(template=function.__name__):
                            self.assertEqual(validate_question(question), [])
                            self.assertEqual(question["type"], qtype)
                            options = question["options"]
                            self.assertEqual(len(set(options)), len(options))
                            if qtype in (settings.SINGLE, settings.CONTEXT):
                                self.assertEqual(len(options), 4)
                            if qtype == settings.MULTIPLE:
                                self.assertEqual(len(options), 6)
                                self.assertTrue(1 <= len(question["correct"]) <= 3)
                            self.assertNotRegex(question["explanation"], r"(вариант|ответ) [A-H]\b")
                    self.assertGreater(made, 50, function.__name__)

    def test_generate_is_reproducible_and_unique(self):
        first = generators.generate("math", settings.SINGLE, 300)
        self.assertEqual(first, generators.generate("math", settings.SINGLE, 300))
        texts = [q["text"] for q in first]
        self.assertEqual(len(texts), len(set(texts)))
        self.assertEqual(len(first), 300)

    def test_answers_are_computed(self):
        for question in generators.generate("math", settings.SINGLE, 600):
            text = question["text"]
            if text.startswith("Найдите ") and "% от числа" in text:
                percent, number = text.removeprefix("Найдите ").removesuffix(".").split("% от числа ")
                expected = int(number.replace(" ", "")) * int(percent) // 100
                self.assertEqual(correct_values(question)[0].replace(" ", ""), str(expected), text)
        for question in generators.generate("physics", settings.SINGLE, 600):
            if question["text"].startswith("Резисторы") and "последовательно" in question["text"]:
                parts = question["text"].split()
                self.assertEqual(correct_values(question)[0], f"{int(parts[1]) + int(parts[4])} Ом")

    def test_kazakh_generators_are_kazakh_and_valid(self):
        russian_words = {"и", "на", "для", "или", "что", "это", "по", "из", "от", "до", "как", "какой", "какая",
                         "сколько", "найдите", "чему", "равна", "равен", "выберите", "установите", "соответствие"}
        for subject, templates in generators.KK_TEMPLATES.items():
            for qtype in templates:
                questions = generators.generate(subject, qtype, 50, lang="kk")
                with self.subTest(subject=subject, qtype=qtype):
                    self.assertTrue(questions)
                    for question in questions:
                        self.assertEqual(validate_question(question, subject), [])
                        self.assertEqual(question["language"], "kk")
                        whole = " ".join([question["text"], question.get("context", ""), question["explanation"],
                                          *question["options"], *question.get("left", [])])
                        self.assertTrue(KAZAKH_LETTERS.search(whole), question["text"])
                        words = set(re.findall(r"[а-яёәғқңөұүһі]+", question["text"].lower()))
                        self.assertFalse(words & russian_words, question["text"])


class FullSeedTests(DatabaseTestCase):
    def test_seed_fills_every_pair_in_both_languages(self):
        _, errors = seed.seed()
        self.assertEqual(errors, [])
        counts = models.question_counts()
        for subject in generators.SUBJECT_TEMPLATES:
            if subject not in settings.COMPULSORY_CODES:
                for qtype, need in settings.SUBJECTS[subject].quota:
                    self.assertGreaterEqual(counts[(subject, qtype)], need * 3, subject)
        self.assertEqual(models.language_counts(), {"ru": 8908, "kk": 5885, "en": 736})
        for language in settings.LANGUAGES:
            user_id = create_user("Ученик", f"{language}@mail.kz", language=language)
            for index in settings.pairs_for(language):
                with self.subTest(language=language, pair=settings.PROFILE_PAIRS[index]):
                    attempt = models.get_attempt(ent.build_mock(user_id, index), user_id)
                    self.assertEqual(len(models.get_answers(attempt.id)), settings.MOCK_TOTAL_QUESTIONS)
                    self.assertEqual((attempt.max_score, attempt.shortage), (settings.MOCK_MAX_SCORE, []))
                    ent.finish_attempt(attempt)
        self.assertIn("Всего в банке: ru 8908, kk 5885, en 736 = 15529", seed.language_table())
        seed.seed()
        self.assertEqual(models.question_counts(), counts)


# ── Telegram-бот ──

class FakeAPI:
    def __init__(self):
        self.calls = []

    def call(self, method, **params):
        self.calls.append((method, params))
        return [] if method == "getUpdates" else True

    def sent(self):
        return [params for method, params in self.calls if method == "sendMessage"]

    def last(self):
        return self.sent()[-1]

    def edits(self, method):
        return [params for name, params in self.calls if name == method]


def buttons(message):
    rows = (message.get("reply_markup") or {}).get("inline_keyboard", [])
    return [button for row in rows for button in row]


def message_update(text, chat_type="private"):
    return {"update_id": 1, "message": {"message_id": 1, "text": text, "chat": {"id": TG_ID, "type": chat_type},
                                        "from": {"id": TG_ID, "first_name": "Аружан", "last_name": "Т."}}}


def callback_update(data, telegram_id=TG_ID):
    return {"update_id": 2, "callback_query": {
        "id": "cb1", "data": data, "from": {"id": telegram_id, "first_name": "Аружан"},
        "message": {"message_id": 55, "chat": {"id": telegram_id, "type": "private"}}}}


class EnvTests(DatabaseTestCase):
    def test_load_env(self):
        path = Path(self.tmp.name) / ".env"
        path.write_text("# комментарий\n\nTELEGRAM_BOT_TOKEN='123:abc'\nexport SITE_URL=\"https://x.kz/\"\n"
                        "BROKEN LINE\nEMPTY=\n", encoding="utf-8")
        self.assertEqual(settings.load_env(path), {"TELEGRAM_BOT_TOKEN": "123:abc", "SITE_URL": "https://x.kz/",
                                                   "EMPTY": ""})
        self.assertEqual(settings.load_env(Path(self.tmp.name) / "missing.env"), {})

    def test_env_overrides(self):
        env = {**os.environ, "HOST": "0.0.0.0", "PORT": "8080", "DATABASE_PATH": "/tmp/x.sqlite3",
               "COOKIE_SECURE": "1", "BACKUP_DIR": "/tmp/b", "BACKUP_KEEP": "3"}
        code = ("from root import settings; print(settings.HOST, settings.PORT, settings.DATABASE_PATH, "
                "settings.COOKIE_SECURE, settings.BACKUP_DIR, settings.BACKUP_KEEP)")
        result = subprocess.run([sys.executable, "-c", code], cwd=settings.BASE_DIR, env=env, capture_output=True,
                                text=True, check=True)
        self.assertEqual(result.stdout.split(), ["0.0.0.0", "8080", "/tmp/x.sqlite3", "True", "/tmp/b", "3"])

    def test_gitignore(self):
        lines = (settings.BASE_DIR / ".gitignore").read_text(encoding="utf-8").splitlines()
        for pattern in (".env", "backups/", "*.sqlite3.gz", "PLAN.md", "CLAUDE.md"):
            self.assertIn(pattern, lines)


class TelegramApiTests(DatabaseTestCase):
    def test_call_success_and_errors(self):
        requests = []

        def opener(request, timeout):
            requests.append((request, timeout))
            body = json.loads(request.data)
            if body.get("fail"):
                raise urllib.error.HTTPError(request.full_url, 400, "Bad Request", {}, io.BytesIO(
                    b'{"ok": false, "error_code": 400, "description": "chat not found"}'))
            return io.BytesIO(json.dumps({"ok": True, "result": {"echo": body}}).encode())

        api = TelegramAPI("TOKEN", opener=opener)
        self.assertEqual(api.call("sendMessage", chat_id=1, text="Привет"), {"echo": {"chat_id": 1, "text": "Привет"}})
        request, _ = requests[0]
        self.assertEqual(request.full_url, "https://api.telegram.org/botTOKEN/sendMessage")
        self.assertEqual(request.get_header("Content-type"), "application/json")
        api.call("getUpdates", timeout=30)
        self.assertEqual(requests[-1][1], 45)
        with self.assertRaises(TelegramError) as caught:
            api.call("sendMessage", fail=True)
        self.assertEqual((str(caught.exception), caught.exception.code), ("chat not found", 400))

    def test_polling_survives_errors(self):
        script = [urllib.error.URLError("нет сети"), [message_update("/start") | {"update_id": 10}],
                  [{"update_id": 11, "edited_message": {}}], TelegramError("Unauthorized", 401)]
        calls = []

        class ScriptedAPI(FakeAPI):
            def call(self, method, **params):
                calls.append((method, params))
                if method != "getUpdates":
                    return True
                step = script.pop(0)
                if isinstance(step, Exception):
                    raise step
                return step

        pauses = []
        with self.assertRaises(TelegramError), self.assertLogs("ent_master.bot", "WARNING"):
            run_polling(ScriptedAPI(), sleep=pauses.append)
        polls = [params for method, params in calls if method == "getUpdates"]
        self.assertEqual(pauses, [1.0])
        self.assertNotIn("offset", polls[0])
        self.assertEqual((polls[2]["offset"], polls[3]["offset"]), (11, 12))
        self.assertIn("sendMessage", [method for method, _ in calls])

    def test_send_document_multipart(self):
        captured = {}

        def opener(request, timeout):
            captured["url"], captured["type"], captured["body"] = request.full_url, request.get_header(
                "Content-type"), request.data
            return io.BytesIO(json.dumps({"ok": True, "result": {"message_id": 1}}).encode())

        data = bytes(range(256)) * 10
        self.assertEqual(TelegramAPI("TOKEN", opener=opener).send_document(42, 'копия"1.gz', data, "Подпись"),
                         {"message_id": 1})
        self.assertTrue(captured["url"].endswith("/botTOKEN/sendDocument"))
        form, files = server.parse_multipart(captured["type"], captured["body"])
        self.assertEqual(form, {"chat_id": ["42"], "caption": ["Подпись"]})
        self.assertEqual((files["document"].filename, files["document"].data), ("копия1.gz", data))
        with self.assertRaises(TelegramError):
            TelegramAPI("TOKEN", opener=lambda r, timeout: io.BytesIO(b'{"ok": false, "description": "big"}')) \
                .send_document(1, "a.gz", b"x")


class BotTests(DatabaseTestCase):
    def setUp(self):
        super().setUp()
        for qtype in (settings.SINGLE, settings.MULTIPLE, settings.MATCHING):
            add_questions("math", qtype, 1)
        self.api = FakeAPI()
        self.bot = Bot(self.api)

    def press(self, data):
        self.bot.handle_update(callback_update(data))

    def notice(self):
        return self.api.edits("answerCallbackQuery")[-1].get("text", "")

    def test_start_menu_and_login_link(self):
        self.bot.handle_update(message_update("/start"))
        menu = self.api.last()
        self.assertEqual(menu["chat_id"], TG_ID)
        self.assertIn("Привет, Аружан", menu["text"])
        self.assertEqual([b["text"] for b in buttons(menu)], ["🔐 Войти на сайт", "🎯 Тренировка", "📊 Мои результаты"])
        before = len(self.api.calls)
        self.bot.handle_update(message_update("/start", chat_type="group"))
        self.assertEqual(len(self.api.calls), before)
        self.press("login")
        text = self.api.last()["text"]
        match = re.search(r"(http\S+/tg/login\?token=(\S+))", text)
        self.assertIsNotNone(auth.peek_telegram_token(match.group(2)))
        self.assertEqual(buttons(self.api.last()), [])
        self.assertEqual(self.api.last()["link_preview_options"], {"is_disabled": True})
        with mock.patch.object(settings, "SITE_URL", "https://ent-master.example.kz"):
            self.press("login")
        self.assertTrue(buttons(self.api.last())[0]["url"].startswith("https://ent-master.example.kz/tg/login?token="))
        self.assertEqual(self.api.edits("answerCallbackQuery")[-1]["callback_query_id"], "cb1")

    def test_training_requires_link(self):
        for data in ("train", "results", "subj:math", "next:1"):
            self.press(data)
            if data in ("train", "results"):
                self.assertIn("войдите на сайт", self.api.last()["text"])
        self.assertEqual(models.list_questions("math")[0].used, 0)

    def test_full_training(self):
        user_id = auth.create_telegram_user(TG_ID, "Аружан")
        self.press("train")
        subject_buttons = [b["callback_data"] for b in buttons(self.api.last())]
        self.assertIn("subj:math", subject_buttons)
        self.assertNotIn("subj:physics", subject_buttons)
        self.press("subj:math")
        attempt = models.get_in_progress_attempt(user_id, ent.PRACTICE)
        answers = models.get_answers(attempt.id)
        self.assertEqual(len(answers), 3)
        self.assertIn("вопрос 1 из 3", self.api.last()["text"])
        for number, answer in enumerate(answers, start=1):
            prefix = f"{attempt.id}:{answer.id}"
            if number > 1:
                self.press(f"next:{attempt.id}")
                self.assertIn(f"вопрос {number} из 3", self.api.last()["text"])
            question_message = self.api.last()
            self.assertIn(answer.text, question_message["text"])
            if answer.qtype == settings.SINGLE:
                self.assertIn(f"a:{prefix}:{answer.correct[0]}", [b["callback_data"] for b in buttons(question_message)])
                self.press(f"a:{prefix}:{answer.correct[0]}")
                self.assertIn("✅ Верно!", self.api.last()["text"])
            elif answer.qtype == settings.MULTIPLE:
                first = answer.correct[0]
                self.press(f"t:{prefix}:{first}")
                markup = self.api.edits("editMessageReplyMarkup")[-1]["reply_markup"]
                self.assertIn(f"✅ {first}", [b["text"] for row in markup["inline_keyboard"] for b in row])
                self.press(f"a:{prefix}:{first}")
                self.assertIn("❌ Неверно", self.api.last()["text"])
                self.assertIn("Правильный ответ", self.api.last()["text"])
            else:
                self.press(f"m:{prefix}:{answer.correct[0]}")
                self.assertIn("строки 2", self.api.edits("editMessageText")[-1]["text"])
                self.press(f"m:{prefix}:{''.join(answer.correct)}")
                self.assertIn("✅ Верно!", self.api.last()["text"])
            self.assertIn("💡 Почему так: Объяснение к заданию", self.api.last()["text"])
            self.assertEqual(self.api.edits("editMessageReplyMarkup")[-1]["reply_markup"], {"inline_keyboard": []})
            self.press(f"a:{prefix}:-")
            self.assertEqual(self.notice(), "Вы уже ответили на этот вопрос")
        self.assertEqual([b["callback_data"] for b in buttons(self.api.last())], [f"fin:{attempt.id}"])
        self.press(f"fin:{attempt.id}")
        finished = models.get_attempt(attempt.id, user_id)
        self.assertTrue(finished.is_finished)
        self.assertEqual(finished.score, 1 + 0 + 2)
        self.assertIn(f"Результат: 3 из {finished.max_score} баллов", self.api.last()["text"])
        self.assertIn(f"/result/{attempt.id}", self.api.last()["text"])
        self.press("results")
        results = self.api.last()["text"]
        for text in ("Тренировок: 1", f"3/{finished.max_score}", "Пробный ЕНТ ещё не проходили"):
            self.assertIn(text, results)
        self.press(f"a:{attempt.id}:{answers[0].id}:A")
        self.assertEqual(self.notice(), "Тренировка уже завершена")

    def test_skip_continue_and_foreign_attempt(self):
        user_id = auth.create_telegram_user(TG_ID, "Аружан")
        self.press("subj:math")
        attempt = models.get_in_progress_attempt(user_id, ent.PRACTICE)
        first = models.get_answers(attempt.id)[0]
        self.press(f"a:{attempt.id}:{first.id}:-")
        self.assertIn("⏭ Пропущено", self.api.last()["text"])
        self.press("train")
        self.assertIn("▶️ Продолжить: Математика (1/3)", [b["text"] for b in buttons(self.api.last())])
        auth.create_telegram_user(555, "Чужой")
        self.bot.handle_update(callback_update(f"next:{attempt.id}", telegram_id=555))
        self.assertEqual(self.notice(), "Эта тренировка не найдена")
        for data in ("a:x:y:z", f"a:{attempt.id}:999:A", f"a:{attempt.id}:{first.id}:Z", "zzz"):
            self.press(data)
            self.assertIn(self.notice(), ("Кнопка устарела", "Вы уже ответили на этот вопрос"))

    def test_bot_speaks_user_language(self):
        user_id = auth.create_telegram_user(TG_ID, "Аружан")
        models.set_language(user_id, "kk")
        self.bot.handle_update(message_update("/start"))
        self.assertIn("Сәлем, Аружан", self.api.last()["text"])


class TelegramLoginPagesTests(ServerTestCase):
    @staticmethod
    def token(telegram_id=TG_ID):
        return urllib.parse.urlsplit(auth.telegram_login_url(telegram_id, "Аружан Т.")).query.removeprefix("token=")

    def test_new_account_and_one_time_token(self):
        browser = self.browser()
        token = self.token()
        for _ in range(2):
            status, _, html, _ = browser.get(f"/tg/login?token={token}")
            self.assertEqual(status, 200)
        self.assertIn("Аружан Т.", html)
        self.assertIn("Создать аккаунт и войти", html)
        status, path, html, _ = browser.post("/tg/login", {"token": token, "action": "new"})
        self.assertEqual((status, path), (200, "/dashboard?msg=tg_linked"))
        self.assertIn("Telegram привязан", html)
        self.assertIn("Привет, Аружан Т.!", html)
        self.assertEqual(models.get_user_by_telegram(TG_ID).login, f"tg{TG_ID}")
        other = self.browser()
        status, _, html, _ = other.post("/tg/login", {"token": token, "action": "new"})
        self.assertEqual(status, 400)
        self.assertIn("недействительна", html)
        self.assertEqual(other.get(f"/tg/login?token={token}")[0], 400)
        self.assertEqual(other.get("/tg/login?token=garbage")[0], 400)
        token = self.token()
        self.assertIn("привязан к аккаунту", other.get(f"/tg/login?token={token}")[2])
        self.assertEqual(other.post("/tg/login", {"token": token, "action": "login"})[1], "/dashboard?msg=tg_linked")
        with models.connect() as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM users").fetchone()[0], 1)

    def test_link_existing_account_with_password(self):
        create_user("Аружан", "aru@mail.kz")
        browser = self.browser()
        token = self.token()
        status, _, html, _ = browser.post("/tg/login", {"token": token, "action": "link", "login": "aru@mail.kz",
                                                        "password": "wrong-pass"})
        self.assertEqual(status, 400)
        self.assertIn("Неверный телефон/почта или пароль", html)
        self.assertIn('value="aru@mail.kz"', html)
        _, path, _, _ = browser.post("/tg/login", {"token": token, "action": "link", "login": " ARU@mail.kz",
                                                   "password": PASSWORD})
        self.assertEqual(path, "/dashboard?msg=tg_linked")
        self.assertEqual(models.get_user_by_telegram(TG_ID).login, "aru@mail.kz")

    def test_telegram_moves_from_auto_account(self):
        auto_id = auth.create_telegram_user(TG_ID, "Авто")
        create_user("Аружан", "aru@mail.kz")
        browser = self.login("aru@mail.kz")
        token = self.token()
        html = browser.get(f"/tg/login?token={token}")[2]
        self.assertIn("привязан к аккаунту <strong>Авто</strong>", html)
        self.assertIn("Привязать к моему аккаунту «Аружан»", html)
        self.assertNotIn("Создать аккаунт и войти", html)
        self.assertEqual(browser.post("/tg/login", {"token": token, "action": "current", "csrf_token": csrf(html)})[1],
                         "/dashboard?msg=tg_linked")
        self.assertEqual(models.get_user_by_telegram(TG_ID).login, "aru@mail.kz")
        with models.connect() as connection:
            self.assertIsNone(connection.execute("SELECT telegram_id FROM users WHERE id = ?", (auto_id,))
                              .fetchone()["telegram_id"])
        models.bind_telegram(models.find_user("aru@mail.kz").id, 999)
        self.assertEqual(auth.create_telegram_user(TG_ID, "Авто"), auto_id)

    def test_link_current_session_needs_csrf_and_expiry(self):
        browser = self.student("me@mail.kz", name="Мадина")
        token = self.token()
        html = browser.get(f"/tg/login?token={token}")[2]
        self.assertIn("Привязать к моему аккаунту «Мадина»", html)
        self.assertEqual(browser.post("/tg/login", {"token": token, "action": "current"})[0], 403)
        self.assertEqual(browser.post("/tg/login", {"token": token, "action": "current", "csrf_token": csrf(html)})[1],
                         "/dashboard?msg=tg_linked")
        self.assertEqual(models.get_user_by_telegram(TG_ID).login, "me@mail.kz")
        token = self.token(42)
        with models.connect() as connection:
            connection.execute("UPDATE telegram_login_tokens SET expires_at = ?", (time.time() - 1,))
        self.assertEqual(browser.get(f"/tg/login?token={token}")[0], 400)
        self.assertEqual(browser.post("/tg/login", {"token": token, "action": "new",
                                                    "csrf_token": csrf(browser.get("/profile")[2])})[0], 400)
        self.assertIsNone(models.get_user_by_telegram(42))


# ── Показ через интернет (--share) ──

FAKE_CLOUDFLARED = """#!{python}
import signal, sys, time
signal.signal(signal.SIGINT, lambda *a: sys.exit(0))
print("2026-11-27T10:00:00Z INF Requesting new quick Tunnel on trycloudflare.com...", flush=True)
print("2026-11-27T10:00:01Z INF |  https://quiet-river-1234.trycloudflare.com  |", flush=True)
print("2026-11-27T10:00:02Z INF Registered tunnel connection connIndex=0", flush=True)
while True:
    time.sleep(0.1)
"""


class ShareTests(DatabaseTestCase):
    def test_local_url_and_tunnel_banner(self):
        self.assertEqual(settings.LOCAL_URL, f"http://localhost:{settings.PORT}")
        line = "2026-11-27T10:00:00Z INF |  https://quiet-river-1234.trycloudflare.com  |"
        self.assertEqual(launcher.TUNNEL_URL_RE.search(line).group(0), "https://quiet-river-1234.trycloudflare.com")
        banner = launcher.share_banner("https://abc.trycloudflare.com")
        self.assertIn("https://abc.trycloudflare.com", banner)
        self.assertIn("Ctrl+C", banner)

    def test_demo_admin_blocked_only_in_share_mode(self):
        demo = models.User(1, "Демо", DEMO_ADMIN, models.ROLE_ADMIN)
        with mock.patch.object(settings, "SHARE_MODE", False):
            self.assertFalse(auth.is_blocked_demo_admin(demo))
        with mock.patch.object(settings, "SHARE_MODE", True):
            self.assertTrue(auth.is_blocked_demo_admin(demo))
            self.assertTrue(auth.is_blocked_demo_admin(models.User(1, "Д", DEMO_ADMIN.upper(), models.ROLE_ADMIN)))
            self.assertFalse(auth.is_blocked_demo_admin(models.User(2, "У", "student@entmaster.demo")))
            self.assertFalse(auth.is_blocked_demo_admin(models.User(3, "Г", "boss@school.kz", models.ROLE_ADMIN)))

    def test_existing_demo_admin_session_ignored(self):
        admin_id = create_user("Админ Демо", DEMO_ADMIN, role=models.ROLE_ADMIN)
        token = auth.login(Request("GET", "/"), admin_id).split(";")[0].split("=", 1)[1]
        request = Request("GET", "/", cookies={settings.SESSION_COOKIE_NAME: token})
        with mock.patch.object(settings, "SHARE_MODE", True):
            auth.attach_user(request)
        self.assertIsNone(request.user)
        auth.attach_user(request)
        self.assertIsNotNone(request.user)

    def test_weak_admin_password_detected(self):
        create_user("Главный", "boss@school.kz", "admin2026", role=models.ROLE_ADMIN)
        create_user("Второй", "second@school.kz", "Very-Long-Unique-9431", role=models.ROLE_ADMIN)
        create_user("Демо", DEMO_ADMIN, "123456", role=models.ROLE_ADMIN)
        self.assertEqual(auth.weak_admin_logins(), ["boss@school.kz"])

    @unittest.skipUnless(os.name == "posix", "нужен posix")
    def test_tunnel_url_and_stop(self):
        with tempfile.TemporaryDirectory() as folder:
            fake = Path(folder) / "cloudflared"
            fake.write_text(FAKE_CLOUDFLARED.format(python=sys.executable), encoding="utf-8")
            fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
            tunnel = launcher.Tunnel(str(fake), "http://localhost:8000")
            try:
                self.assertEqual(tunnel.wait(10), "https://quiet-river-1234.trycloudflare.com")
            finally:
                started = time.monotonic()
                launcher.stop(tunnel.process, launcher.TUNNEL_LABEL)
            self.assertIsNotNone(tunnel.process.poll())
            self.assertLess(time.monotonic() - started, launcher.STOP_TIMEOUT_SECONDS)


class ShareServerTests(ServerTestCase):
    def setUp(self):
        super().setUp()
        create_user("Админ Демо", DEMO_ADMIN, role=models.ROLE_ADMIN)
        create_user("Ученик", "student@" + settings.DEMO_EMAIL_DOMAIN)
        patcher = mock.patch.object(settings, "SHARE_MODE", True)
        patcher.start()
        self.addCleanup(patcher.stop)
        server.tls_warned_at[0] = 0.0

    def test_tls_client_hello_gets_hint_not_400(self):
        with self.assertLogs("ent_master", level="WARNING") as logs:
            with socket.create_connection(("127.0.0.1", self.server.server_address[1]), timeout=5) as sock:
                sock.sendall(b"\x16\x03\x01\x02\x00\x01\x00\x01\xfc\x03\x03" + b"\x00" * 40 + b"\r\n")
                self.assertEqual(sock.recv(1024), b"")
        self.assertIn("http://localhost", "\n".join(logs.output))
        self.assertNotIn("Bad request version", "\n".join(logs.output))
        self.assertNotIn("Strict-Transport-Security", self.browser().get("/")[3])

    def test_student_login_behind_tunnel_and_demo_admin_blocked(self):
        browser = self.browser()
        browser.opener.addheaders = [("X-Forwarded-Proto", "https"), ("Host", "quiet-river-1234.trycloudflare.com")]
        status, path, html, _ = browser.post("/login", {"login": "student@" + settings.DEMO_EMAIL_DOMAIN,
                                                        "password": PASSWORD, "next": "/dashboard"})
        self.assertEqual((status, path), (200, "/dashboard"))
        cookie = next(c for c in browser.cookies if c.name == settings.SESSION_COOKIE_NAME)
        self.assertTrue(cookie.has_nonstandard_attr("HttpOnly"))
        self.assertNotIn("127.0.0.1", html)
        browser.post("/logout", {"csrf_token": csrf(html)})
        self.assertTrue(browser.get("/dashboard")[1].startswith("/login"))
        other = self.browser()
        status, _, html, _ = other.post("/login", {"login": DEMO_ADMIN, "password": PASSWORD})
        self.assertEqual(status, 400)
        self.assertIn("Демо-администратор не может войти", html)
        self.assertFalse(any(c.name == settings.SESSION_COOKIE_NAME for c in other.cookies))


# ── Сервер: бэкапы, оповещения, загрузка файлов ──

class FakeSender:
    def __init__(self, fail=False):
        self.messages, self.documents, self.fail = [], [], fail

    def call(self, method, **params):
        if self.fail:
            raise TelegramError("сеть недоступна")
        self.messages.append((params["chat_id"], params["text"]))
        return True

    def send_document(self, chat_id, filename, data, caption=""):
        if self.fail:
            raise TelegramError("сеть недоступна")
        self.documents.append((chat_id, filename, data, caption))
        return True


class MultipartTests(unittest.TestCase):
    def test_parse_fields_and_binary_file(self):
        body, content_type = multipart({"title": "Баннер", "places": ["a", "b"]}, {"image": ("x.png", "image/png", PNG)})
        form, files = server.parse_multipart(content_type, body)
        self.assertEqual(form, {"title": ["Баннер"], "places": ["a", "b"]})
        self.assertEqual((files["image"].filename, files["image"].data), ("x.png", PNG))

    def test_broken_body(self):
        self.assertEqual(server.parse_multipart("multipart/form-data; boundary=zz", b"\x00garbage"), ({}, {}))
        self.assertEqual(server.parse_multipart("multipart/form-data", b"--x\r\n"), ({}, {}))


class BackupTests(DatabaseTestCase):
    def make_copy(self):
        create_user("Али", "ali@mail.kz")
        return backup.make_backup(models.database_path, Path(self.tmp.name) / "backups")

    def test_backup_restore_and_rotation(self):
        create_user("Али", "ali@mail.kz")
        target = Path(self.tmp.name) / "backups"
        made = [backup.make_backup(models.database_path, target, keep=3, now=1_800_000_000 + i * 60) for i in range(5)]
        self.assertEqual(backup.list_backups(target), made[-3:])
        restored = Path(self.tmp.name) / "restored.sqlite3"
        restored.write_bytes(gzip.decompress(made[-1].read_bytes()))
        with closing(sqlite3.connect(restored)) as connection:
            self.assertEqual(connection.execute("SELECT login FROM users").fetchone()[0], "ali@mail.kz")
        self.assertFalse(list(target.glob("*.sqlite3")))

    def test_missing_database(self):
        with self.assertRaises(backup.BackupError):
            backup.make_backup(Path(self.tmp.name) / "nope.sqlite3", Path(self.tmp.name) / "b")
        with mock.patch.object(backup, "make_backup", side_effect=backup.BackupError("нет базы")), \
                mock.patch("sys.stderr"):
            self.assertEqual(backup.main([]), 1)

    def test_send_backup_and_command_exit_codes(self):
        path = self.make_copy()
        api = FakeSender()
        with mock.patch.object(settings, "ADMIN_TELEGRAM_CHAT_IDS", [111]):
            self.assertEqual(alerts.send_backup(path, api), 1)
            self.assertEqual(api.documents[0][:3], (111, path.name, path.read_bytes()))
            self.assertIn("резервная копия базы", api.documents[0][3])
            with mock.patch.object(settings, "TELEGRAM_FILE_LIMIT_BYTES", 10):
                self.assertEqual(alerts.send_backup(path, api), 1)
            self.assertIn("больше 50 МБ", api.messages[-1][1])
        with mock.patch.object(backup, "make_backup", return_value=path), mock.patch("sys.stdout"), \
                mock.patch("sys.stderr"):
            with mock.patch.object(alerts, "send_backup", return_value=1) as sent:
                self.assertEqual(backup.main(["--telegram"]), 0)
                sent.assert_called_once_with(path)
            with mock.patch.object(alerts, "send_backup", return_value=0):
                self.assertEqual(backup.main(["--telegram"]), 1)
            with mock.patch.object(alerts, "send_backup") as not_called:
                self.assertEqual(backup.main([]), 0)
                not_called.assert_not_called()


class AlertTests(DatabaseTestCase):
    def setUp(self):
        super().setUp()
        self.state = Path(self.tmp.name) / "alerts.json"
        self.api = FakeSender()
        patcher = mock.patch.multiple(settings, ADMIN_TELEGRAM_CHAT_IDS=[111], ALERT_STATE_PATH=self.state)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_env_or_linked_admins(self):
        admin_id = create_user("Админ", "admin@mail.kz", role=models.ROLE_ADMIN)
        models.bind_telegram(create_user("Ученик", "s@mail.kz"), 555)
        with mock.patch.object(settings, "ADMIN_TELEGRAM_CHAT_IDS", []):
            self.assertEqual(alerts.recipients(), [])
            models.bind_telegram(admin_id, 777)
            self.assertEqual(alerts.recipients(), [777])
        self.assertEqual(alerts.recipients(), [111])

    def test_no_token_or_recipient(self):
        with mock.patch.object(settings, "TELEGRAM_BOT_TOKEN", ""), self.assertLogs("server.alerts", "WARNING"):
            self.assertEqual(alerts.send("текст"), 0)
        with mock.patch.object(settings, "ADMIN_TELEGRAM_CHAT_IDS", []), self.assertLogs("server.alerts", "WARNING"):
            self.assertEqual(alerts.send("текст", FakeSender()), 0)

    def test_crash_alert_with_cooldown(self):
        unit = "ent-master-site.service"
        self.assertFalse(alerts.service_stopped(unit, "success", "killed", "TERM", self.api))
        self.assertTrue(alerts.service_stopped(unit, "exit-code", "exited", "1", self.api, now=1000))
        chat, text = self.api.messages[0]
        self.assertEqual(chat, 111)
        for part in ("упал сайт", "завершилась с кодом 1", "journalctl -u ent-master-site.service"):
            self.assertIn(part, text)
        for minute in (1, 2, 3):
            self.assertFalse(alerts.service_stopped(unit, "signal", "killed", "KILL", self.api, now=1000 + minute * 60))
        self.assertEqual(len(self.api.messages), 1)
        self.assertTrue(alerts.service_stopped("ent-master-bot.service", "signal", "killed", "KILL", self.api, now=1100))
        self.assertIn("упал Telegram-бот", self.api.messages[-1][1])
        self.assertTrue(alerts.service_stopped(unit, "oom-kill", "", "", self.api, now=1000 + 11 * 60))
        self.assertIn("не хватило памяти", self.api.messages[-1][1])
        self.assertIn("Ещё 3 таких же событий", self.api.messages[-1][1])

    def test_failed_send_is_retried_and_final_failure(self):
        with self.assertLogs("server.alerts", "ERROR"):
            self.assertFalse(alerts.service_stopped("ent-master-site.service", "exit-code", "exited", "1",
                                                    FakeSender(fail=True), now=1000))
        self.assertTrue(alerts.service_stopped("ent-master-site.service", "exit-code", "exited", "1", self.api,
                                               now=1030))
        self.assertTrue(alerts.service_failed("ent-master-bot.service", self.api, now=5000))
        self.assertIn("sudo systemctl restart ent-master-bot.service", self.api.messages[-1][1])

    def test_notify_command_reads_systemd_variables(self):
        env = {"SERVICE_RESULT": "exit-code", "EXIT_CODE": "exited", "EXIT_STATUS": "2"}
        with mock.patch.dict("os.environ", env), mock.patch.object(alerts, "_api", return_value=self.api), \
                mock.patch("logging.basicConfig"):
            self.assertEqual(notify.main(["stopped", "ent-master-site.service"]), 0)
        self.assertIn("завершилась с кодом 2", self.api.messages[0][1])
        with mock.patch("sys.stdout", io.StringIO()), mock.patch("logging.basicConfig"):
            self.assertEqual(notify.main(["что-то"]), 2)

    def test_down_then_recovered(self):
        site = server.create_server("127.0.0.1", 0)
        thread = threading.Thread(target=site.serve_forever, daemon=True)
        thread.start()
        url = f"http://127.0.0.1:{site.server_address[1]}/"
        try:
            self.assertEqual(alerts.healthcheck(url, self.api), "ok")
        finally:
            site.shutdown()
            site.server_close()
            thread.join()
        for _ in range(3):
            self.assertEqual(alerts.healthcheck(url, self.api), "down")
        self.assertEqual(len(self.api.messages), 1)
        self.assertIn("сайт не отвечает", self.api.messages[0][1])
        with mock.patch.object(alerts, "check_site", return_value=""):
            self.assertEqual(alerts.healthcheck(url, self.api), "recovered")
            self.assertEqual(alerts.healthcheck(url, self.api), "ok")
        self.assertIn("снова отвечает", self.api.messages[-1][1])


class DeployFilesTests(unittest.TestCase):
    def test_units_and_scripts(self):
        for unit, command in (("ent-master-site.service", "/opt/ent-master/run.py site"),
                              ("ent-master-bot.service", "/opt/ent-master/run.py bot"),
                              ("ent-master-backup.service", "-m server.backup --telegram")):
            text = (UNITS_DIR / unit).read_text(encoding="utf-8")
            for part in (command, "WorkingDirectory=/opt/ent-master", "User=ent", "NoNewPrivileges=yes",
                         "OnFailure=ent-master-alert@%n.service"):
                self.assertIn(part, text, unit)
        for unit in ("ent-master-site.service", "ent-master-bot.service"):
            self.assertIn("ExecStopPost=/usr/bin/python3 -m server.notify stopped %n",
                          (UNITS_DIR / unit).read_text(encoding="utf-8"))
        self.assertIn("OnCalendar=", (UNITS_DIR / "ent-master-backup.timer").read_text(encoding="utf-8"))
        self.assertIn("OnUnitActiveSec=5min", (UNITS_DIR / "ent-master-health.timer").read_text(encoding="utf-8"))
        caddy = (settings.BASE_DIR / "server" / "Caddyfile").read_text(encoding="utf-8")
        self.assertIn(f"reverse_proxy {settings.HOST}:{settings.PORT}", caddy)
        for script in ("setup.sh", "update.sh"):
            text = (settings.BASE_DIR / "server" / script).read_text(encoding="utf-8")
            self.assertIn("run.py\" seed", text)
            subprocess.run(["bash", "-n", str(settings.BASE_DIR / "server" / script)], check=True)

    def test_makefile_targets(self):
        makefile = (settings.BASE_DIR / "Makefile").read_text(encoding="utf-8")
        for target in ("run:", "share:", "seed:", "test:", "backup:"):
            self.assertIn(target, makefile)


# ── Стиль кода ──

APP_FILES = sorted(path for path in settings.BASE_DIR.glob("apps/*.py"))
CODE_FILES = sorted([*settings.BASE_DIR.glob("apps/**/*.py"), *settings.BASE_DIR.glob("root/*.py"),
                     *settings.BASE_DIR.glob("server/*.py"), settings.BASE_DIR / "run.py",
                     settings.BASE_DIR / "tests.py"])


class CodeStyleTests(unittest.TestCase):
    def test_no_docstrings_and_no_star_imports(self):
        for path in CODE_FILES:
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, (ast.Module, ast.FunctionDef, ast.ClassDef)) and node.body:
                    first = node.body[0]
                    is_doc = isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) \
                        and isinstance(first.value.value, str)
                    self.assertFalse(is_doc, f"{path.name}: docstring в {getattr(node, 'name', 'модуле')}")
                if isinstance(node, ast.ImportFrom):
                    self.assertNotIn("*", [alias.name for alias in node.names], path.name)

    def test_only_section_comments(self):
        import tokenize
        for path in CODE_FILES:
            with path.open(encoding="utf-8") as source:
                for token in tokenize.generate_tokens(source.readline):
                    if token.type == tokenize.COMMENT:
                        self.assertRegex(token.string, r"^# ── .+ ──$", f"{path.name}:{token.start[0]}")

    def test_no_javascript_and_no_inline_styles(self):
        for path in settings.TEMPLATES_DIR.rglob("*.html"):
            html = path.read_text(encoding="utf-8").lower()
            self.assertNotIn("<script", html, path.name)
            self.assertNotIn(" style=", html, path.name)
            self.assertNotIn(" onclick=", html, path.name)

    def test_no_teacher_code_left(self):
        for path in APP_FILES + [settings.BASE_DIR / "run.py", *settings.BASE_DIR.glob("root/*.py"),
                                 *settings.BASE_DIR.glob("server/*.py"), *settings.TEMPLATES_DIR.rglob("*.html")]:
            text = path.read_text(encoding="utf-8").lower()
            for word in ("teacher", "school", "notification", "mailer", "google"):
                self.assertNotIn(word, text, f"{path.name}: {word}")


if __name__ == "__main__":
    unittest.main()
