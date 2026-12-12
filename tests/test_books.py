"""Essential kitoblari ma'lumotlari va undan savol yasash."""

import re

import pytest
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


BOOK_IDS = ["essential1", "essential2", "essential3", "essential4", "essential5", "essential6"]

# Kitobning o'zida Essential 6, Unit 6 da 19 ta so'z bor.
SHORT_UNITS = {("essential6", 6): 19}


def _expected_words(book_id, unit):
    return SHORT_UNITS.get((book_id, unit), 20)


def _units(book_id):
    return get_book(book_id)["units"]


@pytest.mark.parametrize("book_id", BOOK_IDS)
def test_all_30_units_have_20_complete_words(book_id):
    units = _units(book_id)
    assert [u["unit"] for u in units] == list(range(1, 31))
    for u in units:
        assert len(u["words"]) == _expected_words(book_id, u["unit"]), u["unit"]
        for w in u["words"]:
            for key in ("word", "definition", "uz", "example"):
                assert w[key].strip(), (u["unit"], w["word"], key)


@pytest.mark.parametrize("book_id", BOOK_IDS)
def test_words_are_unique_across_book(book_id):
    words = [w["word"].lower() for u in _units(book_id) for w in u["words"]]
    expected = sum(_expected_words(book_id, n) for n in range(1, 31))
    assert len(words) == len(set(words)) == expected


@pytest.mark.parametrize("book_id", BOOK_IDS)
def test_example_contains_word_and_definition_does_not_leak_it(book_id):
    for u in _units(book_id):
        for w in u["words"]:
            word = w["word"]
            assert len(re.findall(rf"(?<!\w){re.escape(word)}(?!\w)", w["example"], re.IGNORECASE)) == 1, word
            assert not re.search(rf"(?<!\w){re.escape(word)}(?!\w)", w["definition"], re.IGNORECASE), word


@pytest.mark.parametrize("book_id", BOOK_IDS)
def test_every_unit_builds_all_three_question_types(book_id):
    for u in _units(book_id):
        built = dict(build_unit_items_all_types(book_id, u["unit"]))
        assert set(built) == set(QTYPE_ORDER), u["unit"]
        for qtype, items in built.items():
            assert len(items) == _expected_words(book_id, u["unit"]), (u["unit"], qtype)
            for item in items:
                assert len(item["options"]) == 4
                assert len(set(item["options"])) == 4
                assert item["en"] in item["options"]


@pytest.mark.parametrize("book_id", BOOK_IDS)
def test_gap_prompts_hide_the_answer(book_id):
    for u in _units(book_id):
        for item in build_question_items(book_id, u["unit"], "gap"):
            assert "___" in item["uz"]
            assert not re.search(re.escape(item["en"]), item["uz"], re.IGNORECASE)


@pytest.mark.parametrize("book_id", BOOK_IDS)
def test_prompts_unique_per_type_across_book(book_id):
    """add_questions_bulk takrorni prompt bo'yicha tashlaydi: bitta arenada hech biri yo'qolmasin."""
    for qtype in QTYPE_ORDER:
        prompts = [
            item["uz"]
            for u in _units(book_id)
            for item in build_question_items(book_id, u["unit"], qtype)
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

    for book_id in BOOK_IDS:
        data = f"bookarenas:{book_id}"
        assert data in datas(kb.admin_menu())
        assert data in datas(kb.arenas_list_keyboard([]))
        assert data in datas(kb.arena_manage_menu())
