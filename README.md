# ENT MASTER

| Yorug‘ mavzu | Qorong‘i mavzu |
|---|---|
| ![Bosh sahifa — yorug‘](docs/screenshots/01-bosh-sahifa-light.png) | ![Bosh sahifa — qorong‘i](docs/screenshots/01-bosh-sahifa-dark.png) |

**ENT MASTER** — Qozog‘iston bitiruvchilarini ENTga (Yagona milliy test, ҰБТ) tayyorlash uchun veb-sayt va
Telegram-bot: rasmiy formatdagi sinov testi, mashqlar, har bir xatoning tahlili va o‘qituvchi kabineti —
faqat **Python standart kutubxonasi, HTML va CSS** bilan, JavaScript’siz.

| 16 | ~15 000 | 2 | 206 |
|:---:|:---:|:---:|:---:|
| fan | savol (rus va qozoq tillarida) | til: rus va qozoq | avtomatik test |

---

## Imkoniyatlar (rollar bo‘yicha)

### Mehmon (ro‘yxatdan o‘tmagan foydalanuvchi)
- ENT tuzilishi bilan tanishadi: 3 ta majburiy fan va tanlanadigan profil fanlar juftligi.
- Interfeys tilini (**РУС / ҚАЗ**) va mavzuni (**☀ / ☾ / avto**) tanlaydi — tanlov cookie’da saqlanadi.
- Elektron pochta orqali ro‘yxatdan o‘tadi (6 xonali tasdiqlash kodi bilan) yoki Google orqali kiradi.

### O‘quvchi
- **Sinov ENT** — rasmiy formatda: 120 ta topshiriq, 140 ball, 4 soat; vaqtni server hisoblaydi.
  Test davomida to‘g‘ri javoblar ko‘rsatilmaydi — xuddi haqiqiy imtihondagidek.
- **Mashq** — tanlangan fan bo‘yicha 10 ta savol; har bir javobdan so‘ng to‘g‘ri yoki noto‘g‘riligi
  va qisqa izoh darhol ko‘rinadi.
- **Natija tahlili** — fanlar bo‘yicha ballar, har bir topshiriq: o‘quvchining javobi (qizil), to‘g‘ri
  javob (yashil) va izoh.
- **Shaxsiy kabinet** — eng yaxshi va o‘rtacha ball, kuchli va zaif fanlar, ENT spetsifikatsiyasining
  zaif mavzulari, urinishlar tarixi.
- **O‘qituvchi topshiriqlari** kabinetning eng yuqorisida: nima qilish kerak, «N tadan X» progress,
  muddat va topshiriqni darhol boshlash tugmasi.
- **Bildirishnomalar**: ariza qabul qilindi yoki rad etildi, yangi topshiriq, muddatga bir kundan
  kam qoldi. Akkaunt Telegram-botga bog‘langan bo‘lsa, bildirishnoma u yerga ham keladi.
- **O‘qitish tili** (rus yoki qozoq) — savollar faqat shu tilda beriladi.

### O‘qituvchi
- Faqat o‘z ishini ko‘radi: maktabga kelgan **arizalar** (qabul qilish / rad etish), **o‘quvchilar**,
  **topshiriqlar** va **o‘z savollari**. Administrator bo‘limlari unga ko‘rinmaydi va yopiq.
- **O‘quvchilar jadvali**: oxirgi faollik; bugun, kecha va 7 kun ichidagi sinov ENT va mashqlar soni;
  oxirgi, o‘rtacha va eng yaxshi natija; o‘zgarish (o‘sish / pasayish); zaif fanlar. Istalgan ustun
  bo‘yicha saralash, davr filtri (bugun, kecha, 7 kun, 30 kun, butun vaqt). Standart tartibda yuqorida
  **yordamga muhtoj** o‘quvchilar turadi.
- **O‘quvchi kartochkasi** — kunlar bo‘yicha lenta: nima qilgani, ballari, qaysi fanlardan.
- **Topshiriqlar**: «N ta sinov ENT» (istalgan yoki aniq juftlik) yoki «N ta mashq» muddat bilan;
  kim bajargani jadvali. Faqat topshiriq berilgandan keyin va muddatgacha tugatilgan urinishlar hisobga olinadi.
- **Savollar taklif qilish**: o‘qituvchi savol qo‘shadi (tilini tanlaydi), u bosh administrator
  tekshiruvidan so‘ng umumiy bankka tushadi.

