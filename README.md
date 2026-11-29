# ENT MASTER

| Yorug‘ mavzu | Qorong‘i mavzu |
|---|---|
| ![Bosh sahifa — yorug‘](docs/screenshots/01-bosh-sahifa-light.png) | ![Bosh sahifa — qorong‘i](docs/screenshots/01-bosh-sahifa-dark.png) |

**ENT MASTER** — Qozog‘iston bitiruvchilarini ENTga (Yagona milliy test, ҰБТ) tayyorlash uchun veb-sayt va
Telegram-bot: rasmiy formatdagi sinov testi, mashqlar va har bir xatoning tahlili. Faqat **Python standart
kutubxonasi, HTML va CSS** — JavaScript’siz, freymvorklarsiz, `pip install`siz. Kod tuzilishi Django
loyihalariga o‘xshaydi (`settings` → `urls` → `views` → `templates` / `models`), lekin hammasi o‘zimiz yozgan.

| 16 | 15 529 | 2 | 157 |
|:---:|:---:|:---:|:---:|
| fan | savol (rus 8 908, qozoq 5 885, ingliz 736) | til: rus va qozoq | avtomatik test |

---

## Imkoniyatlar

### Mehmon
- ENT tuzilishi bilan tanishadi: 3 ta majburiy fan va tanlanadigan profil fanlar juftligi.
- Interfeys tilini (**РУС / ҚАЗ**) va mavzuni (**☀ / ☾ / avto**) tanlaydi — tanlov cookie’da saqlanadi.
- **Oddiy ro‘yxatdan o‘tish**: ism, telefon yoki pochta, parol (kamida 6 belgi) va uni takrorlash —
  shundan so‘ng darhol kabinetga kiradi. Telefon istalgan ko‘rinishda yoziladi (`8 705 …`, `+7 (705) …`).

### O‘quvchi
- **Sinov ENT** — rasmiy formatda: 120 ta topshiriq, 140 ball, 4 soat; vaqtni server hisoblaydi.
  Test davomida to‘g‘ri javoblar ko‘rsatilmaydi — xuddi haqiqiy imtihondagidek.
- **Mashq** — tanlangan fan bo‘yicha 10 ta savol; har bir javobdan so‘ng to‘g‘ri yoki noto‘g‘riligi va izoh.
- **Natija tahlili** — fanlar bo‘yicha ballar, har bir topshiriq: o‘quvchining javobi (qizil), to‘g‘ri javob
  (yashil) va izoh; «faqat xatolar» filtri.
- **Kabinet** — eng yaxshi va o‘rtacha ball, kuchli va zaif fanlar, NCT spetsifikatsiyasi bo‘yicha zaif mavzular.
- **Tarix** va **profil**: o‘qitish tili (savollar ham shu tilda) va parolni almashtirish.

### Administrator
- Sayt statistikasi va savollar banki ENT me’yoriga qanchalik to‘lgani.
- Savollarni qo‘shish, tahrirlash, o‘chirish (barcha 4 tur), qidiruv; admin tahrirlari `seed` bilan ustidan
  yozilmaydi.
- NCT mavzulari bo‘yicha qamrov, reklama bannerlari (test sahifalarida hech qachon chiqmaydi).
- Foydalanuvchilar ro‘yxati, urinishlar tahlili va **yangi parol berish** (parolni unutgan o‘quvchi uchun).
- Administrator qilish: `python3 run.py admin <telefon yoki pochta>`.

### Telegram-bot
- Saytga bir martalik havola orqali kirish va akkauntni bog‘lash.
- Tugmalar orqali mashq (barcha 4 turdagi savollar), har bir javobdan keyin izoh, natijalar.

---

## Galereya

