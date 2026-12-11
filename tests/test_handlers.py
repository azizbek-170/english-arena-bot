"""Handlerlarni soxta Telegram obyektlari bilan tekshirish (tarmoq va DB'siz)."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from conftest import ADMIN_ID

import main
from bot.handlers import admin as admin_h
from bot.handlers import start as start_h
from bot.security import LoginLimiter


def make_callback_update(user_id, data):
    query = SimpleNamespace(data=data, answer=AsyncMock(), edit_message_text=AsyncMock())
    return SimpleNamespace(
        callback_query=query,
        effective_user=SimpleNamespace(id=user_id, first_name="T"),
        effective_chat=SimpleNamespace(id=user_id, send_message=AsyncMock()),
        message=None,
    )


def make_text_update(user_id, text):
    message = SimpleNamespace(text=text, reply_text=AsyncMock(), delete=AsyncMock())
    return SimpleNamespace(
        callback_query=None,
        effective_user=SimpleNamespace(id=user_id, first_name="T"),
        effective_chat=SimpleNamespace(id=user_id, send_message=AsyncMock()),
        message=message,
    )


@pytest.mark.parametrize(
    "data,handler",
    [
        ("adel_yes:1", "arena_delete"),
        ("udel_yes:1", "user_delete"),
        ("qdel:1:1", "question_delete"),
        ("user_list", "users_list"),
        ("udetail:1", "user_detail"),
        ("uedit_pass:1", "user_edit_start"),
        ("atoggle:1", "arena_toggle"),
    ],
)
async def test_regular_user_cannot_trigger_admin_callbacks(monkeypatch, data, handler):
    spy = AsyncMock()
    monkeypatch.setattr(admin_h, handler, spy)
    update = make_callback_update(42, data)
    await main.callback_router(update, SimpleNamespace(user_data={}))
    spy.assert_not_called()
    update.callback_query.answer.assert_awaited_once()
    assert update.callback_query.answer.await_args.kwargs.get("show_alert") is True


async def test_admin_can_trigger_admin_callbacks(monkeypatch):
    spy = AsyncMock()
    monkeypatch.setattr(admin_h, "arena_delete", spy)
    update = make_callback_update(ADMIN_ID, "adel_yes:7")
    await main.callback_router(update, SimpleNamespace(user_data={}))
    spy.assert_awaited_once()
    assert spy.await_args.args[2] == 7


async def test_admin_text_flow_blocked_for_regular_user(monkeypatch):
    spy = AsyncMock()
    monkeypatch.setitem(main.TEXT_FLOWS, "edit_pass", spy)
    update = make_text_update(42, "hacked")
    context = SimpleNamespace(user_data={"flow": "edit_pass", "edit_user_id": 1})
    await main.text_router(update, context)
    spy.assert_not_called()
    assert context.user_data["flow"] is None


@pytest.fixture
def limiter(monkeypatch):
    lim = LoginLimiter(max_attempts=2, window=60, lockout=60)
    monkeypatch.setattr(start_h, "login_limiter", lim)
    return lim


async def test_password_message_deleted_and_attempts_limited(monkeypatch, limiter):
    monkeypatch.setattr(start_h.db, "get_user_by_login", AsyncMock(return_value=None))

    context = SimpleNamespace(user_data={"flow": "reg_password", "reg": {"login": "ali"}})
    update = make_text_update(42, "wrong1")
    await start_h.handle_reg_password(update, context)
    update.message.delete.assert_awaited_once()
    assert "Qolgan urinishlar: 1" in update.effective_chat.send_message.await_args.args[0]
    assert context.user_data["flow"] == "reg_login"

    context.user_data.update(flow="reg_password", reg={"login": "ali"})
    update = make_text_update(42, "wrong2")
    await start_h.handle_reg_password(update, context)
    update.message.delete.assert_awaited_once()
    assert "Juda ko'p" in update.effective_chat.send_message.await_args.args[0]
    assert context.user_data["flow"] is None

    # Bloklangan paytda to'g'ri parol ham tekshirilmaydi
    lookup = AsyncMock()
    monkeypatch.setattr(start_h.db, "get_user_by_login", lookup)
    context.user_data.update(flow="reg_password", reg={"login": "ali"})
    update = make_text_update(42, "right")
    await start_h.handle_reg_password(update, context)
    lookup.assert_not_called()
    update.message.delete.assert_awaited_once()


async def test_successful_login_resets_limiter(monkeypatch, limiter):
    from bot import database

    user = {
        "id": 5, "name": "Ali", "registered": False, "telegram_id": None,
        "password": database.hash_password("ok"),
    }
    monkeypatch.setattr(start_h.db, "get_user_by_login", AsyncMock(return_value=user))
    register = AsyncMock()
    monkeypatch.setattr(start_h.db, "register_user", register)

    limiter.register_failure(42)
    context = SimpleNamespace(user_data={"flow": "reg_password", "reg": {"login": "ali"}})
    update = make_text_update(42, "ok")
    await start_h.handle_reg_password(update, context)
    register.assert_awaited_once_with(5, 42)
    update.message.delete.assert_awaited_once()
    assert limiter.register_failure(42) == 1  # hisob nolga qaytgan
