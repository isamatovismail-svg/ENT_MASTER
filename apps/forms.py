import re
from dataclasses import dataclass
from datetime import date
from urllib.parse import urlsplit

from apps import auth, models, topics
from apps.translations import LANGUAGES, Translated, normalize, t
from root import settings


EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")
PHONE_LIKE_RE = re.compile(r"^\+?[\d\s\-()]+$")
PHONE_ERROR = ("Номер телефона указан неверно: после кода страны (+7 или 8) должно быть 10 цифр. "
               "Пример: +7 705 123 45 67")
DEMO_ADMIN_BLOCKED = ("Демо-администратор не может войти, пока сайт открыт через интернет "
                      "(режим показа). Войдите как демо-ученик.")
LEFT_ROWS = 6
TEXT_MAX_LENGTH = 4000
OPTION_MAX_LENGTH = 500
TITLE_MAX_LENGTH = 120
LINK_MAX_LENGTH = 500
QUESTION_LANGUAGES = Translated({"ru": "Русский", "kk": "Казахский"})
IMAGE_SIGNATURES = (
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"GIF87a", "image/gif"),
    (b"GIF89a", "image/gif"),
)


class ValidationError(Exception):
    pass


# ── Помощники ──

def clean_text(value):
    return " ".join(value.split())


def normalize_phone(raw):
    value = raw.strip()
    if not PHONE_LIKE_RE.match(value) or "+" in value[1:]:
        raise ValidationError(t(PHONE_ERROR))
    digits = re.sub(r"\D", "", value)
    if value.startswith("+"):
        if not digits.startswith("7"):
            raise ValidationError(t(PHONE_ERROR))
        digits = digits[1:]
    elif len(digits) == 11 and digits[0] in "78":
        digits = digits[1:]
    if len(digits) != 10:
        raise ValidationError(t(PHONE_ERROR))
    return "+7" + digits


def normalize_login(raw):
    value = raw.strip()
    if "@" in value:
        return value.lower()
    if PHONE_LIKE_RE.match(value):
        try:
            return normalize_phone(value)
        except ValidationError:
            return re.sub(r"[\s\-()]", "", value)
    return value


def check_new_password(password, password2):
    if len(password) < settings.PASSWORD_MIN_LENGTH:
        raise ValidationError(t("Пароль должен быть не короче {n} символов.", n=settings.PASSWORD_MIN_LENGTH))
    if password != password2:
        raise ValidationError(t("Пароли не совпадают."))


def image_type(data):
    for signature, mime in IMAGE_SIGNATURES:
        if data.startswith(signature):
            return mime
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


# ── Основа форм ──

class Form:
    fields = ()

    def __init__(self, request=None, **initial):
        self.data = {name: request.post(name) for name in self.fields} if request else {}
        self.data.update(initial)
        self.cleaned_data = {}
        self.errors = []

    def is_valid(self):
        self.errors = []
        self.cleaned_data = dict(self.data)
        for name in self.fields:
            method = getattr(self, f"clean_{name}", None)
            if method is None:
                continue
            try:
                self.cleaned_data[name] = method(self.data.get(name, ""))
            except ValidationError as error:
                self.errors.append(str(error))
        if not self.errors:
            try:
                self.clean()
            except ValidationError as error:
                self.errors.append(str(error))
        return not self.errors

    def clean(self):
        pass


# ── Регистрация и вход ──

