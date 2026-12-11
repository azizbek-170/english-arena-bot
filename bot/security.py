"""Kirish huquqlari va login urinishlarini cheklash.

Admin tekshiruvi "oq ro'yxat" asosida ishlaydi: quyidagi ro'yxatda bo'lmagan
har qanday callback yoki matn oqimi faqat admin uchun. Shunda yangi admin
handler qo'shilganda tekshiruvni unutib qo'yish xavfi yo'q.
"""

import time

from .config import ADMIN_ID

# Oddiy foydalanuvchilar bosishi mumkin bo'lgan inline tugmalar
PUBLIC_CALLBACKS = frozenset(
    {
        "noop",
        "reg_yes",
        "reg_no",
        "flow_cancel",
        "back_main",
        "eng_arenas",
        "my_results",
        "leaderboard",
        "play",
        "qans",
        "cancel_arena_cb",
    }
)

# Oddiy foydalanuvchilar uchun matn kiritish oqimlari
PUBLIC_FLOWS = frozenset({"reg_login", "reg_password"})


def is_admin_id(tg_id) -> bool:
    return bool(ADMIN_ID) and tg_id == ADMIN_ID


def callback_allowed(head: str, tg_id) -> bool:
    return head in PUBLIC_CALLBACKS or is_admin_id(tg_id)


def flow_allowed(flow, tg_id) -> bool:
    return flow in PUBLIC_FLOWS or is_admin_id(tg_id)


class LoginLimiter:
    """Telegram foydalanuvchisi bo'yicha noto'g'ri login urinishlarini cheklaydi.

    `max_attempts` ta xato `window` soniya ichida bo'lsa, foydalanuvchi
    `lockout` soniyaga bloklanadi. Holat xotirada saqlanadi (bot qayta
    ishga tushganda tozalanadi).
    """

    def __init__(self, max_attempts=5, window=15 * 60, lockout=15 * 60, clock=time.monotonic):
        self.max_attempts = max_attempts
        self.window = window
        self.lockout = lockout
        self._clock = clock
        self._failures: dict[int, list[float]] = {}
        self._locked_until: dict[int, float] = {}

    def retry_after(self, key) -> int:
        """Bloklangan bo'lsa, necha soniya kutish kerakligini qaytaradi (aks holda 0)."""
        until = self._locked_until.get(key)
        if until is None:
            return 0
        remaining = until - self._clock()
        if remaining <= 0:
            self._locked_until.pop(key, None)
            self._failures.pop(key, None)
            return 0
        return int(remaining) + 1

    def register_failure(self, key) -> int:
        """Xato urinishni yozadi. Qolgan urinishlar sonini qaytaradi (0 = bloklandi)."""
        now = self._clock()
        recent = [t for t in self._failures.get(key, []) if now - t < self.window]
        recent.append(now)
        if len(recent) >= self.max_attempts:
            self._locked_until[key] = now + self.lockout
            self._failures.pop(key, None)
            return 0
        self._failures[key] = recent
        return self.max_attempts - len(recent)

    def reset(self, key):
        self._failures.pop(key, None)
        self._locked_until.pop(key, None)


login_limiter = LoginLimiter()
