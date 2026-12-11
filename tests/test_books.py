"""Essential 1 kitob ma'lumotlari va undan savol yasash."""

import re
from types import SimpleNamespace
from unittest.mock import AsyncMock

from conftest import ADMIN_ID

import main
from bot.books import (
    QTYPE_ORDER,
    build_question_items,
    build_unit_items_all_types,
    get_book,
    unit_arena_title,
)
from bot.handlers import admin as admin_h


def _units():
    return get_book("essential1")["units"]


def test_all_30_units_have_20_complete_words():
    units = _units()
    assert [u["unit"] for u in units] == list(range(1, 31))
    for u in units:
        assert len(u["words"]) == 20, u["unit"]
        for w in u["words"]:
            for key in ("word", "definition", "uz", "example"):
                assert w[key].strip(), (u["unit"], w["word"], key)


def test_words_are_unique_across_book():
    words = [w["word"].lower() for u in _units() for w in u["words"]]
    assert len(words) == len(set(words)) == 600


def test_example_contains_word_and_definition_does_not_leak_it():
    for u in _units():
        for w in u["words"]:
            word = w["word"]
            assert re.search(rf"\b{re.escape(word)}\b", w["example"], re.IGNORECASE), word
            assert not re.search(rf"\b{re.escape(word)}\b", w["definition"], re.IGNORECASE), word


def test_every_unit_builds_all_three_question_types():
    for u in _units():
        built = dict(build_unit_items_all_types("essential1", u["unit"]))
        assert set(built) == set(QTYPE_ORDER), u["unit"]
        for qtype, items in built.items():
            assert len(items) == 20, (u["unit"], qtype)
            for item in items:
                assert len(item["options"]) == 4
                assert len(set(item["options"])) == 4
                assert item["en"] in item["options"]


def test_gap_prompts_hide_the_answer():
    for u in _units():
        for item in build_question_items("essential1", u["unit"], "gap"):
            assert "___" in item["uz"]
            assert not re.search(rf"\b{re.escape(item['en'])}\b", item["uz"], re.IGNORECASE)


def test_prompts_unique_per_type_across_book():
    """add_questions_bulk takrorni prompt bo'yicha tashlaydi: bitta arenada hech biri yo'qolmasin."""
    for qtype in QTYPE_ORDER:
        prompts = [
            item["uz"]
            for u in _units()
            for item in build_question_items("essential1", u["unit"], qtype)
        ]
        assert len(prompts) == len(set(prompts)), qtype


async def test_unit_arenas_created_once_and_reused(monkeypatch):
    book = get_book("essential1")
    existing = {unit_arena_title(book, 1): {"id": 1, "title": unit_arena_title(book, 1)}}
    created = []

    async def get_by_title(title):
        return existing.get(title)

    async def create(title, description, level):
        arena = {"id": len(existing) + 1, "title": title}
        existing[title] = arena
        created.append(title)
        return arena

    add_bulk = AsyncMock(return_value=20)
    monkeypatch.setattr(admin_h.db, "get_arena_by_title", get_by_title)
    monkeypatch.setattr(admin_h.db, "create_arena", create)
    monkeypatch.setattr(admin_h.db, "add_questions_bulk", add_bulk)

    query = SimpleNamespace(data="bookarenas_yes:essential1", answer=AsyncMock(), edit_message_text=AsyncMock())
    update = SimpleNamespace(
        callback_query=query,
        effective_user=SimpleNamespace(id=ADMIN_ID, first_name="A"),
        effective_chat=SimpleNamespace(id=ADMIN_ID, send_message=AsyncMock()),
        message=None,
    )
    await main.callback_router(update, SimpleNamespace(user_data={}))

    assert len(created) == 29  # Unit 1 arenasi allaqachon bor edi
    assert add_bulk.await_count == 30 * 3


def test_essential_button_reachable_from_admin_menu_and_arena_list():
    from bot import keyboards as kb

    def datas(markup):
        return [b.callback_data for row in markup.inline_keyboard for b in row]

    assert "bookarenas:essential1" in datas(kb.admin_menu())
    assert "bookarenas:essential1" in datas(kb.arenas_list_keyboard([]))
    assert "bookarenas:essential1" in datas(kb.arena_manage_menu())