class RegisterForm(Form):
    fields = ("name", "login", "password", "password2", "language")

    def clean_name(self, value):
        name = clean_text(value)
        if len(name) < 2:
            raise ValidationError(t("Введите имя (не короче 2 символов)."))
        if len(name) > settings.NAME_MAX_LENGTH:
            raise ValidationError(t("Имя слишком длинное (максимум {n} символов).", n=settings.NAME_MAX_LENGTH))
        return name

    def clean_login(self, value):
        value = value.strip()
        if not value:
            raise ValidationError(t("Введите телефон или почту."))
        if "@" in value:
            login = value.lower()
            if not EMAIL_RE.match(login) or len(login) > 254:
                raise ValidationError(t("Почта указана неверно. Пример: aru@mail.kz"))
        else:
            login = normalize_phone(value)
        if models.login_taken(login):
            raise ValidationError(t("Этот телефон или почта уже зарегистрированы. Войдите в аккаунт."))
        return login

    def clean_language(self, value):
        return normalize(value)

    def clean(self):
        check_new_password(self.data.get("password", ""), self.data.get("password2", ""))

    def save(self):
        data = self.cleaned_data
        return models.create_user(data["name"], data["login"], data["password"], data["language"])


class LoginForm(Form):
    fields = ("login", "password")

    def __init__(self, request=None, **initial):
        super().__init__(request, **initial)
        self.user = None
        self.locked = False

    def clean_login(self, value):
        if not value.strip():
            raise ValidationError(t("Введите телефон (или почту) и пароль."))
        return normalize_login(value)

    def clean(self):
        login, password = self.cleaned_data["login"], self.data.get("password", "")
        if not password:
            raise ValidationError(t("Введите телефон (или почту) и пароль."))
        wait = auth.login_wait_minutes(login)
        if wait:
            self.locked = True
            raise ValidationError(t("Слишком много неудачных попыток входа. Попробуйте снова через {n} мин.", n=wait))
        user = auth.authenticate(login, password)
        auth.note_login(login, user is not None)
        if user is None:
            raise ValidationError(t("Неверный телефон/почта или пароль."))
        if auth.is_blocked_demo_admin(user):
            raise ValidationError(t(DEMO_ADMIN_BLOCKED))
        self.user = user


class PasswordForm(Form):
    fields = ("password", "password2")

    def clean(self):
        check_new_password(self.data.get("password", ""), self.data.get("password2", ""))


class LanguageForm(Form):
    fields = ("language",)

    def clean_language(self, value):
        if value not in LANGUAGES:
            raise ValidationError(t("Выберите язык из списка."))
        return value


# ── Вопросы банка ──

def validate_question(question, subject=None):
    errors = []
    topic = question.get("topic", "")
    if not isinstance(topic, str):
        errors.append(t("topic должен быть строкой — номером темы («05»)"))
    elif topic and subject is not None and topics.get_topic(subject, topic) is None:
        errors.append(t("неизвестная тема «{topic}» для предмета {subject}", topic=topic, subject=subject))
    qtype = question.get("type")
    text = question.get("text")
    options = question.get("options")
    correct = question.get("correct")
    explanation = question.get("explanation")
    if qtype not in settings.QUESTION_TYPES:
        return [t("неизвестный тип «{qtype}»", qtype=qtype)]
    if not isinstance(text, str) or not text.strip():
        errors.append(t("пустой текст вопроса"))
    if not isinstance(explanation, str) or not explanation.strip():
        errors.append(t("нет объяснения explanation (почему ответ правильный)"))
    if not isinstance(options, list) or not all(isinstance(o, str) and o.strip() for o in options):
        return errors + [t("options должен быть списком непустых строк")]
    if not 2 <= len(options) <= len(settings.OPTION_LETTERS):
        errors.append(t("вариантов должно быть от {a} до {b}", a=2, b=len(settings.OPTION_LETTERS)))
    if len(set(options)) != len(options):
        errors.append(t("варианты ответов повторяются"))
    if not isinstance(correct, list) or not correct:
        return errors + [t("correct должен быть непустым списком букв")]
    letters = settings.OPTION_LETTERS[: len(options)]
    if any(letter not in letters for letter in correct):
        errors.append(t("в correct есть буква вне диапазона {a}–{b}", a=letters[0], b=letters[-1]))
    if qtype in (settings.SINGLE, settings.CONTEXT) and len(correct) != 1:
        errors.append(t("у задания с одним ответом должна быть ровно одна правильная буква"))
    if qtype == settings.CONTEXT and not str(question.get("context", "")).strip():
        errors.append(t("у задания по контексту нет текста context"))
    if qtype == settings.MULTIPLE and len(set(correct)) != len(correct):
        errors.append(t("в correct повторяются буквы"))
    if qtype == settings.MATCHING:
        left = question.get("left")
        if not isinstance(left, list) or len(left) < 2:
            errors.append(t("у соответствия должен быть список left минимум из 2 строк"))
        elif not all(isinstance(item, str) and item.strip() for item in left):
            errors.append(t("строки left должны быть непустыми"))
        elif len(left) != len(correct):
            errors.append(t("длина correct должна совпадать с числом строк left"))
    return errors


