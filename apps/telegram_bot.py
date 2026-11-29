import json
import logging
import secrets
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from apps import auth, ent, models
from apps.translations import normalize, t, use
from root import settings


logger = logging.getLogger("ent_master.bot")

API_URL = "https://api.telegram.org/bot{token}/{method}"
MESSAGE_LIMIT = 4000
SKIP = "-"
LETTERS = settings.OPTION_LETTERS
STATE_ICONS = {"ok": "✅", "partial": "🟡", "wrong": "❌"}
BOT_COMMANDS = (
    ("start", "Главное меню"),
    ("train", "Тренировка по предмету"),
    ("results", "Мои результаты"),
    ("login", "Ссылка для входа на сайт"),
)


class TelegramError(Exception):
    def __init__(self, description, code=0):
        super().__init__(description)
        self.code = code


# ── Telegram API ──

class TelegramAPI:
    def __init__(self, token, opener=urllib.request.urlopen):
        self.token = token
        self.opener = opener

    def call(self, method, **params):
        request = urllib.request.Request(
            API_URL.format(token=self.token, method=method),
            data=json.dumps(params, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        return self.send(request, int(params.get("timeout", 0)) + 15)

    def send_document(self, chat_id, filename, data, caption=""):
        boundary = secrets.token_hex(16)
        parts = []
        for name, value in (("chat_id", str(chat_id)), ("caption", caption)):
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode("utf-8"))
        safe_name = filename.replace('"', "").replace("\r", "").replace("\n", "")
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="document"; filename="{safe_name}"\r\n'
                     f"Content-Type: application/octet-stream\r\n\r\n".encode("utf-8") + data + b"\r\n")
        parts.append(f"--{boundary}--\r\n".encode("ascii"))
        request = urllib.request.Request(
            API_URL.format(token=self.token, method="sendDocument"), data=b"".join(parts),
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        )
        return self.send(request, 120)

    def send(self, request, timeout):
        try:
            with self.opener(request, timeout=timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            with error:
                try:
                    payload = json.loads(error.read().decode("utf-8"))
                except (ValueError, OSError):
                    raise TelegramError(f"HTTP {error.code}", error.code) from None
        if not isinstance(payload, dict):
            raise TelegramError(t("неожиданный ответ"))
        if not payload.get("ok"):
            raise TelegramError(payload.get("description", t("неизвестная ошибка")), payload.get("error_code", 0))
        return payload.get("result")


# ── Помощники ──

def button(text, data):
    assert len(data.encode("utf-8")) <= 64, data
    return {"text": text, "callback_data": data}


def keyboard(*rows):
    return {"inline_keyboard": [row for row in rows if row]}


def chunks(items, size):
    return [items[index:index + size] for index in range(0, len(items), size)]


def is_public_url(url):
    host = (urlsplit(url).hostname or "").lower()
    return bool(host) and host not in ("localhost", "0.0.0.0", "::1") and not host.startswith("127.")


def fit(text):
    return text if len(text) <= MESSAGE_LIMIT else text[: MESSAGE_LIMIT - 1] + "…"


def menu_keyboard():
    return keyboard([button(t("🔐 Войти на сайт"), "login")],
                    [button(t("🎯 Тренировка"), "train"), button(t("📊 Мои результаты"), "results")])


def option_text(answer, letter):
    index = LETTERS.find(letter)
    if letter and 0 <= index < len(answer.options):
        return f"{letter}) {answer.options[index]}"
    return "—"


def letters_text(answer, letters):
    if not letters:
        return t("нет ответа")
    if answer.qtype == settings.MATCHING:
        lines = [f"  {index + 1}) {left} → {option_text(answer, letters[index] if index < len(letters) else '')}"
                 for index, left in enumerate(answer.left)]
        return "\n" + "\n".join(lines)
    return "; ".join(option_text(answer, letter) for letter in letters)


def question_text(answer, total, progress=""):
    subject = settings.SUBJECTS[answer.subject]
    lines = [
        t("{icon} {subject} · вопрос {n} из {total}", icon=subject.emoji, subject=subject.name,
          n=answer.position, total=total),
        t("{qtype} · {points} б.", qtype=settings.QUESTION_TYPE_NAMES[answer.qtype], points=ent.max_points(answer.qtype)),
        "",
    ]
    if answer.context:
        lines += [answer.context, ""]
    lines += [answer.text, ""]
    if answer.qtype == settings.MATCHING:
        lines.append(t("Строки:"))
        lines += [f"{index + 1}) {left}" for index, left in enumerate(answer.left)]
        lines += ["", t("Варианты:")]
    lines += [f"{letter}) {option}" for letter, option in zip(LETTERS, answer.options)]
    lines.append("")
    if answer.qtype == settings.MATCHING:
        for index in range(len(progress)):
            lines.append(f"✔ {index + 1}) {answer.left[index]} → {progress[index]}")
        if len(progress) < len(answer.left):
            lines.append(t("👉 Выберите букву для строки {n}: {row}", n=len(progress) + 1, row=answer.left[len(progress)]))
    elif answer.qtype == settings.MULTIPLE:
        lines.append(t("👉 Отметьте все верные варианты и нажмите «Готово»."))
    else:
        lines.append(t("👉 Выберите один вариант."))
    return fit("\n".join(lines))


def question_keyboard(attempt_id, answer, state=""):
    letters = LETTERS[: len(answer.options)]
    ids = f"{attempt_id}:{answer.id}"
    skip = [button(t("⏭ Пропустить"), f"a:{ids}:{SKIP}")]
    if answer.qtype == settings.MULTIPLE:
        buttons = [button(f"✅ {letter}" if letter in state else letter,
                          f"t:{ids}:{''.join(sorted(set(state) ^ {letter}))}") for letter in letters]
        return keyboard(*chunks(buttons, 4), [button(t("Готово ✔"), f"a:{ids}:{state or SKIP}")], skip)
    if answer.qtype == settings.MATCHING:
        return keyboard(*chunks([button(letter, f"m:{ids}:{state}{letter}") for letter in letters], 4), skip)
    return keyboard(*chunks([button(letter, f"a:{ids}:{letter}") for letter in letters], 4), skip)


def bot_commands(lang):
    with use(lang):
        return [{"command": command, "description": t(text)} for command, text in BOT_COMMANDS]


def sender_language(sender):
    if "id" in sender:
        user = models.get_user_by_telegram(int(sender["id"]))
        if user is not None:
            return normalize(user.language)
    return "kk" if str(sender.get("language_code", "")).startswith("kk") else "ru"


# ── Бот ──

class Bot:
    def __init__(self, api):
        self.api = api

    def send(self, chat_id, text, markup=None):
        params = {"chat_id": chat_id, "text": fit(text), "link_preview_options": {"is_disabled": True}}
        if markup is not None:
            params["reply_markup"] = markup
        self.api.call("sendMessage", **params)

    def quiet_call(self, method, **params):
        try:
            self.api.call(method, **params)
        except TelegramError as error:
            logger.info("Не удалось изменить сообщение: %s", error)

    def handle_update(self, update):
        event = update.get("message") or update.get("callback_query") or {}
        with use(sender_language(event.get("from") or {})):
            if "message" in update:
                self.on_message(update["message"])
            elif "callback_query" in update:
                self.on_callback(update["callback_query"])

    def on_message(self, message):
        chat = message.get("chat") or {}
        sender = message.get("from") or {}
        if chat.get("type") != "private" or "id" not in sender:
            return
        words = (message.get("text") or "").strip().split(maxsplit=1)
        command = words[0].split("@", 1)[0].lower() if words else ""
        actions = {"/login": self.send_login, "/train": self.send_subjects, "/results": self.send_results}
        actions.get(command, self.send_menu)(chat["id"], sender)

    def on_callback(self, query):
        sender = query.get("from") or {}
        message = query.get("message") or {}
        chat_id = (message.get("chat") or {}).get("id")
        notice = ""
        try:
            if chat_id is not None and "id" in sender:
                notice = self.dispatch(chat_id, message.get("message_id"), sender, query.get("data") or "")
        finally:
            self.quiet_call("answerCallbackQuery", callback_query_id=query.get("id"), text=notice or "")

    def dispatch(self, chat_id, message_id, sender, data):
        action, _, rest = data.partition(":")
        simple = {"menu": self.send_menu, "login": self.send_login, "train": self.send_subjects,
                  "results": self.send_results}
        if action in simple:
            simple[action](chat_id, sender)
            return ""
        user = models.get_user_by_telegram(int(sender["id"]))
        if user is None:
            return t("Сначала войдите на сайт")
        if action == "subj":
            return self.start_practice(chat_id, user, rest)
        parts = rest.split(":")
        if not parts[0].isdigit():
            return t("Кнопка устарела")
        attempt = models.get_attempt(int(parts[0]), user.id)
        if attempt is None or attempt.mode != ent.PRACTICE:
            return t("Эта тренировка не найдена")
        if action == "next":
            return self.send_next(chat_id, attempt)
        if action == "fin":
            return self.finish(chat_id, attempt)
        if attempt.is_finished:
            return t("Тренировка уже завершена")
        if len(parts) != 3 or not parts[1].isdigit():
            return t("Кнопка устарела")
        return self.on_answer_button(chat_id, message_id, attempt, action, int(parts[1]), parts[2])

    def on_answer_button(self, chat_id, message_id, attempt, action, answer_id, state):
        answers = models.get_answers(attempt.id)
        answer = next((item for item in answers if item.id == answer_id), None)
        if answer is None:
            return t("Кнопка устарела")
        if answer.checked:
            return t("Вы уже ответили на этот вопрос")
        if any(letter not in LETTERS[: len(answer.options)] for letter in state.replace(SKIP, "")):
            return t("Кнопка устарела")
        if action == "t" and answer.qtype == settings.MULTIPLE:
            self.quiet_call("editMessageReplyMarkup", chat_id=chat_id, message_id=message_id,
                            reply_markup=question_keyboard(attempt.id, answer, state))
            return ""
        if action == "m" and answer.qtype == settings.MATCHING:
            if len(state) < len(answer.left):
                self.quiet_call("editMessageText", chat_id=chat_id, message_id=message_id,
                                text=question_text(answer, len(answers), state),
                                reply_markup=question_keyboard(attempt.id, answer, state))
                return ""
            return self.answer(chat_id, message_id, attempt, answer, state[: len(answer.left)])
        if action == "a":
            return self.answer(chat_id, message_id, attempt, answer, state)
        return t("Кнопка устарела")

    def need_login(self, chat_id):
        self.send(chat_id, t("Чтобы тренироваться и сохранять результаты, войдите на сайт через бота — "
                             "это одна ссылка. Тренировки в боте и на сайте будут в одном аккаунте."),
                  keyboard([button(t("🔐 Войти на сайт"), "login")]))

    def send_menu(self, chat_id, sender):
        user = models.get_user_by_telegram(int(sender["id"]))
        if user is not None:
            status = t("✅ Аккаунт привязан: {name}. Результаты сохраняются на сайте.", name=user.name)
        else:
            status = t("Чтобы результаты сохранялись, нажмите «Войти на сайт».")
        text = t("👋 Привет, {name}! Я бот ENT MASTER — помогаю готовиться к ЕНТ.\n\n"
                 "🎯 Тренировка — 10 вопросов по предмету: отвечаете кнопками и сразу видите "
                 "правильный ответ с объяснением.\n"
                 "📊 Мои результаты — последние попытки и лучший балл.", name=sender.get("first_name") or t("друг"))
        self.send(chat_id, text + "\n\n" + status, menu_keyboard())

    def send_login(self, chat_id, sender):
        name = " ".join(filter(None, (sender.get("first_name"), sender.get("last_name"))))
        url = auth.telegram_login_url(int(sender["id"]), name)
        markup = keyboard([{"text": t("🌐 Открыть сайт"), "url": url}]) if is_public_url(url) else None
        self.send(chat_id, t("🔐 Ссылка для входа на сайт (одноразовая, действует {minutes} минут):",
                             minutes=settings.TELEGRAM_LOGIN_TOKEN_MINUTES) + f"\n\n{url}\n\n"
                  + t("Если аккаунта ещё нет — сайт создаст его в один клик. "
                      "Если есть — привяжите его по логину и паролю. Никому не пересылайте эту ссылку."), markup)

    def send_subjects(self, chat_id, sender):
        user = models.get_user_by_telegram(int(sender["id"]))
        if user is None:
            self.need_login(chat_id)
            return
        rows = []
        current = models.get_in_progress_attempt(user.id, ent.PRACTICE)
        if current is not None:
            answers = models.get_answers(current.id)
            rows.append([button(t("▶️ Продолжить: {subject} ({done}/{total})",
                                  subject=settings.SUBJECTS[current.subjects[0]].name,
                                  done=sum(1 for answer in answers if answer.checked), total=len(answers)),
                                f"next:{current.id}")])
        counts = models.question_counts(user.language)
        buttons = [button(f"{subject.emoji} {subject.name}", f"subj:{subject.code}")
                   for subject in settings.SUBJECTS.values()
                   if any(counts.get((subject.code, qtype)) for qtype in settings.QUESTION_TYPES)]
        rows += chunks(buttons, 2)
        self.send(chat_id, t("🎯 Выберите предмет — {n} случайных вопросов. "
                             "После каждого ответа покажу правильный ответ и объяснение.",
                             n=settings.PRACTICE_QUESTION_COUNT), keyboard(*rows))

    def start_practice(self, chat_id, user, subject_code):
        try:
            attempt_id = ent.build_practice(user.id, subject_code)
        except ent.TestBuildError as error:
            return str(error)[:190]
        return self.send_next(chat_id, models.get_attempt(attempt_id, user.id))

    def send_next(self, chat_id, attempt):
        answers = models.get_answers(attempt.id)
        current = next((answer for answer in answers if not answer.checked), None)
        if attempt.is_finished or current is None:
            return self.finish(chat_id, attempt)
        self.send(chat_id, question_text(current, len(answers)), question_keyboard(attempt.id, current))
        return ""

    def answer(self, chat_id, message_id, attempt, answer, state):
        if state == SKIP or not state:
            form = {}
        elif answer.qtype == settings.MATCHING:
            form = {f"q{answer.id}_{index}": [letter] for index, letter in enumerate(state)}
        else:
            form = {f"q{answer.id}": list(state)}
        if not ent.check_practice_answer(attempt, answer, form):
            return t("Вы уже ответили на этот вопрос")
        self.quiet_call("editMessageReplyMarkup", chat_id=chat_id, message_id=message_id,
                        reply_markup={"inline_keyboard": []})
        answers = models.get_answers(attempt.id)
        checked = next(item for item in answers if item.id == answer.id)
        self.send(chat_id, verdict_text(checked), next_keyboard(attempt.id, any(not a.checked for a in answers)))
        return ""

    def finish(self, chat_id, attempt):
        if not attempt.is_finished:
            ent.finish_attempt(attempt)
        finished = models.get_attempt(attempt.id, attempt.user_id)
        subject = settings.SUBJECTS[finished.subjects[0]]
        marks = "".join(STATE_ICONS[ent.answer_state(answer)] if answer.chosen else "⏭"
                        for answer in models.get_answers(finished.id))
        self.send(
            chat_id,
            t("🏁 Тренировка завершена: {icon} {subject}", icon=subject.emoji, subject=subject.name) + "\n\n"
            + t("Результат: {score} из {max} баллов ({percent}%)", score=finished.score, max=finished.max_score,
                percent=ent.percent(finished.score, finished.max_score)) + f"\n{marks}\n\n"
            + t("Полный разбор на сайте: {url}", url=f"{settings.SITE_URL}/result/{finished.id}"),
            keyboard([button(t("🔁 Ещё 10 вопросов"), f"subj:{subject.code}")],
                     [button(t("🎯 Другой предмет"), "train"), button(t("📊 Мои результаты"), "results")]),
        )
        return ""

    def send_results(self, chat_id, sender):
        user = models.get_user_by_telegram(int(sender["id"]))
        if user is None:
            self.need_login(chat_id)
            return
        self.send(chat_id, results_text(user),
                  keyboard([button(t("🎯 Тренировка"), "train"), button(t("🏠 Меню"), "menu")]))


def verdict_text(answer):
    state = ent.answer_state(answer)
    maximum = ent.max_points(answer.qtype)
    if not answer.chosen:
        verdict = t("⏭ Пропущено · 0 из {max} б.", max=maximum)
    elif state == "ok":
        verdict = t("✅ Верно! +{points} из {max} б.", points=answer.points, max=maximum)
    elif state == "partial":
        verdict = t("🟡 Почти: одна ошибка · {points} из {max} б.", points=answer.points, max=maximum)
    else:
        verdict = t("❌ Неверно · 0 из {max} б.", max=maximum)
    lines = [verdict, ""]
    if state == "ok":
        lines.append(t("Ответ: {a}", a=letters_text(answer, answer.correct)))
    else:
        if answer.chosen:
            lines.append(t("Ваш ответ: {a}", a=letters_text(answer, answer.chosen)))
        lines.append(t("Правильный ответ: {a}", a=letters_text(answer, answer.correct)))
    if answer.explanation:
        lines += ["", t("💡 Почему так: {e}", e=answer.explanation)]
    return "\n".join(lines)


def next_keyboard(attempt_id, remaining):
    if remaining:
        return keyboard([button(t("Следующий вопрос ➡️"), f"next:{attempt_id}")],
                        [button(t("🏁 Закончить"), f"fin:{attempt_id}")])
    return keyboard([button(t("🏁 Посмотреть итог"), f"fin:{attempt_id}")])


def results_text(user):
    attempts = models.get_finished_attempts(user.id)
    mocks = [attempt for attempt in attempts if attempt.mode == ent.MOCK]
    practices = [attempt for attempt in attempts if attempt.mode == ent.PRACTICE and attempt.max_score]
    best = max((attempt.score for attempt in mocks), default=None)
    lines = [t("📊 Результаты: {name}", name=user.name), ""]
    if best is not None:
        lines.append(t("🏆 Лучший пробный ЕНТ: {best} из {max}", best=best, max=settings.MOCK_MAX_SCORE))
    else:
        lines.append(t("🏆 Пробный ЕНТ ещё не проходили — он доступен на сайте."))
    if practices:
        percents = [ent.percent(attempt.score, attempt.max_score) for attempt in practices]
        lines.append(t("🎯 Тренировок: {n} · средний результат {avg}% · лучший {best}%",
                       n=len(practices), avg=round(sum(percents) / len(percents)), best=max(percents)))
    if attempts:
        lines += ["", t("Последние попытки:")]
        for attempt in attempts[:5]:
            when = time.strftime("%d.%m %H:%M", time.localtime(attempt.finished_at or 0))
            if attempt.mode == ent.MOCK:
                what = t("Пробный ЕНТ")
            else:
                subject = settings.SUBJECTS[attempt.subjects[0]]
                what = f"{subject.emoji} {subject.name}"
            lines.append(f"• {when} · {what} — {attempt.score}/{attempt.max_score} "
                         f"({ent.percent(attempt.score, attempt.max_score)}%)")
    else:
        lines += ["", t("Пока нет завершённых попыток. Начните с тренировки!")]
    lines += ["", t("Подробно: {url}", url=f"{settings.SITE_URL}/history")]
    return "\n".join(lines)


# ── Запуск ──

def run_polling(api, max_cycles=None, sleep=time.sleep):
    bot = Bot(api)
    offset = None
    delay = 1.0
    cycles = 0
    while max_cycles is None or cycles < max_cycles:
        cycles += 1
        params = {"timeout": settings.TELEGRAM_POLL_TIMEOUT, "allowed_updates": ["message", "callback_query"]}
        if offset is not None:
            params["offset"] = offset
        try:
            updates = api.call("getUpdates", **params)
        except TelegramError as error:
            if error.code == 401:
                raise
            logger.warning("Telegram вернул ошибку: %s. Повтор через %.0f с.", error, delay)
            sleep(delay)
            delay = min(delay * 2, 30)
            continue
        except (urllib.error.URLError, OSError, ValueError) as error:
            logger.warning("Нет связи с Telegram (%s). Повтор через %.0f с.", type(error).__name__, delay)
            sleep(delay)
            delay = min(delay * 2, 30)
            continue
        delay = 1.0
        for update in updates or []:
            offset = int(update["update_id"]) + 1
            try:
                bot.handle_update(update)
            except Exception:
                logger.exception("Ошибка при обработке обновления %s", update.get("update_id"))


def serve():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if not settings.TELEGRAM_BOT_TOKEN:
        print("Нет токена бота. Создайте файл .env в папке проекта (образец — .env.example):\n"
              "    TELEGRAM_BOT_TOKEN=123456789:ABC...\n"
              "Токен выдаёт @BotFather в Telegram (команда /newbot).")
        return 1
    models.init_db()
    if not models.question_counts():
        logger.warning("Банк вопросов пуст. Загрузите вопросы командой: make seed")
    api = TelegramAPI(settings.TELEGRAM_BOT_TOKEN)
    try:
        me = api.call("getMe")
        api.call("setMyCommands", commands=bot_commands("ru"))
        api.call("setMyCommands", commands=bot_commands("kk"), language_code="kk")
        logger.info("Бот @%s запущен. Ссылки входа ведут на %s (остановить: Ctrl+C)", me.get("username"),
                    settings.SITE_URL)
        run_polling(api)
    except KeyboardInterrupt:
        logger.info("Бот остановлен.")
    except TelegramError as error:
        print(f"Telegram отклонил запрос (проверьте токен в .env): {error}")
        return 1
    except OSError as error:
        print(f"Нет связи с Telegram: {error}")
        return 1
    return 0