### Bosh administrator
- Savollar banki: qo‘shish, tahrirlash, o‘chirish, qidiruv, ENT normasiga ko‘ra to‘liqlik.
- O‘qituvchilar savollarini tekshirish: ma’qullash, izoh bilan rad etish yoki tuzatib ma’qullash.
- Milliy test markazi (НЦТ) spetsifikatsiyasi mavzulari bo‘yicha qamrov hisoboti — rus va qozoq banklari alohida.
- Foydalanuvchilar, maktablar, reklama bannerlari (JavaScript’siz, faqat o‘quvchilar va mehmonlarga,
  hech qachon test vaqtida emas).

### Telegram-bot
- Mashqlar tugmalar orqali, natijalar, saytga bir martalik havola orqali kirish.
- Bot bog‘langan akkaunt tilida (yoki Telegram ilovasi tilida) gapiradi.

---

## Galereya

| Yorug‘ | Qorong‘i |
|---|---|
| **O‘quvchi kabineti** | |
| ![O‘quvchi kabineti — yorug‘](docs/screenshots/02-kabinet-light.png) | ![O‘quvchi kabineti — qorong‘i](docs/screenshots/02-kabinet-dark.png) |
| **Sinov ENT (test jarayoni)** | |
| ![Sinov ENT — yorug‘](docs/screenshots/03-sinov-ent-light.png) | ![Sinov ENT — qorong‘i](docs/screenshots/03-sinov-ent-dark.png) |
| **Xato tahlili** | |
| ![Xato tahlili — yorug‘](docs/screenshots/04-xato-tahlili-light.png) | ![Xato tahlili — qorong‘i](docs/screenshots/04-xato-tahlili-dark.png) |
| **O‘qituvchi kabineti** | |
| ![O‘qituvchi kabineti — yorug‘](docs/screenshots/05-oqituvchi-kabineti-light.png) | ![O‘qituvchi kabineti — qorong‘i](docs/screenshots/05-oqituvchi-kabineti-dark.png) |
| **Qozoq tilidagi versiya** | |
| ![Qozoq tilida — yorug‘](docs/screenshots/06-qozoq-tilida-light.png) | ![Qozoq tilida — qorong‘i](docs/screenshots/06-qozoq-tilida-dark.png) |
| **Telefonda (375px)** | |
| ![Telefonda — yorug‘](docs/screenshots/07-telefon-light.png) | ![Telefonda — qorong‘i](docs/screenshots/07-telefon-dark.png) |

---

## Kod qanday tuzilgan

```mermaid
flowchart LR
    B([Brauzer]) -->|HTTP| S[app/web/server.py<br/>ThreadingHTTPServer]
    S --> A[app/core/auth.py<br/>sessiya, CSRF]
    S --> R[app/web/router.py<br/>marshrutlar jadvali]
    R --> V[app/web/views.py<br/>teacher_views, admin_views ...]
    V --> T[app/web/render.py + app/web/templates/*.html<br/>HTML, avtomatik ekranlash]
    V --> I[app/i18n/<br/>rus / qozoq lug‘ati]
    V --> L[app/core/ent_logic.py<br/>test yig‘ish va baholash]
    L --> D[(app/core/database.py<br/>SQLite)]
    V --> D
    TG([Telegram]) <-->|long polling| BOT[app/telegram_bot.py]
    BOT --> L
    G[app/generators/*<br/>savollar generatorlari] -->|seed.py| D
    J[data/questions/*.json<br/>data/questions/kk/*.json] -->|seed.py| D
```

Loyiha papkalari:

```text
run.py            sayt va botni ishga tushirish (--share — internet orqali ko‘rsatish)
seed.py           savollarni bazaga yuklash
manage_admin.py   administrator va o‘qituvchi rollarini berish
app/
  config.py       ENT formati va barcha sozlamalar
  core/           baza, test logikasi, avtorizatsiya, maktablar, bildirishnomalar
  web/            HTTP-server, marshrutlar, sahifalar, templates/ va static/ (style.css, fonts/)
  i18n/           ikki tilli interfeys (rus / qozoq)
  generators/     savollar generatorlari
  telegram_bot.py Telegram-bot
data/questions/   savollar (JSON), kk/ — qozoqcha
server/           serverga joylash: systemd, Caddy, setup.sh, update.sh, zaxira nusxa, xabarlar, --share
tests/            avtomatik testlar
```

