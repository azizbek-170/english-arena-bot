"""Ball, jarima va medal hisoblash (Telegram/DB'ga bog'liq bo'lmagan sof funksiyalar)."""

from .config import LEVEL_POINTS, MEDAL_BRONZE, MEDAL_GOLD, MEDAL_SILVER

IDIOM_POINTS = 3

MEDAL_GOLD_TEXT = "🥇 OLTIN MEDAL"
MEDAL_SILVER_TEXT = "🥈 KUMUSH MEDAL"
MEDAL_BRONZE_TEXT = "🥉 BRONZA MEDAL"
MEDAL_NONE_TEXT = "🎖 Medal yo'q"


def level_points(level: str) -> int:
    return LEVEL_POINTS.get(level, 1)


def question_points(base_points: int, q) -> int:
    """Idiom savoli darajadan qat'i nazar 3 achko beradi."""
    if q.get("question_type") == "idiom":
        return IDIOM_POINTS
    return base_points


def max_score(questions, base_points: int) -> int:
    """Har savolda 2 qism (tanlov + yozish) bor, shuning uchun ball 2 baravar."""
    return sum(question_points(base_points, q) * 2 for q in questions)


def apply_penalty(quiz) -> str:
    """Ketma-ket xatolar uchun achko yechib olish. quiz['score'] va quiz['streak'] o'zgaradi."""
    penalty = ""
    streak = quiz["streak"]
    if streak == 3:
        quiz["score"] = max(0, quiz["score"] - 1)
        penalty = "\n⚠️ Ketma-ket 3 xato: -1 achko"
    elif streak >= 5:
        quiz["score"] = max(0, quiz["score"] - 2)
        penalty = "\n⚠️ Ketma-ket 5 xato: -2 achko"
        quiz["streak"] = 0
    return penalty


def percentage(score: int, max_score_value: int) -> float:
    return round(score / (max_score_value or 1) * 100, 2)


def medal_for(percent: float) -> str:
    if percent >= MEDAL_GOLD:
        return MEDAL_GOLD_TEXT
    if percent >= MEDAL_SILVER:
        return MEDAL_SILVER_TEXT
    if percent >= MEDAL_BRONZE:
        return MEDAL_BRONZE_TEXT
    return MEDAL_NONE_TEXT
