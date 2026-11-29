import math
import random
import time
from dataclasses import dataclass

from apps import models, topics
from apps.translations import t
from root import settings


MOCK = "mock"
PRACTICE = "practice"
WEAK_TOPIC_PERCENT = 60
MIN_TOPIC_QUESTIONS = 3


class TestBuildError(Exception):
    pass


@dataclass
class SubjectScore:
    code: str
    name: str
    score: int
    max_score: int
    answered: int
    total: int


@dataclass
class Strength:
    subject: str
    name: str
    percent: int
    questions: int
    topic: str = ""


# ── Помощники ──

def max_points(qtype):
    return settings.QUESTION_POINTS[qtype]


def percent(score, maximum):
    return round(score * 100 / maximum) if maximum else 0


def shuffled(items):
    result = list(items)
    random.shuffle(result)
    return result


def two_point_score(mistakes):
    return {0: 2, 1: 1}.get(mistakes, 0)


# ── Баллы ──

def score_answer(qtype, correct, chosen):
    if not chosen:
        return 0
    if qtype in (settings.SINGLE, settings.CONTEXT):
        return 1 if chosen == correct else 0
    if qtype == settings.MULTIPLE:
        return two_point_score(len(set(chosen) ^ set(correct)))
    if qtype == settings.MATCHING:
        mistakes = sum(1 for index, letter in enumerate(correct) if index >= len(chosen) or chosen[index] != letter)
        return two_point_score(mistakes)
    return 0


def answer_state(answer):
    if answer.points >= max_points(answer.qtype):
        return "ok"
    if answer.points > 0:
        return "partial"
    return "wrong"


def field_name(answer):
    return f"q{answer.id}"


def parse_answer(answer, form):
    letters = settings.OPTION_LETTERS[: len(answer.options)]
    name = field_name(answer)
    if answer.qtype in (settings.SINGLE, settings.CONTEXT):
        value = form.get(name, [""])[0]
        return [value] if value and value in letters else None
    if answer.qtype == settings.MULTIPLE:
        chosen = sorted({value for value in form.get(name, []) if value and value in letters})
        return chosen or None
    rows = []
    for index in range(len(answer.left)):
        value = form.get(f"{name}_{index}", [""])[0]
        rows.append(value if value and value in letters else "")
    return rows if any(rows) else None


def parse_section(answers, form):
    return {answer.id: parse_answer(answer, form) for answer in answers}


# ── Сборка теста ──

def available(subject_code, counts):
    subject = settings.SUBJECTS[subject_code]
    return sum(min(counts.get((subject_code, qtype), 0), need) for qtype, need in subject.quota)


def mock_subjects(pair_index):
    if not 0 <= pair_index < len(settings.PROFILE_PAIRS):
        raise TestBuildError(t("Такой пары профильных предметов нет."))
    return list(settings.COMPULSORY_CODES) + list(settings.PROFILE_PAIRS[pair_index])


def mock_duration_minutes(question_count):
    minutes = settings.MOCK_DURATION_MINUTES * question_count / settings.MOCK_TOTAL_QUESTIONS
    return min(settings.MOCK_DURATION_MINUTES, math.ceil(minutes))


def pair_question_count(pair_index, counts):
    return sum(available(code, counts) for code in mock_subjects(pair_index))


def with_option_order(found, subject):
    return [(question_id, subject, shuffled(range(option_count))) for question_id, _, option_count in shuffled(found)]


def build_mock(user_id, pair_index, now=None):
    now = time.time() if now is None else now
    subjects = mock_subjects(pair_index)
    language = models.get_language(user_id)
    if pair_index not in settings.pairs_for(language):
        raise TestBuildError(t("Эта пара профильных предметов недоступна для вашего языка обучения."))
    chosen, shortage, max_score = [], [], 0
    for code in subjects:
        found_for_subject = []
        for qtype, need in settings.SUBJECTS[code].quota:
            found = models.random_questions(code, qtype, need, user_id, language)
            found_for_subject += found
            max_score += len(found) * max_points(qtype)
            if len(found) < need:
                shortage.append({"subject": code, "type": qtype, "have": len(found), "need": need})
        chosen += with_option_order(found_for_subject, code)
    if not chosen:
        raise TestBuildError(t("В банке пока нет вопросов. Запустите make seed."))
    deadline = now + mock_duration_minutes(len(chosen)) * 60
    return models.create_attempt(user_id, MOCK, subjects, now, deadline, max_score, shortage, chosen)