def trim_empty_tail(values):
    values = list(values)
    while values and not values[-1]:
        values.pop()
    return values


class QuestionForm:
    def __init__(self, subject="", qtype=settings.SINGLE, language="ru"):
        self.subject = subject
        self.qtype = qtype
        self.language = language
        self.topic = ""
        self.context = ""
        self.text = ""
        self.explanation = ""
        self.options = [""] * len(settings.OPTION_LETTERS)
        self.correct = set()
        self.left = [""] * LEFT_ROWS
        self.match = [""] * LEFT_ROWS
        self.errors = []
        self.question = None

    @classmethod
    def from_request(cls, request):
        qtype = request.post("type")
        language = request.post("language")
        form = cls(request.post("subject"), qtype if qtype in settings.QUESTION_TYPES else settings.SINGLE,
                   language if language in QUESTION_LANGUAGES else "ru")
        letters = settings.OPTION_LETTERS
        form.topic = request.post("topic")
        form.context = request.post("context").strip()
        form.text = request.post("text").strip()
        form.explanation = request.post("explanation").strip()
        form.options = [request.post(f"opt_{letter}").strip() for letter in letters]
        form.correct = {value for value in request.form.get("correct", []) if value in letters}
        form.left = [request.post(f"left_{index}").strip() for index in range(LEFT_ROWS)]
        form.match = [value if value in letters else "" for value in
                      (request.post(f"match_{index}") for index in range(LEFT_ROWS))]
        return form

    @classmethod
    def from_question(cls, question, qtype):
        form = cls(question.subject, qtype, question.language if question.language in QUESTION_LANGUAGES else "ru")
        form.topic, form.context, form.text = question.topic, question.context, question.text
        form.explanation = question.explanation
        for index, option in enumerate(question.options[: len(form.options)]):
            form.options[index] = option
        if qtype == settings.MATCHING and question.qtype == settings.MATCHING:
            for index, (left, letter) in enumerate(list(zip(question.left, question.correct))[:LEFT_ROWS]):
                form.left[index], form.match[index] = left, letter
        elif qtype != settings.MATCHING and question.qtype != settings.MATCHING:
            form.correct = set(question.correct)
        return form

    def is_valid(self, question_id=0):
        errors = []
        if self.subject not in settings.SUBJECTS:
            errors.append(t("Выберите предмет."))
        elif topics.get_topic(self.subject, self.topic) is None:
            errors.append(t("Выберите тему спецификации НЦТ из тем выбранного предмета."))
        for label, value in ((t("Текст вопроса"), self.text), (t("Контекст"), self.context),
                             (t("Объяснение"), self.explanation)):
            if len(value) > TEXT_MAX_LENGTH:
                errors.append(t("{name}: не длиннее {limit} символов.", name=label, limit=TEXT_MAX_LENGTH))
        if any(len(item) > OPTION_MAX_LENGTH for item in self.options + self.left):
            errors.append(t("Варианты и строки — не длиннее {n} символов.", n=OPTION_MAX_LENGTH))
        options = trim_empty_tail(self.options)
        if "" in options:
            errors.append(t("Варианты ответа заполняйте подряд: A, B, C… без пропусков."))
        left, correct = self.answer_key(options, errors)
        data = {"type": self.qtype, "text": self.text, "options": options, "left": left, "correct": correct,
                "context": self.context if self.qtype == settings.CONTEXT else "", "explanation": self.explanation}
        if not errors:
            errors += [problem[:1].upper() + problem[1:] + "." for problem in validate_question(data)]
        self.errors = errors
        if errors:
            return False
        self.question = models.Question(
            question_id, self.subject, self.qtype, data["text"], data["context"], options, left, correct,
            self.explanation, self.topic, settings.question_language(self.subject, self.language),
        )
        return True

    def answer_key(self, options, errors):
        if self.qtype != settings.MATCHING:
            correct = sorted(letter for letter in self.correct if letter in settings.OPTION_LETTERS[: len(options)])
            if not correct:
                errors.append(t("Отметьте правильный ответ."))
            return [], correct
        rows = list(zip(self.left, self.match))
        while rows and not rows[-1][0] and not rows[-1][1]:
            rows.pop()
        left = [row[0] for row in rows]
        correct = [row[1] for row in rows]
        if any(not item for item in left):
            errors.append(t("Строки соответствия заполняйте подряд, без пропусков."))
        if any(not letter for letter in correct):
            errors.append(t("Для каждой строки соответствия выберите правильную букву."))
        return left, correct

    def option_rows(self):
        return [{"letter": letter, "value": self.options[index], "checked": letter in self.correct,
                 "hint": t("обязательно") if index < 2 else t("необязательно")} for index, letter in enumerate(settings.OPTION_LETTERS)]

    def left_rows(self):
        return [{"number": index + 1, "index": index, "value": self.left[index], "match": self.match[index],
                 "hint": t("обязательно") if index < 2 else t("необязательно")} for index in range(LEFT_ROWS)]


