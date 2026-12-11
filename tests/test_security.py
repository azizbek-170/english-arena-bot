import re
from pathlib import Path

from conftest import ADMIN_ID

from bot.security import (
    PUBLIC_CALLBACKS,
    PUBLIC_FLOWS,
    LoginLimiter,
    callback_allowed,
    flow_allowed,
)

ROOT = Path(__file__).resolve().parent.parent
USER_ID = 42

ADMIN_ONLY_CALLBACKS = [
    "adm_menu", "adm_users", "adm_stats", "adm_export_results",
    "arena_add", "arena_list", "arena", "atoggle", "adel", "adel_yes",
    "qadd", "qlist", "qdel", "qedit", "qef", "qexport", "qimport", "qsearch",
    "aivocab", "booksrc", "bookq", "bookall", "bookarenas", "bookarenas_yes",
    "user_list", "user_add", "udetail", "uresults", "urexport",
    "uedit_name", "uedit_login", "uedit_pass", "udel", "udel_yes",
]


def test_admin_callbacks_blocked_for_regular_user():
    for head in ADMIN_ONLY_CALLBACKS:
        assert not callback_allowed(head, USER_ID), head
        assert callback_allowed(head, ADMIN_ID), head


def test_unknown_callbacks_default_to_admin_only():
    assert not callback_allowed("something_new", USER_ID)
    assert not callback_allowed("", USER_ID)


def test_public_callbacks_open_for_everyone():
    for head in PUBLIC_CALLBACKS:
        assert callback_allowed(head, USER_ID)


def test_every_routed_callback_is_classified():
    """main.py dagi har bir callback yo ochiq ro'yxatda, yo admin ro'yxatida bo'lishi kerak."""
    source = (ROOT / "main.py").read_text(encoding="utf-8")
    heads = set(re.findall(r'head == "([^"]+)"', source))
    assert heads, "main.py dan callback'lar topilmadi"
    user_facing = {"play", "qans", "eng_arenas", "my_results", "leaderboard", "cancel_arena_cb"}
    assert user_facing <= PUBLIC_CALLBACKS
    # Admin'ga tegishli prefixlar hech qachon ochiq bo'lmasligi kerak
    for head in heads - PUBLIC_CALLBACKS:
        assert not callback_allowed(head, USER_ID)


def test_flows():
    assert PUBLIC_FLOWS == {"reg_login", "reg_password"}
    for flow in ("edit_pass", "u_password", "q_uz", "arena_title", "q_import_csv"):
        assert not flow_allowed(flow, USER_ID)
        assert flow_allowed(flow, ADMIN_ID)
    assert flow_allowed("reg_password", USER_ID)


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def test_login_limiter_locks_after_max_attempts():
    clock = FakeClock()
    limiter = LoginLimiter(max_attempts=3, window=60, lockout=300, clock=clock)
    assert limiter.retry_after(1) == 0
    assert limiter.register_failure(1) == 2
    assert limiter.register_failure(1) == 1
    assert limiter.register_failure(1) == 0
    assert 0 < limiter.retry_after(1) <= 301
    # Boshqa foydalanuvchiga ta'sir qilmaydi
    assert limiter.retry_after(2) == 0


def test_login_limiter_unlocks_after_lockout():
    clock = FakeClock()
    limiter = LoginLimiter(max_attempts=2, window=60, lockout=300, clock=clock)
    limiter.register_failure(1)
    limiter.register_failure(1)
    clock.now += 301
    assert limiter.retry_after(1) == 0
    assert limiter.register_failure(1) == 1


def test_login_limiter_forgets_old_failures():
    clock = FakeClock()
    limiter = LoginLimiter(max_attempts=3, window=60, lockout=300, clock=clock)
    limiter.register_failure(1)
    limiter.register_failure(1)
    clock.now += 61
    assert limiter.register_failure(1) == 2


def test_login_limiter_reset_on_success():
    limiter = LoginLimiter(max_attempts=3)
    limiter.register_failure(1)
    limiter.register_failure(1)
    limiter.reset(1)
    assert limiter.register_failure(1) == 2
