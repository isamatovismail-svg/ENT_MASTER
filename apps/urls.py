from apps import admin, views
from apps.http import path


urlpatterns = [
    path("/", views.home, name="home", methods=("GET",)),
    path("/register", views.register, name="register"),
    path("/login", views.login, name="login"),
    path("/logout", views.logout, name="logout", methods=("POST",)),
    path("/tg/login", views.telegram_login, name="telegram_login"),
    path("/lang/<code>", views.switch_language, name="language", methods=("GET",)),
    path("/theme/<code>", views.switch_theme, name="theme", methods=("GET",)),

    path("/dashboard", views.dashboard, name="dashboard", methods=("GET",)),
    path("/history", views.history, name="history", methods=("GET",)),
    path("/profile", views.profile, name="profile"),
    path("/profile/language", views.profile_language, name="profile_language", methods=("POST",)),

    path("/mock", views.choose_pair, name="mock", methods=("GET",)),
    path("/mock/start", views.start_mock, name="start_mock", methods=("POST",)),
    path("/practice", views.choose_practice, name="practice", methods=("GET",)),
    path("/practice/start", views.start_practice, name="start_practice", methods=("POST",)),
    path("/practice/<int:attempt_id>", views.practice_question, name="practice_question"),
    path("/practice/<int:attempt_id>/review/<int:number>", views.practice_review, name="practice_review",
         methods=("GET",)),
    path("/attempt/<int:attempt_id>/finish", views.finish, name="finish"),
    path("/attempt/<int:attempt_id>/<subject>", views.section, name="section"),
    path("/result/<int:attempt_id>", views.result, name="result", methods=("GET",)),

    path("/ad/<int:banner_id>", views.ad_click, name="ad_click", methods=("GET",)),
    path("/ad/<int:banner_id>/image", views.ad_image, name="ad_image", methods=("GET",)),

    path("/admin", admin.dashboard, name="admin", methods=("GET",)),
    path("/admin/questions", admin.questions, name="admin_questions", methods=("GET",)),
    path("/admin/questions/new", admin.question_new, name="admin_question_new"),
    path("/admin/questions/<int:question_id>/edit", admin.question_edit, name="admin_question_edit"),
    path("/admin/questions/<int:question_id>/delete", admin.question_delete, name="admin_question_delete"),
    path("/admin/topics", admin.topics_report, name="admin_topics", methods=("GET",)),
    path("/admin/banners", admin.banners, name="admin_banners", methods=("GET",)),
    path("/admin/banners/new", admin.banner_new, name="admin_banner_new"),
    path("/admin/banners/<int:banner_id>/edit", admin.banner_edit, name="admin_banner_edit"),
    path("/admin/banners/<int:banner_id>/delete", admin.banner_delete, name="admin_banner_delete", methods=("POST",)),
    path("/admin/users", admin.users, name="admin_users", methods=("GET",)),
    path("/admin/users/<int:user_id>", admin.user_detail, name="admin_user", methods=("GET",)),
    path("/admin/users/<int:user_id>/password", admin.user_password, name="admin_user_password", methods=("POST",)),
    path("/admin/users/<int:user_id>/attempts/<int:attempt_id>", admin.user_attempt, name="admin_attempt",
         methods=("GET",)),
]
