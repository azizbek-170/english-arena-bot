import pytest

from bot import scoring


@pytest.mark.parametrize(
    "level,expected",
    [("A1", 1), ("A2", 2), ("B1", 3), ("B2", 4), ("C1", 5), ("C2", 5), ("??", 1)],
)
def test_level_points(level, expected):
    assert scoring.level_points(level) == expected


def test_question_points_idiom_is_always_three():
    assert scoring.question_points(1, {"question_type": "idiom"}) == 3
    assert scoring.question_points(5, {"question_type": "idiom"}) == 3


def test_question_points_other_types_use_level():
    for qtype in ("vocab", "gap", "definition", None):
        assert scoring.question_points(4, {"question_type": qtype}) == 4


def test_max_score_counts_both_parts():
    questions = [{"question_type": "vocab"}, {"question_type": "idiom"}, {}]
    # (2 + 3 + 2) * 2
    assert scoring.max_score(questions, 2) == 14
    assert scoring.max_score([], 2) == 0


def _quiz(score, streak):
    return {"score": score, "streak": streak}


def test_no_penalty_for_short_streaks():
    for streak in (0, 1, 2, 4):
        quiz = _quiz(10, streak)
        assert scoring.apply_penalty(quiz) == ""
        assert quiz == {"score": 10, "streak": streak}


def test_three_in_a_row_costs_one_point():
    quiz = _quiz(10, 3)
    msg = scoring.apply_penalty(quiz)
    assert quiz["score"] == 9
    assert quiz["streak"] == 3
    assert "-1" in msg


def test_five_in_a_row_costs_two_and_resets_streak():
    quiz = _quiz(10, 5)
    msg = scoring.apply_penalty(quiz)
    assert quiz["score"] == 8
    assert quiz["streak"] == 0
    assert "-2" in msg


def test_penalty_never_goes_below_zero():
    quiz = _quiz(0, 3)
    scoring.apply_penalty(quiz)
    assert quiz["score"] == 0
    quiz = _quiz(1, 5)
    scoring.apply_penalty(quiz)
    assert quiz["score"] == 0


def test_streak_sequence_of_wrong_answers():
    """5 ta ketma-ket xato: 3-chisida -1, 5-chisida -2, jami -3."""
    quiz = _quiz(10, 0)
    for _ in range(5):
        quiz["streak"] += 1
        scoring.apply_penalty(quiz)
    assert quiz["score"] == 7
    assert quiz["streak"] == 0


def test_percentage():
    assert scoring.percentage(9, 10) == 90.0
    assert scoring.percentage(1, 3) == 33.33
    assert scoring.percentage(0, 0) == 0.0


@pytest.mark.parametrize(
    "percent,medal",
    [
        (100, scoring.MEDAL_GOLD_TEXT),
        (90, scoring.MEDAL_GOLD_TEXT),
        (89.99, scoring.MEDAL_SILVER_TEXT),
        (75, scoring.MEDAL_SILVER_TEXT),
        (74.99, scoring.MEDAL_BRONZE_TEXT),
        (65, scoring.MEDAL_BRONZE_TEXT),
        (64.99, scoring.MEDAL_NONE_TEXT),
        (0, scoring.MEDAL_NONE_TEXT),
    ],
)
def test_medal_thresholds(percent, medal):
    assert scoring.medal_for(percent) == medal
