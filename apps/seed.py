import json

from apps import generators, models
from apps.forms import validate_question
from root import settings


# ── Загрузка JSON-файлов ──

def load_file(path, language="ru"):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        return 0, [f"{path.name}: не удалось прочитать файл ({error})"]
    subject = data.get("subject")
    if subject not in settings.SUBJECTS:
        return 0, [f"{path.name}: неизвестный предмет «{subject}»"]
    good, errors = [], []
    for number, question in enumerate(data.get("questions", []), start=1):
        problems = validate_question(question, subject)
        if problems:
            errors.append(f"{path.name}, вопрос {number}: " + "; ".join(problems))
            continue
        good.append({**question, "language": settings.question_language(subject, language)})
    models.upsert_questions(subject, good)
    return len(good), errors


def load_json(questions_dir):
    total, errors = 0, []
    for language, folder in (("ru", questions_dir), ("kk", questions_dir / "kk")):
        for path in sorted(folder.glob("*.json")):
            loaded, problems = load_file(path, language)
            total += loaded
            errors += [error if language == "ru" else f"{language}/{error}" for error in problems]
    return total, errors


# ── Генераторы ──

def load_generated():
    total = 0
    for subject in generators.SUBJECT_TEMPLATES:
        for language in settings.LANGUAGES:
            templates = generators.templates_for(subject, language)
            if language != "ru" and templates is generators.SUBJECT_TEMPLATES[subject]:
                continue
            for qtype in templates:
                questions = generators.generate(subject, qtype, generators.DEFAULT_COUNTS[qtype], lang=language)
                models.upsert_questions(subject, questions)
                total += len(questions)
    return total


# ── Запуск ──

def seed(questions_dir=settings.QUESTIONS_DIR, with_generated=True):
    models.init_db()
    total, errors = load_json(questions_dir)
    if with_generated:
        total += load_generated()
        if not errors:
            retired = models.retire_untagged_questions()
            if retired:
                print(f"Убрано устаревших вопросов без темы: {retired}")
    return total, errors


def language_table():
    by_language = {lang: models.question_counts(lang) for lang in settings.LANGUAGES}
    lines = [f"{'Предмет':<28}{'ru':>8}{'kk':>8}", "-" * 44]
    for code, subject in settings.SUBJECTS.items():
        cells = [sum(by_language[lang].get((code, qtype), 0) for qtype in settings.QUESTION_TYPES)
                 for lang in settings.LANGUAGES]
        note = ""
        if code in settings.SHARED_LANGUAGE_SUBJECTS:
            note = "  (общие, на английском)"
        elif code in settings.SUBJECT_OWN_LANGUAGE:
            note = f"  (только {settings.SUBJECT_OWN_LANGUAGE[code]})"
        lines.append(f"{subject.title:<28}{cells[0]:>8}{cells[1]:>8}{note}")
    counts = models.language_counts()
    lines += ["-" * 44, "Всего в банке: " + ", ".join(f"{lang} {counts.get(lang, 0)}" for lang in ("ru", "kk", "en"))
              + f" = {sum(counts.values())}"]
    return "\n".join(lines)


def main(with_generated=True):
    total, errors = seed(with_generated=with_generated)
    print(f"Загружено вопросов: {total}\n")
    print(language_table())
    if errors:
        print("\nОшибки (эти вопросы не загружены):")
        for error in errors:
            print(f"  - {error}")
        return 1
    return 0
