import re
from functools import lru_cache
from html import escape as html_escape

from apps.translations import get_language, translate_markup
from root import settings


TOKEN = re.compile(r"(\{\{.*?\}\}|\{%.*?%\})", re.S)
CONDITION_TOKEN = re.compile(r'"[^"]*"|\'[^\']*\'|==|!=|<=|>=|<|>|[^\s=<>!]+')
COMPARISONS = {
    "==": lambda a, b: a == b,
    "!=": lambda a, b: a != b,
    "<": lambda a, b: a < b,
    ">": lambda a, b: a > b,
    "<=": lambda a, b: a <= b,
    ">=": lambda a, b: a >= b,
    "in": lambda a, b: a in b,
    "not in": lambda a, b: a not in b,
}


class TemplateError(Exception):
    pass


class SafeString(str):
    pass


def escape(value):
    if isinstance(value, SafeString):
        return value
    return SafeString(html_escape(str(value), quote=True))


# ── Фильтры ──

def filter_default(value, fallback):
    return value if value not in (None, "", [], ()) else fallback


def filter_join(value, separator):
    return SafeString(escape(separator).join(escape(item) for item in value))


FILTERS = {
    "safe": lambda value: SafeString(value),
    "default": filter_default,
    "length": lambda value: len(value),
    "join": filter_join,
    "upper": lambda value: str(value).upper(),
}


# ── Контекст ──

class Context:
    def __init__(self, values):
        self.stack = [dict(values)]

    def push(self, values):
        self.stack.append(dict(values))

    def pop(self):
        self.stack.pop()

    def get(self, name):
        for layer in reversed(self.stack):
            if name in layer:
                return layer[name]
        return None

    def set(self, name, value):
        self.stack[-1][name] = value


def look_up(value, part):
    if isinstance(value, dict):
        return value.get(part)
    if hasattr(value, "keys") and not isinstance(value, type):
        return value[part] if part in value.keys() else None
    if part.isdigit() and isinstance(value, (list, tuple)):
        number = int(part)
        return value[number] if number < len(value) else None
    found = getattr(value, part, None)
    if callable(found) and not isinstance(found, type):
        return found()
    return found


# ── Выражения ──

class Expression:
    def __init__(self, text):
        parts = split_filters(text.strip())
        self.value = parts[0]
        self.filters = []
        for item in parts[1:]:
            name, _, argument = item.partition(":")
            if name not in FILTERS:
                raise TemplateError(f"Неизвестный фильтр: {name}")
            self.filters.append((name, Expression(argument) if argument else None))

    def resolve(self, context):
        value = resolve_value(self.value, context)
        for name, argument in self.filters:
            if argument is None:
                value = FILTERS[name](value)
            else:
                value = FILTERS[name](value, argument.resolve(context))
        return value


def split_filters(text):
    parts, current, quote = [], "", ""
    for char in text:
        if quote:
            quote = "" if char == quote else quote
        elif char in "\"'":
            quote = char
        elif char == "|":
            parts.append(current.strip())
            current = ""
            continue
        current += char
    parts.append(current.strip())
    return parts


def resolve_value(text, context):
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        return text[1:-1]
    if re.fullmatch(r"-?\d+", text):
        return int(text)
    if text in ("True", "False", "None"):
        return {"True": True, "False": False, "None": None}[text]
    names = text.split(".")
    value = context.get(names[0])
    for part in names[1:]:
        if value is None:
            return None
        value = look_up(value, part)
    return value


class Condition:
    def __init__(self, text):
        self.tokens = CONDITION_TOKEN.findall(text)
        self.position = 0
        self.tree = self.parse_or()
        if self.position != len(self.tokens):
            raise TemplateError(f"Не понял условие: {text}")

    def peek(self):
        return self.tokens[self.position] if self.position < len(self.tokens) else None

    def take(self):
        token = self.peek()
        self.position += 1
        return token

    def parse_or(self):
        node = self.parse_and()
        while self.peek() == "or":
            self.take()
            node = ("or", node, self.parse_and())
        return node

    def parse_and(self):
        node = self.parse_not()
        while self.peek() == "and":
            self.take()
            node = ("and", node, self.parse_not())
        return node

    def parse_not(self):
        if self.peek() == "not":
            self.take()
            return ("not", self.parse_not())
        left = ("value", Expression(self.take() or "None"))
        operator = self.peek()
        if operator == "not" and self.position + 1 < len(self.tokens) and self.tokens[self.position + 1] == "in":
            self.take()
            operator = "not in"
        if operator in COMPARISONS:
            self.take()
            return ("compare", operator, left, ("value", Expression(self.take() or "None")))
        return left

    def evaluate(self, context, node=None):
        node = node or self.tree
        kind = node[0]
        if kind == "value":
            return node[1].resolve(context)
        if kind == "not":
            return not self.evaluate(context, node[1])
        if kind == "and":
            return self.evaluate(context, node[1]) and self.evaluate(context, node[2])
        if kind == "or":
            return self.evaluate(context, node[1]) or self.evaluate(context, node[2])
        left, right = self.evaluate(context, node[2]), self.evaluate(context, node[3])
        try:
            return COMPARISONS[node[1]](left, right)
        except TypeError:
            return False


# ── Узлы шаблона ──

def render_nodes(nodes, context, blocks):
    return "".join(node.render(context, blocks) for node in nodes)


class TextNode:
    def __init__(self, text):
        self.text = text

    def render(self, context, blocks):
        return self.text


