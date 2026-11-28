"""Этап 16: тема оформления (светлая / тёмная / авто), свои шрифты и главная в новом дизайне."""

from app import config
from app import i18n
from app.web import router, views
from app.web.http import Request
from app.web.server import SECURITY_HEADERS, serve_static
from tests.base import DatabaseTestCase

FONTS_DIR = config.STATIC_DIR / "fonts"


def get(path: str, query: str = "", cookies: dict[str, str] | None = None):
    params = dict(item.split("=", 1) for item in query.split("&")) if query else {}
    request = Request("GET", path, query={key: [value] for key, value in params.items()},
                      cookies=cookies or {})
    with i18n.use(views.request_language(request)):
        response = router.dispatch(request)
    return response, response.body.decode("utf-8", errors="replace")


def header(response, name: str) -> str:
    return next((value for key, value in response.headers if key == name), "")


class ThemeSwitchTests(DatabaseTestCase):
    """Ссылки /theme/<код> ставят cookie, сервер пишет data-theme на <html>."""

    def test_switch_sets_cookie_and_returns_back(self) -> None:
        for code in ("light", "dark", "auto"):
            response, _ = get(f"/theme/{code}", "next=/login")
            self.assertEqual(response.status, 303)
            self.assertEqual(header(response, "Location"), "/login")
            cookie = header(response, "Set-Cookie")
            self.assertTrue(cookie.startswith(f"ent_theme={code};"), cookie)
            self.assertIn("SameSite=Lax", cookie)

    def test_unknown_theme_and_foreign_next(self) -> None:
        response, _ = get("/theme/pink")
        self.assertEqual(response.status, 404)
        response, _ = get("/theme/dark", "next=//evil.example")
        self.assertEqual(header(response, "Location"), "/dashboard")

    def test_page_marks_chosen_theme(self) -> None:
        _, html = get("/login", cookies={"ent_theme": "dark"})
        self.assertIn('<html lang="ru" data-theme="dark">', html)
        self.assertIn('<meta name="color-scheme" content="dark">', html)
        self.assertRegex(html, r'class="pill-item pill-active" href="/theme/dark\?next=%2Flogin"')

        _, html = get("/login", cookies={"ent_theme": "light"})
        self.assertIn('data-theme="light"', html)
        self.assertIn('content="light"', html)

    def test_auto_by_default_and_for_garbage(self) -> None:
        for cookies in ({}, {"ent_theme": "auto"}, {"ent_theme": '"><script>'}):
            _, html = get("/", cookies=cookies)
            self.assertIn('<html lang="ru">', html)
            self.assertNotIn("data-theme", html)
            self.assertIn('<meta name="color-scheme" content="light dark">', html)
            self.assertIn('class="pill-item pill-active" href="/theme/auto', html)
            self.assertNotIn("<script", html)

    def test_switch_is_translated(self) -> None:
        _, html = get("/", cookies={"ent_lang": "kk"})
        self.assertIn('aria-label="Қараңғы тақырып"', html)
        self.assertIn('aria-label="Безендіру тақырыбы"', html)


class DesignAssetsTests(DatabaseTestCase):
    """Шрифты лежат на своём сайте, CSS переопределяет переменные для обеих тем."""

    def test_fonts_with_licenses_and_csp(self) -> None:
        for family in ("montserrat", "inter"):
            for subset in ("latin", "cyrillic", "cyrillic-ext"):
                path = FONTS_DIR / f"{family}-{subset}-wght-normal.woff2"
                self.assertEqual(path.read_bytes()[:4], b"wOF2", path.name)
        for name in ("OFL-Montserrat.txt", "OFL-Inter.txt"):
            self.assertIn("SIL Open Font License", (FONTS_DIR / name).read_text(encoding="utf-8"))
        response = serve_static("fonts/inter-cyrillic-wght-normal.woff2")
        self.assertEqual(response.content_type, "font/woff2")
        csp = dict(SECURITY_HEADERS)["Content-Security-Policy"]
        self.assertIn("font-src 'self'", csp)
        self.assertIn("default-src 'none'", csp)

    def test_css_has_both_themes_and_no_external_links(self) -> None:
        css = (config.STATIC_DIR / "style.css").read_text(encoding="utf-8")
        self.assertIn(':root[data-theme="dark"]', css)
        self.assertIn(':root:not([data-theme="light"])', css)
        self.assertIn("prefers-color-scheme: dark", css)
        self.assertEqual(css.count("font-display: swap"), 6)
        self.assertNotIn("http", css)
        self.assertNotIn("linear-gradient", css)
        for color in ("#f6f7fb", "#2b3cff", "#ffd60a", "#0a0d24", "#8d97ff"):
            self.assertIn(color, css)


class LandingTests(DatabaseTestCase):
    """Главная: синий блок, честная надпись про рекламу на обоих языках."""

    def test_hero_and_ads_note(self) -> None:
        _, html = get("/")
        self.assertIn('class="hero"', html)
        self.assertIn("Без рекламы во время теста", html)
        self.assertNotIn("<li>Без рекламы</li>", html)
        self.assertIn('id="teachers"', html)
        with i18n.use("kk"):
            self.assertEqual(i18n.t("Без рекламы во время теста"), "Тест кезінде жарнамасыз")
        _, html = get("/", cookies={"ent_lang": "kk"})
        self.assertIn("Тест кезінде жарнамасыз", html)