def build_practice(user_id, subject_code, now=None):
    if subject_code not in settings.SUBJECTS:
        raise TestBuildError(t("Такого предмета нет."))
    now = time.time() if now is None else now
    found = models.random_questions(subject_code, None, settings.PRACTICE_QUESTION_COUNT, user_id,
                                    models.get_language(user_id))
    if not found:
        raise TestBuildError(t("По этому предмету пока нет вопросов в банке."))
    max_score = sum(max_points(qtype) for _, qtype, _ in found)
    return models.create_attempt(user_id, PRACTICE, [subject_code], now, None, max_score, [],
                                 with_option_order(found, subject_code))


# ── Ход теста ──

def check_practice_answer(attempt, answer, form):
    chosen = parse_answer(answer, form)
    return models.check_answer(attempt.id, answer.id, chosen, score_answer(answer.qtype, answer.correct, chosen))


def is_expired(attempt, now=None):
    now = time.time() if now is None else now
    return not attempt.is_finished and attempt.deadline is not None and now >= attempt.deadline


def total_seconds(attempt):
    return max(0, int(attempt.deadline - attempt.started_at)) if attempt.deadline else 0


def remaining_seconds(attempt, now=None):
    if attempt.deadline is None:
        return 0
    now = time.time() if now is None else now
    return max(0, int(attempt.deadline - now))


def finish_attempt(attempt, now=None):
    now = time.time() if now is None else now
    finished_at = min(now, attempt.deadline) if attempt.deadline is not None else now
    points = {answer.id: score_answer(answer.qtype, answer.correct, answer.chosen)
              for answer in models.get_answers(attempt.id)}
    models.complete_attempt(attempt.id, points, sum(points.values()), finished_at)


def finish_expired_attempts(user_id, now=None):
    now = time.time() if now is None else now
    for attempt in models.get_expired_attempts(user_id, now):
        finish_attempt(attempt, now)


# ── Итоги ──

def subject_scores(attempt, answers):
    result = []
    for code in attempt.subjects:
        items = [answer for answer in answers if answer.subject == code]
        result.append(SubjectScore(
            code, settings.SUBJECTS[code].name, sum(answer.points for answer in items),
            sum(max_points(answer.qtype) for answer in items), sum(1 for answer in items if answer.chosen), len(items),
        ))
    return result


def add_up(rows, key):
    points, maximum, count = {}, {}, {}
    for row in rows:
        if row["subject"] not in settings.SUBJECTS or row["qtype"] not in settings.QUESTION_POINTS:
            continue
        name = key(row)
        points[name] = points.get(name, 0) + (row["points"] or 0)
        maximum[name] = maximum.get(name, 0) + row["n"] * max_points(row["qtype"])
        count[name] = count.get(name, 0) + row["n"]
    return points, maximum, count


def subject_strengths(user_id):
    points, maximum, count = add_up(models.subject_results(user_id), lambda row: row["subject"])
    result = [Strength(code, settings.SUBJECTS[code].name, percent(points[code], maximum[code]), count[code])
              for code in points]
    result.sort(key=lambda item: (-item.percent, -item.questions, item.name))
    return result


def topic_strengths(user_id):
    points, maximum, count = add_up(models.topic_results(user_id), lambda row: (row["subject"], row["topic"]))
    result = [Strength(subject, topics.topic_label(subject, code), percent(points[(subject, code)],
                       maximum[(subject, code)]), count[(subject, code)], code)
              for subject, code in points]
    result.sort(key=lambda item: (item.percent, -item.questions, item.subject, item.topic))
    return result


def weak_topics(user_id, limit=5):
    return [item for item in topic_strengths(user_id)
            if item.percent < WEAK_TOPIC_PERCENT and item.questions >= MIN_TOPIC_QUESTIONS][:limit]