| Yorug‘ | Qorong‘i |
|---|---|
| **O‘quvchi kabineti** | |
| ![O‘quvchi kabineti — yorug‘](docs/screenshots/02-kabinet-light.png) | ![O‘quvchi kabineti — qorong‘i](docs/screenshots/02-kabinet-dark.png) |
| **Sinov ENT (test jarayoni)** | |
| ![Sinov ENT — yorug‘](docs/screenshots/03-sinov-ent-light.png) | ![Sinov ENT — qorong‘i](docs/screenshots/03-sinov-ent-dark.png) |
| **Natija va xato tahlili** | |
| ![Xato tahlili — yorug‘](docs/screenshots/04-xato-tahlili-light.png) | ![Xato tahlili — qorong‘i](docs/screenshots/04-xato-tahlili-dark.png) |
| **Administrator paneli** | |
| ![Admin — yorug‘](docs/screenshots/05-admin-panel-light.png) | ![Admin — qorong‘i](docs/screenshots/05-admin-panel-dark.png) |
| **Qozoq tilidagi versiya** | |
| ![Qozoq tilida — yorug‘](docs/screenshots/06-qozoq-tilida-light.png) | ![Qozoq tilida — qorong‘i](docs/screenshots/06-qozoq-tilida-dark.png) |
| **Telefonda (375px), mashqdagi izoh** | |
| ![Telefonda — yorug‘](docs/screenshots/07-telefon-light.png) | ![Telefonda — qorong‘i](docs/screenshots/07-telefon-dark.png) |

---

## Kod qanday tuzilgan

So‘rov yo‘li — Django’dagidek: server so‘rovni oladi, `urls.py` dan kerakli funksiyani topadi, funksiya
ma’lumotni `models.py` dan oladi, formani `forms.py` da tekshiradi va javobni `templates/` dagi shablon bilan chizadi.

```mermaid
flowchart LR
    B[Brauzer] -->|HTTP| S[root/server.py]
    S -->|sessiya, CSRF| A[apps/auth.py]
    S --> U[apps/urls.py<br>path → funksiya]
    U --> V[apps/views.py<br>apps/admin.py]
    V --> F[apps/forms.py<br>clean_…]
    V --> E[apps/ent.py<br>test va ballar]
    E --> M[apps/models.py<br>SQLite]
    V --> M
    V --> T[templates/*.html<br>apps/template_engine.py]
    T -->|HTML + static/style.css| B
    TG[Telegram] --> BOT[apps/telegram_bot.py] --> E
```

| Papka / fayl | Nima uchun |
|---|---|
| `run.py` | Yagona kirish nuqtasi: `run.py` — sayt + bot, `site`, `bot`, `seed`, `admin <login>`, `--share`. |
| `Makefile` | Qisqa buyruqlar: `make run`, `make share`, `make seed`, `make test`, `make backup`. |
| `root/settings.py` | Barcha sozlamalar: yo‘llar, `.env`, xavfsizlik, Telegram, **ENT formati** (fanlar, kvotalar, ballar, vaqt, juftliklar, tillar). |
| `root/server.py` | HTTP-server (`ThreadingHTTPServer`): so‘rov, cookie, statik fayllar, xavfsizlik sarlavhalari, `dispatch`. |
| `apps/urls.py` | Manzillar ro‘yxati: `path('/result/<int:attempt_id>', views.result, name='result')`. |
| `apps/views.py` | O‘quvchi sahifalari — oddiy funksiyalar: `home`, `register`, `login`, `dashboard`, `section`, `result`… |
| `apps/admin.py` | Administrator paneli: statistika, savollar, NCT mavzulari, reklama, foydalanuvchilar. |
| `apps/forms.py` | Formalar: `RegisterForm`, `LoginForm`, `PasswordForm`, `QuestionForm`, `BannerForm`; `clean_…` metodlari va tushunarli xatolar. |
| `apps/models.py` | Ma’lumotlar bazasi: jadvallar, migratsiya va `User`, `Question`, `Attempt`, `Answer` bo‘yicha funksiyalar (faqat parametrlangan SQL). |
| `apps/ent.py` | ENT formatida test yig‘ish, javoblarni o‘qish, ballarni hisoblash, kuchli/zaif fan va mavzular. |
| `apps/auth.py` | Sessiyalar, CSRF, kirish urinishlari chegarasi, Telegram orqali kirish. |
| `apps/http.py` | `Request`, `Response`, `redirect`, `path`, `reverse`. |
| `apps/template_engine.py` | O‘zimizning kichik shablonizator: `{% extends %}`, `{% block %}`, `{% include %}`, `{% if %}`, `{% for %}`, `{% url %}`, `{% csrf_token %}`, `{{ qiymat\|filtr }}`, avtomatik HTML-ekranlash. |
| `apps/translations.py` | Qozoqcha tarjima: rus matni — kalit, qozoqcha — qiymat; shablonlar avtomatik tarjima qilinadi. |
| `apps/telegram_bot.py` | Telegram-bot (`urllib`, long polling). |
| `apps/seed.py`, `apps/topics.py` | Savollarni bazaga yuklash; NCT spetsifikatsiyasi mavzulari. |
| `apps/generators/` | Hisob-kitob savollari shablonlari va faktlar jadvallaridan savollar (rus, qozoq, ingliz tillarida). |
| `data/questions/` | Savollar JSON’da; `kk/` — ularning qozoqcha tarjimasi. |
| `templates/` | HTML: `base/base.html` (umumiy karkas), sahifalar, `parts/` (qayta ishlatiladigan bo‘laklar), `admin/`. |
| `static/` | `style.css` — butun dizayn (ikki mavzu) va `fonts/` (Montserrat, Inter, OFL litsenziyasi). |
| `server/` | Serverga joylash: systemd, Caddy (HTTPS), `setup.sh`, `update.sh`, zaxira nusxa, nosozlik xabarlari, `--share` tunneli. |
| `tests.py` | Barcha avtomatik testlar bitta faylda. |