class VariableNode:
    def __init__(self, text):
        self.expression = Expression(text)

    def render(self, context, blocks):
        value = self.expression.resolve(context)
        return "" if value is None else escape(value)


class IfNode:
    def __init__(self, branches, otherwise):
        self.branches = branches
        self.otherwise = otherwise

    def render(self, context, blocks):
        for condition, nodes in self.branches:
            if condition.evaluate(context):
                return render_nodes(nodes, context, blocks)
        return render_nodes(self.otherwise, context, blocks)


class ForNode:
    def __init__(self, names, expression, body, empty):
        self.names = names
        self.expression = expression
        self.body = body
        self.empty = empty

    def render(self, context, blocks):
        items = list(self.expression.resolve(context) or [])
        if not items:
            return render_nodes(self.empty, context, blocks)
        parts = []
        for index, item in enumerate(items):
            loop = {"counter": index + 1, "first": index == 0, "last": index == len(items) - 1}
            values = {"forloop": loop}
            if len(self.names) == 1:
                values[self.names[0]] = item
            else:
                values.update(zip(self.names, item))
            context.push(values)
            parts.append(render_nodes(self.body, context, blocks))
            context.pop()
        return "".join(parts)


class BlockNode:
    def __init__(self, name, body):
        self.name = name
        self.body = body

    def render(self, context, blocks):
        return render_nodes(blocks.get(self.name, self.body), context, blocks)


class IncludeNode:
    def __init__(self, name, extra):
        self.name = name
        self.extra = extra

    def render(self, context, blocks):
        context.push({key: expression.resolve(context) for key, expression in self.extra.items()})
        html = get_template(self.name, get_language()).render_context(context)
        context.pop()
        return html


class UrlNode:
    def __init__(self, name, arguments):
        self.name = name
        self.arguments = arguments

    def render(self, context, blocks):
        from apps.http import reverse
        return escape(reverse(self.name, *[argument.resolve(context) for argument in self.arguments]))


class CsrfNode:
    def render(self, context, blocks):
        token = context.get("csrf_token") or ""
        return SafeString(f'<input type="hidden" name="csrf_token" value="{escape(token)}">')


# ── Разбор шаблона ──

class Parser:
    def __init__(self, source, name):
        self.tokens = TOKEN.split(source)
        self.position = 0
        self.name = name
        self.parent = None
        self.blocks = {}

    def error(self, text):
        return TemplateError(f"{self.name}: {text}")

    def parse(self, until=()):
        nodes = []
        while self.position < len(self.tokens):
            token = self.tokens[self.position]
            self.position += 1
            if token.startswith("{{"):
                nodes.append(VariableNode(token[2:-2]))
            elif token.startswith("{%"):
                words = token[2:-2].strip().split()
                if words and words[0] in until:
                    return nodes, words
                nodes.append(self.parse_tag(words))
            elif token:
                nodes.append(TextNode(token))
        if until:
            raise self.error(f"нет закрывающего тега для {until}")
        return nodes, []

    def parse_tag(self, words):
        tag, rest = words[0], " ".join(words[1:])
        if tag == "if":
            return self.parse_if(rest)
        if tag == "for":
            return self.parse_for(words[1:])
        if tag == "block":
            body, _ = self.parse(("endblock",))
            self.blocks[words[1]] = body
            return BlockNode(words[1], body)
        if tag == "extends":
            self.parent = resolve_value(rest, Context({}))
            return TextNode("")
        if tag == "include":
            return self.parse_include(words[1:])
        if tag == "url":
            return UrlNode(resolve_value(words[1], Context({})), [Expression(word) for word in words[2:]])
        if tag == "csrf_token":
            return CsrfNode()
        raise self.error(f"неизвестный тег {tag}")

    def parse_if(self, condition):
        branches = []
        otherwise = []
        while True:
            body, end = self.parse(("elif", "else", "endif"))
            branches.append((Condition(condition), body))
            if end[0] == "elif":
                condition = " ".join(end[1:])
                continue
            if end[0] == "else":
                otherwise, _ = self.parse(("endif",))
            return IfNode(branches, otherwise)

    def parse_for(self, words):
        if "in" not in words:
            raise self.error("в for нужен in")
        split = words.index("in")
        names = [name.strip() for name in " ".join(words[:split]).split(",")]
        expression = Expression(" ".join(words[split + 1:]))
        body, end = self.parse(("empty", "endfor"))
        empty = []
        if end[0] == "empty":
            empty, _ = self.parse(("endfor",))
        return ForNode(names, expression, body, empty)

    def parse_include(self, words):
        name = resolve_value(words[0], Context({}))
        extra = {}
        if len(words) > 1 and words[1] == "with":
            for pair in words[2:]:
                key, _, value = pair.partition("=")
                extra[key] = Expression(value)
        return IncludeNode(name, extra)


class Template:
    def __init__(self, source, name="<строка>"):
        parser = Parser(source, name)
        self.nodes, _ = parser.parse()
        self.parent = parser.parent
        self.blocks = parser.blocks

    def render_context(self, context, blocks=None):
        merged = dict(self.blocks)
        merged.update(blocks or {})
        if self.parent:
            return get_template(self.parent, get_language()).render_context(context, merged)
        return render_nodes(self.nodes, context, merged)

    def render(self, values):
        return SafeString(self.render_context(Context(values)))


# ── Загрузка шаблонов ──

@lru_cache(maxsize=None)
def get_template(name, lang):
    source = (settings.TEMPLATES_DIR / name).read_text(encoding="utf-8")
    return Template(translate_markup(source, lang), name)


def render_to_string(name, values):
    return get_template(name, get_language()).render(values)
