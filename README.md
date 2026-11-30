# ENT MASTER

**ENT MASTER** — Qozog'iston bitiruvchilari uchun ENTga tayyorgarlik sayti.

**ENT** (Единое национальное тестирование) — Qozog'istondagi yagona milliy test: maktabni bitirish va
oliy o'quv yurtiga kirish imtihoni. Unda **5 ta fan**, **120 ta savol**, maksimal **140 ball** va
**4 soat** vaqt beriladi. 3 ta fan hamma uchun majburiy (Qozog'iston tarixi, matematik savodxonlik,
o'qish savodxonligi), 2 tasini o'quvchi juft profil fan sifatida o'zi tanlaydi.

ENT MASTER shu formatni to'liq takrorlaydi: o'quvchi haqiqiy imtihondagidek sinov ENT topshiradi,
alohida fanlar bo'yicha qisqa trenirovka qiladi, har bir xatosining tushuntirishini ko'radi va
natijalari tarixini kuzatib boradi.

## Skrinshotlar

**Bosh sahifa**

![Bosh sahifa](.github/screenshots/01-bosh-sahifa.png)

**Trenirovka — fan tanlash**

![Trenirovka](.github/screenshots/02-trenirovka.png)

**Sinov ENT — juft fanlarni tanlash**

![Sinov ENT](.github/screenshots/03-sinov-ent.png)

## Imkoniyatlar

- **Sinov ENT** — juft profil fanlarni tanlab, haqiqiy format bo'yicha to'liq test: 120 savol, 140 ball,
  4 soatlik taymer. Test davomida to'g'ri javoblar ko'rsatilmaydi.
- **Trenirovka** — bitta fan bo'yicha 10 ta tasodifiy savol; har bir javobdan keyin darhol
  to'g'ri yoki noto'g'riligi va tushuntirish ko'rsatiladi.
- **Natijalar va xatolar tahlili** — har bir fan bo'yicha ball, o'quvchining javobi, to'g'ri javob va
  tushuntirish; zaif mavzular alohida ko'rsatiladi.
- **Tarix** — barcha urinishlar va ballar ro'yxati.
- **Ikki til** — butun interfeys va savollar rus va qozoq tillarida.
- **Yorug' va qorong'i mavzu** — qo'lda tanlash yoki tizim sozlamasiga qarab avtomatik.
- **Telegram bot** — botning o'zida trenirovka (`/train`), oxirgi natijalar (`/results`) va saytga
  bir martalik havola bilan kirish (`/login`).
- **Admin panel** — savollarni qo'shish, tahrirlash va o'chirish, foydalanuvchilar va ularning
  urinishlari, mavzular bo'yicha statistika, reklama bannerlari.

## Rollar

- **O'quvchi** — ro'yxatdan o'tadi (ism, telefon yoki pochta, parol), test va trenirovka topshiradi,
  natijalari va tarixini ko'radi.
- **Admin** — admin panel orqali savollar banki, foydalanuvchilar va bannerlarni boshqaradi.

## Savollar banki

Jami **15 529 ta** savol:

| Til | Savollar soni |
|---|---|
| Rus tili (ru) | 8 908 |
| Qozoq tili (kk) | 5 885 |
| Ingliz tili (en) | 736 |

Savollar ikki manbadan olinadi: qo'lda yozilgan JSON fayllar (`data/questions/`) va berilgan
shablonlar bo'yicha savol hamda tushuntirish yaratadigan generatorlar (`apps/generators/`).
Har bir savol ENT rasmiy mavzulariga bog'langan va javob variantlari har safar aralashtiriladi.

## Texnologiyalar

- **Faqat Python standart kutubxonasi** (Python 3.11+): `http.server`, `sqlite3`, `hashlib`
  (PBKDF2 bilan parol xeshlash), `secrets`, `email` (fayl yuklash), `urllib` (Telegram API),
  `unittest` va boshqalar.
- **HTML va CSS** — o'z shablon dvigateli orqali; JavaScript yo'q.
- **SQLite** — ma'lumotlar bazasi.
- Hech qanday framework yoki `pip install` kerak emas.

## Ishga tushirish

```bash
git clone https://github.com/isamatovismail-svg/ENT_MASTER.git
cd ENT_MASTER
cp .env.example .env
python3 run.py seed
python3 run.py
```

So'ng brauzerda oching: <http://localhost:8000>

`.env` faylida Telegram bot tokenini (`TELEGRAM_BOT_TOKEN`) ko'rsatish mumkin; tokensiz sayt ishlayveradi.

| Vazifa | Buyruq |
|---|---|
| Saytni internetga ko'rsatish (Cloudflare havola, `cloudflared` kerak) | `python3 run.py --share` |
| Foydalanuvchini admin qilish | `python3 run.py admin <telefon yoki pochta>` |
| Adminlikni olib tashlash | `python3 run.py admin <telefon yoki pochta> --revoke` |
| Faqat sayt yoki faqat bot | `python3 run.py site` / `python3 run.py bot` |
| Testlar | `python3 -m unittest tests` |

## Loyiha tuzilishi

```
run.py                    sayt + botni ishga tushirish va seed, admin buyruqlari
Makefile                  qisqa buyruqlar: make run, make seed, make test, make share
tests.py                  barcha testlar (unittest)
.env.example              sozlamalar namunasi
root/settings.py          barcha sozlamalar va ENT formati (fanlar, savollar soni, ballar)
root/server.py            HTTP server, so'rovlarni yo'naltirish, xavfsizlik sarlavhalari
server/launcher.py        sayt va botni birga ishga tushirish, Cloudflare havolasi
apps/urls.py              manzillar ro'yxati
apps/views.py             o'quvchi sahifalari
apps/admin.py             admin panel sahifalari
apps/forms.py             formalar va ularni tekshirish
apps/models.py            ma'lumotlar bazasi bilan ishlash (barcha SQL)
apps/ent.py               ENT mantiqi: test yig'ish, ball hisoblash
apps/auth.py              kirish, sessiyalar, CSRF himoyasi
apps/http.py              so'rov, javob va manzil yasash
apps/template_engine.py   HTML shablon dvigateli
apps/translations.py      rus va qozoq tillari lug'ati
apps/telegram_bot.py      Telegram bot
apps/seed.py              savollarni bazaga yuklash
apps/topics.py            ENT rasmiy mavzulari
apps/generators/          savol generatorlari (har bir fan uchun)
data/questions/           qo'lda yozilgan savollar (JSON; kk/ — qozoq tilida)
templates/                HTML shablonlar (templates/admin/ — admin panel)
static/style.css          dizayn: yorug' va qorong'i mavzu
static/fonts/             Inter va Montserrat shriftlari
.github/screenshots/      README uchun skrinshotlar
```

## Muallif

**Isamatov Ismailjan**