Shablon misoli:

```html
{% extends "base/base.html" %}
{% block title %}Tarix{% endblock %}
{% block content %}
  {% for row in attempts %}
    <a href="{% url 'result' row.id %}">{{ row.title }} — {{ row.score }} / {{ row.max }}</a>
  {% empty %}
    <p>Hozircha urinishlar yo‘q.</p>
  {% endfor %}
{% endblock %}
```

Kod uslubi: tushunarli inglizcha nomlar, qisqa funksiyalar, yordamchi funksiyalar fayl boshida, bo‘limlar
`# ── Nomi ──` qatori bilan ajratilgan; boshqa izohlar va docstring yo‘q (buni test ham tekshiradi).

---

## Ballar qanday hisoblanadi

ENT formati `root/settings.py` da kvotalar orqali tasvirlangan — umumiy sonlar kvotalardan hisoblanadi:

| Bo‘lim | Topshiriqlar | Ball |
|---|---|---|
| Qozog‘iston tarixi (majburiy) | 20 ta bitta javobli | 20 |
| Matematik savodxonlik (majburiy) | 10 ta bitta javobli | 10 |
| O‘qish savodxonligi (majburiy) | 10 ta matn asosidagi | 10 |
| 1-profil fan | 25 bitta javobli + 5 kontekstli + 5 moslashtirish + 5 ko‘p javobli | 50 |
| 2-profil fan | xuddi shunday | 50 |
| **Jami** | **120** | **140** |

- Bitta javobli va kontekstli topshiriq — **1 ball**; moslashtirish va ko‘p javobli — xatosiz **2 ball**,
  bitta xato bilan **1 ball**.
- Savollar bankdan tasodifiy tanlanadi (avval o‘quvchi hali ko‘rmaganlari), savollar va variantlar aralashtiriladi.
- O‘quvchi faqat o‘z o‘qitish tilidagi savollarni oladi; «til va adabiyot» juftligi o‘qitish tiliga bog‘liq.
- To‘liq test 240 daqiqa; vaqt tugasa test avtomatik yakunlanadi.

---

## Dizayn

Butun ko‘rinish bitta `static/style.css` faylida: **3 ta rang + neytral ohanglar**, gradientlarsiz,
matn kontrasti ikkala mavzuda ham kamida 4.5:1.

