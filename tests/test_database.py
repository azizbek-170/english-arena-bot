"""Haqiqiy PostgreSQL bilan integratsion testlar.

TEST_DATABASE_URL berilmasa o'tkazib yuboriladi (CI'da Postgres servisi bilan ishlaydi).
"""

import os

import pytest

TEST_DB = os.getenv("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not TEST_DB, reason="TEST_DATABASE_URL berilmagan")


@pytest.fixture
async def db(monkeypatch):
    from bot import database

    monkeypatch.setattr(database, "DATABASE_URL", TEST_DB)
    database.init_db()
    with database.get_connection() as conn:
        conn.execute("TRUNCATE results, questions, arenas, users RESTART IDENTITY CASCADE")
    await database.open_pool(min_size=1, max_size=2)
    yield database
    await database.close_pool()


async def test_get_user_by_login_normalizes(db):
    await db.create_user("Ali", "O‘g‘il  Ali", "secret1")
    found = await db.get_user_by_login("o'g'il ali")
    assert found and found["name"] == "Ali"
    assert await db.get_user_by_login("  OʻGʻIL Ali ") is not None
    assert await db.get_user_by_login("nobody") is None


async def test_login_index_is_used_in_plan(db):
    from psycopg import sql

    query = sql.SQL("EXPLAIN SELECT * FROM users WHERE {expr} = %s").format(expr=db._LOGIN_NORM_SQL)
    async with db._get_pool().connection() as conn:
        await conn.execute("SET enable_seqscan = off")
        cur = await conn.execute(query, ("ali",))
        plan = " ".join(r["QUERY PLAN"] for r in await cur.fetchall())
    assert "users_login_norm_idx" in plan


async def test_password_roundtrip(db):
    user = await db.create_user("Vali", "vali", "p@ss")
    assert await db.verify_password_async("p@ss", user["password"])
    assert not await db.verify_password_async("wrong", user["password"])
    updated = await db.update_user(user["id"], password="new")
    assert await db.verify_password_async("new", updated["password"])


async def test_arena_question_result_flow(db):
    arena = await db.create_arena("Test", "", "B1")
    added = await db.add_questions_bulk(
        arena["id"],
        [
            {"uz": "olma", "en": "apple", "options": ["apple", "pear", "plum", "fig"]},
            {"uz": "olma", "en": "apple", "options": ["apple", "pear", "plum", "fig"]},
        ],
    )
    assert added == 1  # dublikat o'tkazib yuboriladi
    questions = await db.list_questions(arena["id"])
    q = questions[0]
    assert q[f"opt_{q['correct']}"] == "apple"

    user = await db.ensure_public_user(555, "Test")
    await db.save_result(user["id"], arena["id"], 6, 12, 50.0, "-")
    stats = await db.get_user_stats(user["id"])
    assert stats["attempts"] == 1
    toggled = await db.toggle_arena(arena["id"])
    assert toggled["is_open"] is False
