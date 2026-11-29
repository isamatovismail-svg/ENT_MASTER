import logging
import mimetypes
import os
import threading
import time
from email.parser import BytesParser
from email.policy import HTTP
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from apps import auth, models, views
from apps.http import Request, Response, UploadedFile, resolve
from apps.translations import set_language, t
from root import settings


logger = logging.getLogger("ent_master")

SECURITY_HEADERS = (
    ("X-Content-Type-Options", "nosniff"),
    ("X-Frame-Options", "DENY"),
    ("Referrer-Policy", "same-origin"),
    ("Content-Security-Policy", "default-src 'none'; style-src 'self'; font-src 'self'; img-src 'self' data:; "
                                "form-action 'self'; frame-ancestors 'none'; base-uri 'none'"),
)
STATIC_TYPES = {".woff2": "font/woff2", ".css": "text/css"}
TLS_HANDSHAKE_BYTE = 0x16
TLS_WARNING_INTERVAL_SECONDS = 60
tls_lock = threading.Lock()
tls_warned_at = [0.0]


# ── Помощники ──

def https_hint():
    return (f"Браузер открыл сайт по https://, а здесь сайт работает по http. Откройте {settings.LOCAL_URL} "
            "(именно http). Если Chrome сам переходит на https:// — у него в кэше остался редирект "
            "от другого проекта на этом порту: откройте ссылку с localhost или очистите кэш "
            "(chrome://settings/clearBrowserData → «Изображения и другие файлы, сохранённые в кеше»).")


def warn_https_attempt():
    with tls_lock:
        now = time.monotonic()
        if tls_warned_at[0] and now - tls_warned_at[0] < TLS_WARNING_INTERVAL_SECONDS:
            return
        tls_warned_at[0] = now
    logger.warning(https_hint())


def parse_cookies(header):
    cookie = SimpleCookie()
    try:
        cookie.load(header)
    except CookieError:
        return {}
    return {name: morsel.value for name, morsel in cookie.items()}


def parse_multipart(content_type, body):
    form, files = {}, {}
    header = f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode("latin-1", "replace")
    try:
        message = BytesParser(policy=HTTP).parsebytes(header + body)
        parts = list(message.iter_parts()) if message.is_multipart() else []
    except Exception:
        return {}, {}
    for part in parts:
        name = part.get_param("name", header="content-disposition")
        if not name:
            continue
        data = part.get_payload(decode=True) or b""
        filename = part.get_filename()
        if filename is not None:
            if data:
                files[name] = UploadedFile(filename, part.get_content_type(), data)
            continue
        form.setdefault(name, []).append(data.decode(part.get_content_charset() or "utf-8", errors="replace"))
    return form, files


def serve_static(relative_path):
    root = settings.STATIC_DIR.resolve()
    file_path = (root / relative_path).resolve()
    if not file_path.is_relative_to(root) or not file_path.is_file():
        return Response(status=404, body=b"Not found", content_type="text/plain; charset=utf-8")
    content_type = STATIC_TYPES.get(file_path.suffix) or mimetypes.guess_type(file_path.name)[0] or \
        "application/octet-stream"
    if content_type.startswith("text/"):
        content_type += "; charset=utf-8"
    cache = "public, max-age=604800" if file_path.suffix == ".woff2" else "no-cache"
    return Response(body=file_path.read_bytes(), content_type=content_type, headers=[("Cache-Control", cache)])


def read_form(handler):
    try:
        length = int(handler.headers.get("Content-Length") or 0)
    except ValueError:
        length = -1
    if length < 0:
        return None, None, views.error_page(Request("POST", "/"), 400, t("Некорректный запрос."))
    if length > settings.MAX_REQUEST_BODY_BYTES:
        return None, None, views.error_page(Request("POST", "/"), 413, t("Слишком большой запрос."))
    body = handler.rfile.read(length)
    content_type = handler.headers.get("Content-Type", "")
    if content_type.lower().startswith("multipart/form-data"):
        form, files = parse_multipart(content_type, body)
        return form, files, None
    return parse_qs(body.decode("utf-8", errors="replace"), keep_blank_values=True), {}, None


def dispatch(request):
    view, found = resolve(request.method, request.path)
    if view is not None:
        return view(request, **found)
    return views.method_not_allowed(request) if found else views.not_found(request)


# ── Обработчик запросов ──

class RequestHandler(BaseHTTPRequestHandler):
    server_version = "ENTMaster/2.0"

    def parse_request(self):
        if self.raw_requestline[:1] == bytes([TLS_HANDSHAKE_BYTE]):
            warn_https_attempt()
            self.close_connection = True
            return False
        return super().parse_request()

    def do_GET(self):
        self.handle_method("GET")

    def do_POST(self):
        self.handle_method("POST")

    def handle_method(self, method):
        try:
            response = self.build_response(method)
        except Exception:
            logger.exception("Ошибка при обработке %s %s", method, self.path)
            response = views.server_error(Request(method, "/"))
        self.send(response)

    def build_response(self, method):
        url = urlsplit(self.path)
        set_language("ru")
        if method == "GET" and url.path.startswith("/static/"):
            return serve_static(url.path.removeprefix("/static/"))
        form, files = {}, {}
        if method == "POST":
            form, files, error = read_form(self)
            if error is not None:
                return error
        request = Request(method, url.path, parse_qs(url.query, keep_blank_values=True), form, files,
                          parse_cookies(self.headers.get("Cookie", "")))
        auth.attach_user(request)
        set_language(views.request_language(request, self.headers.get("Accept-Language", "")))
        response = dispatch(request)
        if request.new_guest_csrf:
            response.set_cookie(auth.guest_csrf_cookie(request.new_guest_csrf))
        return response

    def send(self, response):
        self.send_response(response.status)
        self.send_header("Content-Type", response.content_type)
        self.send_header("Content-Length", str(len(response.body)))
        if response.content_type.startswith("text/html"):
            self.send_header("Cache-Control", "no-store")
        for name, value in SECURITY_HEADERS + tuple(response.headers):
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(response.body)

    def log_message(self, format, *args):
        logger.info("%s - %s", self.address_string(), format % args)


# ── Запуск ──

def create_server(host=settings.HOST, port=settings.PORT):
    server = ThreadingHTTPServer((host, port), RequestHandler)
    server.daemon_threads = True
    return server


def serve():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    models.init_db()
    if not models.question_counts():
        logger.warning("Банк вопросов пуст. Загрузите вопросы командой: make seed")
    server = create_server()
    if os.environ.get("ENT_RUN_CHILD") != "1":
        logger.info("ENT MASTER запущен: %s (остановить: Ctrl+C)", settings.LOCAL_URL)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        logger.info("Сервер остановлен.")
    finally:
        server.server_close()
    return 0
