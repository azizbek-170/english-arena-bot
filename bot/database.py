"""PostgreSQL bilan ishlash: jadvallar, userlar, arenalar, savollar va natijalar."""

import asyncio
import hashlib
import json
import logging
import random
import re
import secrets
from contextlib import closing

import psycopg
from psycopg import sql
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from .config import (
    DATABASE_URL,
    DB_HOST,
    DB_NAME,
    DB_PASSWORD,
    DB_PORT,
    DB_USER,
)
from .utils import normalize_answer

_PBKDF2_ROUNDS = 100_000
_APOSTROPHES = "\u2018\u2019\u02bb\u02bc\u201a\u2032\u0060\uff07"


logger = logging.getLogger(__name__)

_pool: AsyncConnectionPool | None = None


def normalize_login(value: str) -> str:
    """Apostrof/bo'shliq/katta-kichik harf farqini tekislaydi."""
    text = (value or "").strip()
    for char in _APOSTROPHES:
        text = text.replace(char, "'")
    text = text.replace("\u00a0", " ")
    return re.sub(r"\s+", " ", text).lower()


def _conninfo() -> str:
    if DATABASE_URL:
        return DATABASE_URL
    return psycopg.conninfo.make_conninfo(
        host=DB_HOST,
        port=DB_PORT,
        dbname=DB_NAME,
        user=DB_USER,
        password=DB_PASSWORD,
    )


def get_connection():
    """Sinxron ulanish: faqat ishga tushishdagi migratsiyalar uchun."""
    return psycopg.connect(_conninfo())


async def open_pool(min_size: int = 1, max_size: int = 5):
    """Async ulanishlar pool'ini ochadi (bot ishga tushganda bir marta)."""
    global _pool
    if _pool is not None:
        return _pool
    _pool = AsyncConnectionPool(
        _conninfo(),
        min_size=min_size,
        max_size=max_size,
        open=False,
        # PgBouncer (transaction mode) bilan muammo bo'lmasligi uchun
        # server-side prepared statement'larni o'chirib qo'yamiz.
        kwargs={"prepare_threshold": None, "row_factory": dict_row},
        # Bepul hostinglar uzoq turgan ulanishlarni uzib qo'yadi: berishdan oldin tekshiramiz.
        check=AsyncConnectionPool.check_connection,
        max_idle=300,
    )
    await _pool.open(wait=True, timeout=30)
    logger.info("DB pool ochildi (min=%s, max=%s)", min_size, max_size)
    return _pool


async def close_pool():
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None


def _get_pool() -> AsyncConnectionPool:
    if _pool is None:
        raise RuntimeError("DB pool ochilmagan: avval open_pool() chaqiring")
    return _pool


def _target_db_name() -> str:
    """Ulkanish satridagi baza nomi (yoki DB_NAME)."""
    if DATABASE_URL:
        from urllib.parse import urlsplit

        return urlsplit(DATABASE_URL).path.lstrip("/") or DB_NAME
    return DB_NAME


def _maintenance_connection():
    """Baza yo'q paytda 'postgres' bazasiga ulanish uchun."""
    if DATABASE_URL:
        from urllib.parse import urlsplit, urlunsplit

        parts = urlsplit(DATABASE_URL)
        url = urlunsplit((parts.scheme, parts.netloc, "/postgres", "", ""))
        return psycopg.connect(url, autocommit=True)
    return psycopg.connect(
        host=DB_HOST,
        port=DB_PORT,
        dbname="postgres",
        user=DB_USER,
        password=DB_PASSWORD,
        autocommit=True,
    )


def ensure_database_exists():
    """Baza hali yaratilmagan bo'lsa, avtomatik yaratadi."""
    try:
        get_connection().close()
        return
    except psycopg.OperationalError as exc:
        if "does not exist" not in str(exc):
            raise
    with closing(_maintenance_connection()) as conn, conn.cursor() as cur:
        cur.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(_target_db_name())))


async def _fetchone(query, params=None):
    async with _get_pool().connection() as conn:
        cur = await conn.execute(query, params or ())
        return await cur.fetchone()


async def _fetchall(query, params=None):
    async with _get_pool().connection() as conn:
        cur = await conn.execute(query, params or ())
        return await cur.fetchall()


