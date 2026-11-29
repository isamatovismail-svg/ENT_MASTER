import re
from dataclasses import dataclass, field
from http.cookies import SimpleCookie
from urllib.parse import quote

from root import settings


PARAMETER = re.compile(r"<(?:(int):)?([a-z_]+)>")


# ── Запрос и ответ ──

@dataclass
class UploadedFile:
    filename: str
    content_type: str
    data: bytes


@dataclass
class Request:
    method: str
    path: str
    query: dict = field(default_factory=dict)
    form: dict = field(default_factory=dict)
    files: dict = field(default_factory=dict)
    cookies: dict = field(default_factory=dict)
    user: object = None
    csrf_token: str = ""
    session_key: str = ""
    new_guest_csrf: str = ""

    def post(self, name, default=""):
        values = self.form.get(name)
        return values[0] if values else default

    def get(self, name, default=""):
        values = self.query.get(name)
        return values[0] if values else default


@dataclass
class Response:
    status: int = 200
    body: bytes = b""
    content_type: str = "text/html; charset=utf-8"
    headers: list = field(default_factory=list)

    def set_cookie(self, cookie):
        self.headers.append(("Set-Cookie", cookie))
        return self


def html_response(html, status=200):
    return Response(status=status, body=str(html).encode("utf-8"))


def redirect(to, *args, cookies=()):
    location = to if to.startswith("/") or to.startswith("http") else reverse(to, *args)
    response = Response(status=303, headers=[("Location", location)])
    for cookie in cookies:
        response.set_cookie(cookie)
    return response


def make_cookie(name, value, max_age, http_only=True):
    cookie = SimpleCookie()
    cookie[name] = value
    morsel = cookie[name]
    morsel["path"] = "/"
    morsel["max-age"] = max_age
    morsel["samesite"] = "Lax"
    if http_only:
        morsel["httponly"] = True
    if settings.COOKIE_SECURE:
        morsel["secure"] = True
    return morsel.OutputString()


# ── Адреса ──

class Route:
    def __init__(self, pattern, view, name, methods):
        self.pattern = pattern
        self.view = view
        self.name = name
        self.methods = methods
        self.int_names = set()
        self.regex = re.compile(PARAMETER.sub(self.replace, re.escape(pattern)))

    def replace(self, match):
        converter, name = match.groups()
        if converter == "int":
            self.int_names.add(name)
            return rf"(?P<{name}>\d{{1,10}})"
        return rf"(?P<{name}>[a-z0-9_]+)"

    def match(self, path):
        found = self.regex.fullmatch(path)
        if found is None:
            return None
        return {key: int(value) if key in self.int_names else value for key, value in found.groupdict().items()}


def path(pattern, view, name="", methods=("GET", "POST")):
    return Route(pattern, view, name, methods)


def resolve(method, url_path):
    from apps.urls import urlpatterns
    url_path = url_path.rstrip("/") or "/"
    path_found = False
    for route in urlpatterns:
        arguments = route.match(url_path)
        if arguments is None:
            continue
        path_found = True
        if method in route.methods:
            return route.view, arguments
    return None, path_found


def reverse(name, *args):
    from apps.urls import urlpatterns
    for route in urlpatterns:
        if route.name == name:
            values = iter(args)
            return PARAMETER.sub(lambda match: quote(str(next(values)), safe=""), route.pattern)
    raise KeyError(f"Нет адреса с именем {name}")
