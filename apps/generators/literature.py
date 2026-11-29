from apps.generators.common import single
from apps.generators.facts import Category, Fact, with_topic


def author_facts(works, who,
                 work_topics=None):
    work_topics = work_topics or {}
    return [Fact(author, f"«{work}»", who.format(work=work), "1", "автор", topic=work_topics.get(work, ""))
            for author, titles in works.items() for work in titles]


def character_facts(characters, who,
                    work_topics=None):
    work_topics = work_topics or {}
    return [Fact(name, f"«{work}»", who.format(work=work), "1", "герой", topic=work_topics.get(work, ""))
            for name, work in characters]


def author_categories(works, question, note,
                      work_topics=None):
    work_topics = work_topics or {}
    categories = []
    for author, titles in works.items():
        if len(titles) < 2:
            continue
        others = tuple(f"«{w}»" for other, ws in works.items() if other != author for w in ws)
        categories.append(Category(question.format(author=author), tuple(f"«{w}»" for w in titles), others,
                                   note.format(author=author), topic=work_topics.get(titles[0], "")))
    return categories


def hero_context(works, characters,
                 context_tpl, question_tpl, explanation_tpl,
                 work_topics=None):
    author_of = {work: author for author, titles in works.items() for work in titles}
    usable = [(hero, work) for hero, work in characters if work in author_of]

    def hero_by_work(rng):
        hero, work = rng.choice(usable)
        wrong = [h for h, w in rng.sample([c for c in usable if c[1] != work], 3)]
        author = author_of[work]
        question = single(rng, question_tpl.format(author=author, work=work), hero, wrong,
                          explanation_tpl.format(hero=hero, work=work, author=author),
                          context=context_tpl.format(author=author, work=work))
        return with_topic(question, (work_topics or {}).get(work, ""))

    return [hero_by_work] if len(usable) >= 4 else []