| Fayl | Vazifasi |
|---|---|
| `run.py` | Sayt va botni bitta buyruq bilan ishga tushiradi; `run.py site` / `run.py bot` — alohida; `--share` — internet orqali ko‘rsatish (Cloudflare Quick Tunnel). |
| `app/config.py` | ENT formatining yagona manbai: fanlar, topshiriq turlari bo‘yicha kvotalar, ballar, vaqt, juftliklar, tillar. |
| `seed.py` | JSON-savollarni tekshiradi va bazaga yuklaydi, generatorlar savollarini qo‘shadi, rus/qozoq jadvalini chiqaradi. |
| `app/web/server.py` | HTTP-server: so‘rovni tahlil qiladi, statik fayllar, xavfsizlik sarlavhalari, xatolarni chiroyli sahifaga aylantiradi. |
| `app/web/router.py` | URL → ishlovchi funksiya jadvali (`<int:id>` parametrlari bilan). |
| `app/web/views.py` | O‘quvchi sahifalari: kabinet, sinov ENT, mashq, natija, tarix, profil, bildirishnomalar. |
| `app/web/teacher_views.py` | O‘qituvchi kabineti: arizalar, o‘quvchilar jadvali, kartochka, topshiriqlar, savollar. |
| `app/web/admin_views.py` | Administrator paneli. |
| `app/web/static/` | `style.css` — butun dizayn (ikki mavzu, CSS o‘zgaruvchilari) va `fonts/` — Montserrat va Inter (woff2, OFL litsenziyasi bilan). |
| `app/web/render.py` | `string.Template` asosidagi shablonlar; har bir qiymat HTML-ekranlanadi. |
| `app/core/ent_logic.py` | Testni yig‘ish (kvotalar, aralashtirish, o‘quvchi tili), baholash, server taymeri. |
| `app/core/database.py` | Barcha SQL so‘rovlar (faqat parametrlangan), jadvallar va eski bazani yangilash (migratsiya). |
| `app/core/auth.py` | Parollar (PBKDF2), sessiyalar, CSRF, pochta kodlari, telefonni normallashtirish. |
| `app/core/notifications.py` | Bildirishnomalar va ularning Telegram’dagi nusxasi. |
| `app/core/student_stats.py` | O‘qituvchi uchun o‘quvchilar statistikasi: davrlar, o‘zgarish, zaif fanlar, kunlik lenta. |
| `app/i18n/` | Ikki tilli interfeys: rus matni — kalit, qozoqcha (`kk.py`) — qiymat; shablonlarni avtomatik tarjima qilish. |
| `app/generators/` | Hisob-kitob savollari shablonlari va faktlar jadvallaridan savollar (rus va qozoq tillarida). |
| `app/telegram_bot.py` | Telegram-bot: faqat standart kutubxona (`urllib`). |
| `data/questions/` | Savollar JSON’da; `kk/` papkasida — ularning qozoqcha tarjimasi. |
| `server/` | Serverga joylash: systemd xizmatlari, Caddy (HTTPS), `setup.sh`, `update.sh`, zaxira nusxalar (`python3 -m server.backup`), nosozlik xabarlari (`python3 -m server.notify`), `--share` tunneli. |
| `tests/` | Avtomatik testlar. |

---

## Ballar qanday hisoblanadi va test qanday yig‘iladi

ENT formati `app/config.py` da kvotalar orqali tasvirlangan — umumiy sonlar qo‘lda yozilmaydi, kvotalardan hisoblanadi:

| Bo‘lim | Topshiriqlar | Ball |
|---|---|---|
| Qozog‘iston tarixi (majburiy) | 20 ta bitta javobli | 20 |
| Matematik savodxonlik (majburiy) | 10 ta bitta javobli | 10 |
| O‘qish savodxonligi (majburiy) | 10 ta matn asosidagi | 10 |
| 1-profil fan | 25 bitta javobli + 5 kontekstli + 5 moslashtirish + 5 ko‘p javobli | 50 |
| 2-profil fan | xuddi shunday | 50 |
| **Jami** | **120** | **140** |

- Bitta javobli va kontekstli topshiriq — **1 ball**.
- Moslashtirish va ko‘p javobli topshiriq — xatosiz bo‘lsa **2 ball**, bitta xato bo‘lsa **1 ball**, aks holda 0.
- Har bir fan bo‘yicha savollar bankdan tasodifiy tanlanadi: avval o‘quvchi hali ko‘rmagan savollar.
  Savollar va javob variantlari aralashtiriladi (variantlar tartibi har bir urinish uchun saqlanadi).