async def _execute(query, params=None, returning=False):
    # pool.connection() blokdan chiqqanda tranzaksiyani o'zi commit qiladi
    async with _get_pool().connection() as conn:
        cur = await conn.execute(query, params or ())
        return await cur.fetchone() if returning else None


# --------------------------------------------------------------------------- #
# Parollarni xavfsiz saqlash (qo'shimcha kutubxonasiz)
# --------------------------------------------------------------------------- #
def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), bytes.fromhex(salt), _PBKDF2_ROUNDS
    ).hex()
    return f"pbkdf2_sha256${salt}${digest}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _algo, salt, digest = stored.split("$")
        candidate = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), bytes.fromhex(salt), _PBKDF2_ROUNDS
        ).hex()
        return secrets.compare_digest(candidate, digest)
    except (ValueError, TypeError):
        return False


async def hash_password_async(password: str) -> str:
    """PBKDF2 og'ir hisob: event loop'ni to'smaslik uchun alohida thread'da."""
    return await asyncio.to_thread(hash_password, password)


async def verify_password_async(password: str, stored: str) -> bool:
    return await asyncio.to_thread(verify_password, password, stored)


# --------------------------------------------------------------------------- #
# Jadvallarni yaratish
# --------------------------------------------------------------------------- #
def init_db():
    ensure_database_exists()
    with closing(get_connection()) as conn, conn.cursor() as cur:
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id           SERIAL PRIMARY KEY,
                telegram_id  BIGINT UNIQUE,
                name         TEXT NOT NULL,
                login        TEXT NOT NULL UNIQUE,
                password     TEXT NOT NULL,
                role         TEXT NOT NULL DEFAULT 'user',
                registered   BOOLEAN NOT NULL DEFAULT FALSE,
                created_at   TIMESTAMP NOT NULL DEFAULT NOW()
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS arenas (
                id           SERIAL PRIMARY KEY,
                title        TEXT NOT NULL,
                description  TEXT NOT NULL DEFAULT '',
                level        TEXT NOT NULL DEFAULT 'A1',
                is_open      BOOLEAN NOT NULL DEFAULT TRUE,
                created_at   TIMESTAMP NOT NULL DEFAULT NOW()
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS questions (
                id         SERIAL PRIMARY KEY,
                arena_id   INTEGER NOT NULL REFERENCES arenas(id) ON DELETE CASCADE,
                uz_word    TEXT NOT NULL,
                en_word    TEXT NOT NULL,
                opt_a      TEXT NOT NULL,
                opt_b      TEXT NOT NULL,
                opt_c      TEXT NOT NULL,
                opt_d      TEXT NOT NULL,
                correct       TEXT NOT NULL CHECK (correct IN ('a','b','c','d')),
                question_type TEXT NOT NULL DEFAULT 'vocab',
                created_at    TIMESTAMP NOT NULL DEFAULT NOW()
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS results (
                id           SERIAL PRIMARY KEY,
                user_id      INTEGER REFERENCES users(id) ON DELETE SET NULL,
                arena_id     INTEGER REFERENCES arenas(id) ON DELETE SET NULL,
                score        INTEGER NOT NULL,
                max_score    INTEGER NOT NULL,
                percentage   NUMERIC(5,2) NOT NULL,
                medal        TEXT NOT NULL,
                completed_at TIMESTAMP NOT NULL DEFAULT NOW()
            )
            """
        )
        # Eski bazaga yangi ustunni qo'shish (migratsiya)
        cur.execute(
            """
            SELECT 1 FROM information_schema.columns
            WHERE table_name = 'questions' AND column_name = 'question_type'
            """
        )
        if not cur.fetchone():
            cur.execute(
                "ALTER TABLE questions ADD COLUMN question_type TEXT NOT NULL DEFAULT 'vocab'"
            )
        cur.execute(
            """
            SELECT 1 FROM information_schema.columns
            WHERE table_name = 'users' AND column_name = 'quiz_state'
            """
        )
        if not cur.fetchone():
            cur.execute("ALTER TABLE users ADD COLUMN quiz_state TEXT")
        for col, ddl in [
            ("attempt_count", "ALTER TABLE questions ADD COLUMN attempt_count INTEGER NOT NULL DEFAULT 0"),
            ("wrong_count", "ALTER TABLE questions ADD COLUMN wrong_count INTEGER NOT NULL DEFAULT 0"),
        ]:
            cur.execute(
                """
                SELECT 1 FROM information_schema.columns
                WHERE table_name = 'questions' AND column_name = %s
                """,
                (col,),
            )
            if not cur.fetchone():
                cur.execute(ddl)
        # Login bo'yicha tez qidirish uchun normallashtirilgan ifodaga indeks
        cur.execute(
            sql.SQL("CREATE INDEX IF NOT EXISTS users_login_norm_idx ON users ({expr})").format(
                expr=_LOGIN_NORM_SQL
            )
        )
        conn.commit()


# normalize_login() ning SQL'dagi aynan o'xshashi (indeks ham shu ifoda bo'yicha).
_LOGIN_NORM_SQL = sql.SQL(
    "lower(btrim(regexp_replace(translate(login, {src}, {dst}), '\\s+', ' ', 'g')))"
).format(
    src=sql.Literal(_APOSTROPHES + "\u00a0"),
    dst=sql.Literal("'" * len(_APOSTROPHES) + " "),
)


# --------------------------------------------------------------------------- #
# Userlar
# --------------------------------------------------------------------------- #
async def get_user_by_telegram(telegram_id: int):
    return await _fetchone("SELECT * FROM users WHERE telegram_id = %s", (telegram_id,))


async def get_user_by_id(user_id: int):
    return await _fetchone("SELECT * FROM users WHERE id = %s", (user_id,))


async def save_quiz_state(telegram_id: int, quiz_state):
    payload = json.dumps(quiz_state, ensure_ascii=False, default=str) if quiz_state is not None else None
    await _execute("UPDATE users SET quiz_state = %s WHERE telegram_id = %s", (payload, telegram_id))


async def load_quiz_state(telegram_id: int):
    row = await _fetchone("SELECT quiz_state FROM users WHERE telegram_id = %s", (telegram_id,))
    if not row or not row.get("quiz_state"):
        return None
    try:
        return json.loads(row["quiz_state"])
    except Exception:
        return None


async def clear_quiz_state(telegram_id: int):
    await _execute("UPDATE users SET quiz_state = NULL WHERE telegram_id = %s", (telegram_id,))


async def get_user_by_login(login: str):
    """Loginni normallashtirilgan ko'rinishda qidiradi (indeks bo'yicha, butun jadvalni o'qimasdan)."""
    query = sql.SQL("SELECT * FROM users WHERE {expr} = %s ORDER BY id LIMIT 1").format(
        expr=_LOGIN_NORM_SQL
    )
    return await _fetchone(query, (normalize_login(login),))


async def list_users():
    return await _fetchall("SELECT * FROM users ORDER BY id")


async def ensure_admin(telegram_id: int, name: str):
    """Admin birinchi /start bosganda uni bazaga kiritadi yoki rolini tasdiqlaydi."""
    existing = await get_user_by_telegram(telegram_id)
    if existing:
        return await _execute(
            "UPDATE users SET role = 'admin', registered = TRUE WHERE id = %s RETURNING *",
            (existing["id"],),
            returning=True,
        )
    login = f"admin_{telegram_id}"
    if await get_user_by_login(login):
        login = f"admin_{telegram_id}_{secrets.token_hex(3)}"
    return await _execute(
        """
        INSERT INTO users (telegram_id, name, login, password, role, registered)
        VALUES (%s, %s, %s, %s, 'admin', TRUE)
        RETURNING *
        """,
        (telegram_id, name or "Admin", login, await hash_password_async(secrets.token_urlsafe(16))),
        returning=True,
    )


async def ensure_public_user(telegram_id: int, name: str):
    """Ommaviy foydalanuvchini /start bosishi bilanoq ro'yxatdan o'tkazadi."""
    existing = await get_user_by_telegram(telegram_id)
    if existing:
        if existing["registered"]:
            return existing
        return await _execute(
            "UPDATE users SET registered = TRUE WHERE id = %s RETURNING *",
            (existing["id"],),
            returning=True,
        )
    login = f"tg_{telegram_id}"
    if await get_user_by_login(login):
        login = f"tg_{telegram_id}_{secrets.token_hex(3)}"
    return await _execute(
        """
        INSERT INTO users (telegram_id, name, login, password, role, registered)
        VALUES (%s, %s, %s, %s, 'user', TRUE)
        RETURNING *
        """,
        (telegram_id, name or "Foydalanuvchi", login, await hash_password_async(secrets.token_urlsafe(16))),
        returning=True,
    )


async def create_user(name: str, login: str, password: str):
    return await _execute(
        """
        INSERT INTO users (name, login, password, role, registered)
        VALUES (%s, %s, %s, 'user', FALSE)
        RETURNING *
        """,
        (name, login, await hash_password_async(password)),
        returning=True,
    )


async def register_user(user_id: int, telegram_id: int):
    return await _execute(
        "UPDATE users SET telegram_id = %s, registered = TRUE WHERE id = %s RETURNING *",
        (telegram_id, user_id),
        returning=True,
    )


async def update_user(user_id: int, **fields):
    allowed = {"name", "login", "password", "role"}
    sets, values = [], []
    for key, value in fields.items():
        if key in allowed:
            if key == "password":
                value = await hash_password_async(value)
            sets.append(f"{key} = %s")
            values.append(value)
    if not sets:
        return await get_user_by_id(user_id)
    values.append(user_id)
    return await _execute(
        f"UPDATE users SET {', '.join(sets)} WHERE id = %s RETURNING *",
        tuple(values),
        returning=True,
    )


async def delete_user(user_id: int):
    await _execute("DELETE FROM users WHERE id = %s", (user_id,))


# --------------------------------------------------------------------------- #
# Arenalar
# --------------------------------------------------------------------------- #
async def list_arenas():
    return await _fetchall("SELECT * FROM arenas ORDER BY id")


async def list_open_arenas():
    return await _fetchall("SELECT * FROM arenas WHERE is_open = TRUE ORDER BY id")


async def get_arena(arena_id: int):
    return await _fetchone("SELECT * FROM arenas WHERE id = %s", (arena_id,))


async def get_arena_by_title(title: str):
    return await _fetchone("SELECT * FROM arenas WHERE title = %s ORDER BY id LIMIT 1", (title,))


async def create_arena(title: str, description: str, level: str):
    return await _execute(
        "INSERT INTO arenas (title, description, level) VALUES (%s, %s, %s) RETURNING *",
        (title, description, level),
        returning=True,
    )


async def toggle_arena(arena_id: int):
    return await _execute(
        "UPDATE arenas SET is_open = NOT is_open WHERE id = %s RETURNING *",
        (arena_id,),
        returning=True,
    )


async def delete_arena(arena_id: int):
    await _execute("DELETE FROM arenas WHERE id = %s", (arena_id,))


# --------------------------------------------------------------------------- #
# Savollar
# --------------------------------------------------------------------------- #
async def list_questions(arena_id: int):
    return await _fetchall("SELECT * FROM questions WHERE arena_id = %s ORDER BY id", (arena_id,))


async def search_questions(arena_id: int, query: str, limit=20):
    q = f"%{query.strip()}%"
    return await _fetchall(
        """
        SELECT * FROM questions
        WHERE arena_id = %s AND (
            uz_word ILIKE %s OR en_word ILIKE %s OR
            opt_a ILIKE %s OR opt_b ILIKE %s OR opt_c ILIKE %s OR opt_d ILIKE %s
        )
        ORDER BY id
        LIMIT %s
        """,
        (arena_id, q, q, q, q, q, q, limit),
    )


async def get_question(question_id: int):
    return await _fetchone("SELECT * FROM questions WHERE id = %s", (question_id,))


async def add_question(arena_id, uz, en, a, b, c, d, correct, qtype="vocab"):
    return await _execute(
        """
        INSERT INTO questions
            (arena_id, uz_word, en_word, opt_a, opt_b, opt_c, opt_d, correct, question_type)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
        RETURNING *
        """,
        (arena_id, uz, en, a, b, c, d, correct, qtype),
        returning=True,
    )


async def update_question(question_id: int, **fields):
    allowed = {"uz_word", "en_word", "opt_a", "opt_b", "opt_c", "opt_d", "correct", "question_type"}
    sets = []
    params = []
    for key, value in fields.items():
        if key in allowed and value is not None:
            sets.append(f"{key} = %s")
            params.append(value)
    if not sets:
        return await get_question(question_id)
    params.append(question_id)
    return await _execute(
        f"UPDATE questions SET {', '.join(sets)} WHERE id = %s RETURNING *",
        tuple(params),
        returning=True,
    )


async def record_question_attempt(question_id: int, is_correct: bool):
    if is_correct:
        await _execute("UPDATE questions SET attempt_count = attempt_count + 1 WHERE id = %s", (question_id,))
    else:
        await _execute(
            "UPDATE questions SET attempt_count = attempt_count + 1, wrong_count = wrong_count + 1 WHERE id = %s",
            (question_id,),
        )


async def get_hardest_questions(limit=5):
    return await _fetchall(
        """
        SELECT q.id, q.uz_word, q.en_word, q.question_type, q.attempt_count, q.wrong_count,
               a.title AS arena_title,
               CASE WHEN q.attempt_count > 0
                    THEN ROUND((q.wrong_count::numeric * 100 / q.attempt_count), 1)
                    ELSE 0 END AS wrong_percent
        FROM questions q
        LEFT JOIN arenas a ON a.id = q.arena_id
        WHERE q.attempt_count >= 3
        ORDER BY wrong_percent DESC, q.wrong_count DESC, q.attempt_count DESC
        LIMIT %s
        """,
        (limit,),
    )


async def delete_question(question_id: int):
    await _execute("DELETE FROM questions WHERE id = %s", (question_id,))


def _shuffle_options(correct_text: str, options, force_letter: str = None):
    """Variantlarni aralashtirib, to'g'ri javob harfi bilan qaytaradi."""
    opts = list(options)
    if not opts:
        return opts, "a"
    target = normalize_answer(correct_text)
    idx = next((i for i, o in enumerate(opts) if normalize_answer(o) == target), None)
    correct_option = opts[idx] if idx is not None else opts[0]
    rest = [o for i, o in enumerate(opts) if i != idx] if idx is not None else opts[1:]
    random.shuffle(rest)
    pos = "abcd".index(force_letter) if force_letter in "abcd" else random.randrange(4)
    pos = min(pos, len(rest))
    return rest[:pos] + [correct_option] + rest[pos:], "abcd"[pos]


async def shuffle_question_options(question_id: int, force_letter: str = None):
    """Bitta savolning variantlarini aralashtirib saqlaydi."""
    q = await get_question(question_id)
    if not q:
        return None
    correct_text = q[f"opt_{q['correct']}"]
    opts, correct = _shuffle_options(
        correct_text, [q[f"opt_{l}"] for l in "abcd"], force_letter
    )
    return await _execute(
        """
        UPDATE questions
        SET opt_a = %s, opt_b = %s, opt_c = %s, opt_d = %s, correct = %s
        WHERE id = %s
        RETURNING *
        """,
        (*opts, correct, question_id),
        returning=True,
    )


async def shuffle_all_question_options():
    """Barcha mavjud savollarning variantlarini bir marta aralashtiradi."""
    count = 0
    async with _get_pool().connection() as conn, conn.cursor() as cur:
        await cur.execute("SELECT * FROM questions")
        for q in await cur.fetchall():
            correct_text = q[f"opt_{q['correct']}"]
            opts, correct = _shuffle_options(
                correct_text,
                [q[f"opt_{l}"] for l in "abcd"],
                "abcd"[q["id"] % 4],
            )
            await cur.execute(
                """
                UPDATE questions
                SET opt_a = %s, opt_b = %s, opt_c = %s, opt_d = %s, correct = %s
                WHERE id = %s
                """,
                (*opts, correct, q["id"]),
            )
            count += 1
    return count


async def add_questions_bulk(arena_id: int, items, qtype="vocab"):
    """AI lug'atidan kelgan savollarni qo'shadi (dublikat savollarni o'tkazib yuboradi)."""
    added = 0
    async with _get_pool().connection() as conn, conn.cursor() as cur:
        for index, item in enumerate(items):
            await cur.execute(
                "SELECT 1 FROM questions WHERE arena_id = %s AND uz_word = %s AND question_type = %s",
                (arena_id, item["uz"], qtype),
            )
            if await cur.fetchone():
                continue
            # a/b/c/d navbatlashib keladi -> o'quvchi faqat "a" ni bosolmaydi
            opts, correct = _shuffle_options(
                item["en"], item["options"], "abcd"[index % 4]
            )
            await cur.execute(
                """
                INSERT INTO questions
                    (arena_id, uz_word, en_word, opt_a, opt_b, opt_c, opt_d, correct, question_type)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (arena_id, item["uz"], item["en"], *opts, correct, qtype),
            )
            added += 1
    return added


# --------------------------------------------------------------------------- #
# Natijalar
# --------------------------------------------------------------------------- #
async def save_result(user_id, arena_id, score, max_score, percentage, medal):
    return await _execute(
        """
        INSERT INTO results (user_id, arena_id, score, max_score, percentage, medal)
        VALUES (%s, %s, %s, %s, %s, %s)
        RETURNING *
        """,
        (user_id, arena_id, score, max_score, percentage, medal),
        returning=True,
    )


async def list_user_results(user_id, limit=10):
    return await _fetchall(
        """
        SELECT r.*, a.title AS arena_title, a.level AS arena_level
        FROM results r LEFT JOIN arenas a ON a.id = r.arena_id
        WHERE r.user_id = %s ORDER BY r.completed_at DESC LIMIT %s
        """,
        (user_id, limit),
    )


async def get_leaderboard(limit=10):
    return await _fetchall(
        """
        SELECT
            u.name,
            COUNT(r.id) AS attempts,
            ROUND(AVG(r.percentage)::numeric, 1) AS avg_percent,
            MAX(r.percentage) AS best_percent,
            SUM(r.score) AS total_score
        FROM results r
        JOIN users u ON u.id = r.user_id
        GROUP BY u.id, u.name
        ORDER BY avg_percent DESC, best_percent DESC, total_score DESC
        LIMIT %s
        """,
        (limit,),
    )


async def get_user_stats(user_id):
    return await _fetchone(
        """
        SELECT
            COUNT(*) AS attempts,
            ROUND(AVG(percentage)::numeric, 1) AS avg_percent,
            MAX(percentage) AS best_percent,
            SUM(score) AS total_score
        FROM results
        WHERE user_id = %s
        """,
        (user_id,),
    )


async def list_all_results(limit=5000):
    return await _fetchall(
        """
        SELECT r.*, u.name AS user_name, u.login AS user_login, a.title AS arena_title, a.level AS arena_level
        FROM results r
        LEFT JOIN users u ON u.id = r.user_id
        LEFT JOIN arenas a ON a.id = r.arena_id
        ORDER BY r.completed_at DESC
        LIMIT %s
        """,
        (limit,),
    )


async def get_admin_stats():
    stats = await _fetchone(
        """
        SELECT
            (SELECT COUNT(*) FROM users) AS users_count,
            (SELECT COUNT(*) FROM users WHERE registered = TRUE) AS registered_count,
            (SELECT COUNT(*) FROM arenas) AS arenas_count,
            (SELECT COUNT(*) FROM arenas WHERE is_open = TRUE) AS open_arenas_count,
            (SELECT COUNT(*) FROM questions) AS questions_count,
            (SELECT COUNT(*) FROM results) AS results_count,
            (SELECT ROUND(AVG(percentage)::numeric, 1) FROM results) AS avg_percent
        """
    ) or {}
    top_arenas = await _fetchall(
        """
        SELECT a.title, a.level, COUNT(r.id) AS attempts,
               ROUND(AVG(r.percentage)::numeric, 1) AS avg_percent
        FROM results r
        JOIN arenas a ON a.id = r.arena_id
        GROUP BY a.id, a.title, a.level
        ORDER BY attempts DESC, avg_percent DESC
        LIMIT 5
        """
    )
    stats["top_arenas"] = top_arenas
    stats["hardest_questions"] = await get_hardest_questions(5)
    return stats
