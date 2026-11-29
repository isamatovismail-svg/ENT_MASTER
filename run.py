import argparse
import sys

from apps import models, seed
from apps.forms import normalize_login


def make_admin(login, revoke):
    models.init_db()
    login = normalize_login(login)
    if not models.set_role(login, models.ROLE_USER if revoke else models.ROLE_ADMIN):
        print(f"Пользователь «{login}» не найден. Сначала зарегистрируйтесь на сайте.")
        return 1
    if revoke:
        print(f"Пользователь «{login}» больше не администратор.")
    else:
        print(f"Готово: «{login}» теперь администратор. Админка — http://localhost:8000/admin")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="ENT MASTER: сайт, Telegram-бот и служебные команды.")
    parser.add_argument("command", nargs="?", choices=("site", "bot", "seed", "admin"),
                        help="site — только сайт, bot — только бот, seed — загрузить вопросы, admin — роль админа")
    parser.add_argument("login", nargs="?", help="для admin: телефон или почта пользователя")
    parser.add_argument("--share", action="store_true", help="показать сайт через интернет (Cloudflare Quick Tunnel)")
    parser.add_argument("--revoke", action="store_true", help="для admin: снять роль администратора")
    parser.add_argument("--no-generated", action="store_true", help="для seed: только JSON, без генераторов")
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    if args.command == "site":
        from root.server import serve
        return serve()
    if args.command == "bot":
        from apps.telegram_bot import serve
        return serve()
    if args.command == "seed":
        return seed.main(with_generated=not args.no_generated)
    if args.command == "admin":
        if not args.login:
            parser.error("укажите логин: python run.py admin <телефон или почта>")
        return make_admin(args.login, args.revoke)
    from server.launcher import run_all
    return run_all(share=args.share)


if __name__ == "__main__":
    sys.exit(main())