- O‘quvchi faqat o‘z **o‘qitish tilidagi** savollarni oladi. «Til va adabiyot» profil juftligi o‘qitish
  tiliga bog‘liq: qozoq tilida — «Qozoq tili + Qozoq adabiyoti», rus tilida — «Rus tili + Rus adabiyoti».
- Vaqt: to‘liq test uchun 240 daqiqa; muddat serverda saqlanadi, vaqt tugaganda test avtomatik yakunlanadi.
- Bankda savol yetishmasa, test mavjud savollardan, vaqtni mutanosib qisqartirgan holda yig‘iladi va bu ochiq ko‘rsatiladi.

---

## Dizayn tizimi

Butun ko‘rinish bitta `app/web/static/style.css` faylida, ranglar CSS o‘zgaruvchilari orqali.
Qoida: **3 ta rang + neytral ohanglar**, gradientlarsiz; matn kontrasti ikkala mavzuda ham kamida 4.5:1 (WCAG AA).

| Vazifa | Yorug‘ mavzu | Qorong‘i mavzu |
|---|---|---|
| Fon | `#F6F7FB` | `#0A0D24` |
| Kartochkalar | `#FFFFFF` | `#141A3D` (ikkinchi fon `#1C2350`) |
| Chegaralar | `#E1E4F0` | `#252C5A` |
| Matn / xira matn | `#0B1033` / `#4A5175` | `#F2F4FF` / `#A7AECF` |
| Ko‘k urg‘u (tugmalar, katta bloklar) | `#2B3CFF` (hover `#1F2BD9`) | `#2B3CFF`; ko‘k matn va raqamlar — `#8D97FF` |
| Sariq (faqat asosiy tugma va kichik urg‘ular, ekranning ≤10%) | `#FFD60A`, ustidagi matn `#0B1033` | `#FFD60A` |
| Yashil / qizil | faqat «to‘g‘ri / noto‘g‘ri» | faqat «to‘g‘ri / noto‘g‘ri» |

- **Shriftlar**: Montserrat 700/800/900 — sarlavhalar va katta raqamlar, Inter 400/600 — matn. Ikkalasi ham
  kirill va qozoq harflari bilan, `app/web/static/fonts/` ichida (woff2 + OFL litsenziyasi), `font-display: swap`;
  tashqi havolalar yo‘q.
- **Mavzu**: standart holatda «avto» (`prefers-color-scheme`); sarlavhadagi **☀ / ☾ / avto** havolalari
  (`/theme/light|dark|auto`) cookie qo‘yadi, server `<html>` ga `data-theme` yozadi, CSS esa o‘zgaruvchilarni
  almashtiradi — JavaScript’siz.
- **Komponentlar**: yumaloqligi 40px bo‘lgan katta ko‘k blok (aylana bezaklar, sariq stiker, ±2° burilgan
  kartochkalar), katta ko‘k raqamli statistika kartochkalari, «bento» to‘ri, qizil/yashil plashkali savol tahlili,
  o‘qituvchilar uchun to‘q blok. Tugmalar 12–16px, kartochkalar 24–28px yumaloqlikda.
- Test vaqtida — xotirjam ko‘rinish: rang kam, taymer va navigatsiya aniq ko‘rinadi. Reklama test sahifalarida hech qachon chiqmaydi.
- 375 / 768 / 1280 px kengliklarda tekshirilgan; uzun qozoqcha so‘zlar maketni buzmaydi.

---

## Xavfsizlik

- **Parollar** faqat xesh ko‘rinishida saqlanadi: PBKDF2-SHA256, har bir foydalanuvchi uchun alohida «tuz».
- **Sessiya** cookie’sida tasodifiy token; bazada faqat uning SHA-256 xeshi. Cookie — `HttpOnly`, `SameSite=Lax`
  (HTTPS serverda — `Secure`).
- **CSRF**: har bir POST-forma token bilan tekshiriladi — tizimga kirgan foydalanuvchida sessiya tokeni,
  mehmonda (kirish, ro‘yxatdan o‘tish, parolni tiklash formalari) `HttpOnly` cookie’dagi token.