| Vazifa | Yorug‘ mavzu | Qorong‘i mavzu |
|---|---|---|
| Fon / kartochkalar | `#F6F7FB` / `#FFFFFF` | `#0A0D24` / `#141A3D` |
| Matn / xira matn | `#0B1033` / `#4A5175` | `#F2F4FF` / `#A7AECF` |
| Ko‘k (tugmalar, katta bloklar) | `#2B3CFF` | `#2B3CFF`, ko‘k matn `#8D97FF` |
| Sariq (faqat asosiy tugma) | `#FFD60A` | `#FFD60A` |

Shriftlar: Montserrat (sarlavhalar) va Inter (matn), `static/fonts/` ichida. Mavzu: «avto»
(`prefers-color-scheme`) yoki **☀ / ☾** havolalari — JavaScript’siz.

---

## Xavfsizlik

- Parollar PBKDF2-SHA256 xeshi ko‘rinishida, har bir foydalanuvchi uchun alohida «tuz».
- Sessiya cookie’sida tasodifiy token, bazada faqat uning SHA-256 xeshi; cookie `HttpOnly`, `SameSite=Lax`
  (HTTPS’da `Secure`).
- Har bir POST-forma CSRF-token bilan tekshiriladi (mehmonlarda ham).
- Bitta login bo‘yicha 15 daqiqada 10 ta noto‘g‘ri urinishdan so‘ng kirish vaqtincha yopiladi.
- CSP har qanday skriptni taqiqlaydi; barcha SQL so‘rovlar parametrlangan; shablondagi har bir qiymat ekranlanadi.
- Maxfiy kalitlar faqat `.env` faylida — u git’ga tushmaydi.

---

## Ishga tushirish

```bash
git clone https://github.com/isamatovismail-svg/ENT_MASTER.git && cd ENT_MASTER
make seed      # savollarni bazaga yuklash (15 529 ta)
make run       # sayt (va .env da token bo‘lsa — Telegram-bot)
```

Brauzerda **http://localhost:8000** ni oching. Telegram-bot ixtiyoriy: `.env.example` ni `.env` ga nusxalab,
tokenni yozing.

| Buyruq | Nima qiladi |
|---|---|
| `make run` | sayt + bot |
| `make share` | sayt + bot + Cloudflare Quick Tunnel: vaqtinchalik `https://….trycloudflare.com` havolasi |
| `make seed` | savollarni tekshirib, bazaga yuklaydi va rus/qozoq jadvalini chiqaradi |
| `make test` | barcha testlar |
| `make backup` | bazaning gzip nusxasi `~/ent_master_backups` ga |

Doimiy serverga joylash (Ubuntu, systemd, Caddy orqali HTTPS) — `server/` papkasida:
`sudo bash server/setup.sh <domen>`, yangilash — `sudo bash server/update.sh`.

---

## Testlar

```bash
make test                                              # 157 ta test
python3 -m unittest tests.PagesTests.test_full_user_journey
```

Testlar vaqtinchalik bazada ishlaydi, haqiqiy serverni ishga tushirib sahifalarni «brauzer» kabi tekshiradi,
Telegram’ga hech narsa yubormaydi. Ular shablonizatorni, ballar qoidalarini, test yig‘ishni, har bir juftlik
va til uchun to‘liq 120 ta topshiriqli testni, ro‘yxatdan o‘tish va kirishni, har bir marshrutdagi kirish
huquqlarini va CSRF’ni, admin panelini, qozoqcha sahifalarda ruscha matn qolmaganini, `seed` dan keyin savollar
soni (15 529) o‘zgarmaganini va kod uslubini tekshiradi.

---

## Кратко на русском

**ENT MASTER** — сайт и Telegram-бот для подготовки к ЕНТ: пробный тест в официальном формате (120 заданий,
140 баллов, 4 часа), тренировки по 16 предметам, разбор каждой ошибки, админка, русский и казахский языки,
светлая и тёмная тема. Только Python (стандартная библиотека), HTML и CSS. Структура как в Django:
`root/settings.py`, `apps/urls.py` → `apps/views.py` → `templates/` и `apps/models.py`, свой шаблонизатор с
`{% extends %}`. Запуск: `make seed`, `make run` и http://localhost:8000; показ через интернет — `make share`;
тесты — `make test`.