# ── Рекламный баннер ──

@dataclass
class BannerForm:
    title: str = ""
    link_url: str = ""
    placements: str = ""
    starts_on: str = ""
    ends_on: str = ""
    active: bool = True
    image: bytes = b""
    image_type: str = ""

    @classmethod
    def from_request(cls, request):
        upload = request.files.get("image")
        chosen = [code for code in settings.BANNER_PLACEMENTS if code in request.form.get("placements", [])]
        return cls(clean_text(request.post("title")), request.post("link_url").strip(), ",".join(chosen),
                   request.post("starts_on"), request.post("ends_on"), request.post("active") == "1",
                   upload.data if upload else b"")

    def validate(self, image_required):
        errors = []
        if not self.title:
            errors.append(t("Введите название баннера (оно же подпись к картинке)."))
        elif len(self.title) > TITLE_MAX_LENGTH:
            errors.append(t("Название — не длиннее {n} символов.", n=TITLE_MAX_LENGTH))
        parts = urlsplit(self.link_url)
        if parts.scheme not in ("http", "https") or not parts.netloc or len(self.link_url) > LINK_MAX_LENGTH:
            errors.append(t("Ссылка должна начинаться с https:// или http:// и вести на сайт рекламодателя."))
        if not self.placements:
            errors.append(t("Отметьте хотя бы одно место показа."))
        try:
            if date.fromisoformat(self.ends_on) < date.fromisoformat(self.starts_on):
                errors.append(t("Дата окончания не может быть раньше даты начала."))
        except ValueError:
            errors.append(t("Укажите даты начала и окончания показа."))
        if self.image:
            if len(self.image) > settings.BANNER_MAX_BYTES:
                errors.append(t("Картинка больше {n} МБ — уменьшите её.", n=settings.BANNER_MAX_BYTES // 1_000_000))
            self.image_type = image_type(self.image) or ""
            if not self.image_type:
                errors.append(t("Картинка должна быть в формате PNG, JPEG, GIF или WebP."))
        elif image_required:
            errors.append(t("Загрузите картинку баннера."))
        return errors
