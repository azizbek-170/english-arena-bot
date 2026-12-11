import pytest

from bot.database import normalize_login
from bot.utils import normalize_answer


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("Apple", "apple"),
        ("  apple  ", "apple"),
        ("apple.", "apple"),
        ("apple!?", "apple"),
        ("look   after", "look after"),
        ("don’t", "don't"),
        ("‘cause", "'cause"),
        ("Break the ice!", "break the ice"),
        ("", ""),
        (None, ""),
    ],
)
def test_normalize_answer(raw, expected):
    assert normalize_answer(raw) == expected


def test_normalize_answer_keeps_inner_punctuation():
    assert normalize_answer("well-known") == "well-known"
    assert normalize_answer("e.g. this") == "e.g. this"


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("Ali", "ali"),
        ("  O‘g‘il  ", "o'g'il"),
        ("oʻgʻil", "o'g'il"),
        ("Ali   Valiyev", "ali valiyev"),
        ("", ""),
        (None, ""),
    ],
)
def test_normalize_login(raw, expected):
    assert normalize_login(raw) == expected