- **Parolni tanlab topishdan himoya**: bitta login bo‘yicha 15 daqiqada 10 ta noto‘g‘ri urinishdan so‘ng
  kirish vaqtincha yopiladi; pochta kodini kiritishga 5 ta urinish beriladi, kodni qayta yuborish — daqiqasiga bir marta.
- **CSP** (Content-Security-Policy) har qanday skriptni va tashqi resurslarni taqiqlaydi (`default-src 'none'`, shriftlar va stillar faqat o‘z saytidan); saytda JavaScript yo‘q.
- **SQL in’ektsiyalardan himoya**: barcha so‘rovlar faqat parametrlangan.
- **XSS’dan himoya**: shablonlarga qo‘yiladigan har bir qiymat HTML-ekranlanadi.
- Kirish huquqlari har bir so‘rovda tekshiriladi: o‘qituvchi faqat o‘z maktabini, o‘quvchi faqat o‘z urinishlarini ko‘radi.
- Elektron pochta kodlari va Telegram orqali kirish havolalari bir martalik, muddatli; bazada faqat xeshi saqlanadi.
- Maxfiy kalitlar (Telegram tokeni, SMTP, Google) faqat `.env` faylida — u git’ga tushmaydi.

---

## Ishga tushirish (3 ta buyruq)

```bash
git clone https://github.com/isamatovismail-svg/ENT_MASTER.git && cd ENT_MASTER
python3 seed.py        # savollarni bazaga yuklash (rus va qozoq tillarida)
python3 run.py         # sayt (va .env da token bo‘lsa — Telegram-bot)
```

So‘ng brauzerda **http://localhost:8000** manzilini oching.

Telegram-bot, pochta (SMTP) va Google orqali kirish ixtiyoriy: `.env.example` faylini `.env` ga nusxalab,
kalitlarni yozing.

### Saytni internet orqali ko‘rsatish (bepul, akkauntsiz)

```bash
python3 run.py --share
```

Sayt, bot va **Cloudflare Quick Tunnel** ishga tushadi; terminalda `https://….trycloudflare.com` ko‘rinishidagi
vaqtinchalik ommaviy havola katta qilib chiqadi — uni o‘qituvchiga yuboring. Ko‘rsatishni o‘chirish uchun
terminalda **Ctrl+C** bosing: sayt, bot va tunnel birga to‘xtaydi. Buning uchun bir marta Cloudflare’ning
rasmiy `cloudflared` paketini o‘rnatish kerak.

Doimiy serverga joylash (Ubuntu, systemd, Caddy orqali HTTPS, zaxira nusxalar) — `server/` papkasida:
`sudo bash server/setup.sh <domen>`, yangilash — `sudo bash server/update.sh`. Zaxira nusxa qo‘lda:
`python3 -m server.backup`.

---

## Testlar

```bash
python3 -m unittest            # barcha testlar (206 ta)
python3 -m unittest -v tests.test_theme
```

Testlar har birida alohida vaqtinchalik bazadan foydalanadi, haqiqiy serverni ishga tushirib sahifalarni
«brauzer» kabi tekshiradi, Telegram va pochtaga hech narsa yubormaydi. Ular quyidagilarni tekshiradi:
baholash qoidalari, testni yig‘ish, har bir juftlik va har bir til uchun to‘liq 120 ta topshiriqli test,
kirish huquqlari (har bir marshrut), CSRF (har bir POST), kirish urinishlari chegarasi, uzun va
xavfli kiritmalar, vaqt tugagandan keyingi javoblar, ikki marta bosish, bo‘sh savollar banki,
o‘qituvchi kabineti, bildirishnomalar, mavzu almashtirgich va shriftlar, qozoqcha sahifalarda ruscha matn
qolmaganligi, qozoqcha tarjimada javoblar, raqamlar va formulalar o‘zgarmaganligi.

---

## Кратко на русском

**ENT MASTER** — сайт и Telegram-бот для подготовки к ЕНТ: пробный тест в официальном формате (120 заданий,
140 баллов, 4 часа), тренировки по 16 предметам, разбор каждой ошибки, кабинет учителя, русский и казахский
языки, светлая и тёмная тема. Только Python (стандартная библиотека), HTML и CSS — без JavaScript и сторонних
пакетов. Запуск: `python3 seed.py`, затем `python3 run.py` и http://localhost:8000; показ через интернет —
`python3 run.py --share`. Тесты: `python3 -m unittest`.
