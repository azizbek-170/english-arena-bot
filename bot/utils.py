"""Kichik yordamchi funksiyalar."""

from telegram.error import BadRequest, TelegramError


async def safe_edit(query, text: str, reply_markup=None):
    """Xabar o'zgarmaganda Telegram yuboradigan xatolikni jim yutadi."""
    try:
        await query.edit_message_text(text=text, reply_markup=reply_markup)
    except BadRequest:
        pass


def is_admin(tg_id: int) -> bool:
    from .config import ADMIN_ID

    return tg_id == ADMIN_ID


def normalize_answer(text: str) -> str:
    """Typing javobini solishtirish uchun tozalaydi."""
    cleaned = (text or "").strip().lower().replace("’", "'").replace("‘", "'")
    cleaned = " ".join(cleaned.split())
    return cleaned.rstrip(".!?,;:")


async def delete_message_quietly(message) -> bool:
    """Xabarni o'chiradi (masalan, parol). Huquq yetmasa yoki eskirgan bo'lsa jim o'tadi."""
    try:
        await message.delete()
        return True
    except TelegramError:
        return False
